import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { Interface, toQuantity } from "ethers";
import { EventIndexer } from "./indexer.mjs";

const config = { chainId: 31337, startBlock: 1, addresses: {
  registry: "0x0000000000000000000000000000000000000001",
  token: "0x0000000000000000000000000000000000000002",
  crowdfunding: "0x0000000000000000000000000000000000000003",
} };
const actor = "0x0000000000000000000000000000000000000010";
const abis = { registry: [], token: [], crowdfunding: [
  "event Contributed(uint256 indexed id, address indexed contributor, uint256 amount)",
] };
const parser = new Interface(abis.crowdfunding);
const hash = n => `0x${n.toString(16).padStart(64, "0")}`;
const block = n => ({ hash: hash(n), timestamp: "0x123" });
const log = (id, number, blockHash, tx = 400) => ({
  ...parser.encodeEventLog("Contributed", [id, actor, 1_000]),
  address: config.addresses.crowdfunding, blockNumber: toQuantity(number), blockHash,
  transactionHash: hash(tx), logIndex: "0x0",
});

class Chain {
  blocks = [block(1), block(2), block(3), block(4)];
  logs = [log(0, 1, hash(2)), log(1, 3, hash(4))];
  async send(method, params) {
    if (method === "eth_chainId") return "0x7a69";
    if (method === "eth_blockNumber") return toQuantity(this.blocks.length - 1);
    if (method === "eth_getBlockByNumber") return this.blocks[Number(params[0])] ?? null;
    if (method === "eth_getLogs") return this.logs.filter(event => {
      const n = Number(event.blockNumber);
      return n >= Number(params[0].fromBlock) && n <= Number(params[0].toBlock);
    });
    throw new Error(method);
  }
}
async function fixture(t) {
  const directory = await mkdtemp(join(tmpdir(), "crowdfund-indexer-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const file = join(directory, "state.json");
  const chain = new Chain();
  return { chain, create: (options = { batchSize: 1 }) => new EventIndexer(chain, config, abis, file, options) };
}

test("deduplicates logs, queries deterministically and resumes from disk", async t => {
  const { chain, create } = await fixture(t);
  chain.logs.push(chain.logs[0]);
  const first = create();
  assert.equal((await first.sync()).added, 2);
  assert.equal(first.history({ account: actor }).total, 2);
  assert.equal(first.history({ campaign: "0", limit: 1 }).items[0].blockNumber, 1);
  assert.equal(first.history({ offset: 1, limit: 1 }).items[0].args.id, "0");
  const second = create();
  assert.equal((await second.sync()).added, 0);
  assert.deepEqual(second.history(), first.history());
});

test("rolls back divergent events across batches and reindexes the canonical branch", async t => {
  const { chain, create } = await fixture(t);
  const indexer = create();
  await indexer.sync();
  const old = indexer.history().items[0].key;
  chain.blocks.splice(2, 2, block(50), block(51));
  chain.logs.splice(1, 1, log(5, 2, hash(50), 401));
  const result = await indexer.sync();
  assert.equal(result.rolledBack, true);
  assert.equal(result.added, 1);
  assert.deepEqual(indexer.history().items.map(event => event.args.id), ["5", "0"]);
  assert(!indexer.history().items.some(event => event.key === old));
});

test("waits for confirmations and rejects logs from a mismatched block", async t => {
  const { chain, create } = await fixture(t);
  const indexer = create({ confirmations: 1, batchSize: 3 });
  assert.equal((await indexer.sync()).indexedTo, 2);
  assert.equal(indexer.history().total, 1);
  chain.blocks.push(block(5));
  chain.logs[1].blockHash = hash(99);
  await assert.rejects(() => indexer.sync(), /RPC змінив гілку/);
  assert.equal(indexer.history().indexedTo, 2);
});
