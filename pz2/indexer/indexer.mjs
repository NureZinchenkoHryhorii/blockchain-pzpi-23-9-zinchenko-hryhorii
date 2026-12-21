import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import { getAddress, Interface, toQuantity } from "ethers";

function keyFor(config) {
  return JSON.stringify([config.chainId, config.startBlock, Object.entries(config.addresses).sort()]);
}

export function validateConfig(config) {
  if (![31337, 11155111].includes(config.chainId) ||
      !Number.isSafeInteger(config.startBlock) || config.startBlock < 0) {
    throw new Error("Потрібні коректні chainId і startBlock для Anvil або Sepolia");
  }
  const addresses = Object.fromEntries(["registry", "token", "crowdfunding"].map(name =>
    [name, getAddress(config.addresses[name])]));
  if (new Set(Object.values(addresses)).size !== 3) throw new Error("Адреси контрактів мають бути різними");
  return { chainId: config.chainId, startBlock: config.startBlock, addresses };
}

async function save(file, state) {
  await mkdir(dirname(file), { recursive: true });
  const temp = file + ".tmp";
  await writeFile(temp, JSON.stringify(state));
  await rename(temp, file);
}

const scalar = value => typeof value === "bigint" ? value.toString() : value;

export class EventIndexer {
  constructor(provider, config, abis, file, { confirmations = 0, batchSize = 250 } = {}) {
    if (!Number.isSafeInteger(confirmations) || confirmations < 0 ||
        !Number.isSafeInteger(batchSize) || batchSize < 1 || batchSize > 2_000) {
      throw new Error("Некоректна глибина підтверджень або розмір пакета");
    }
    this.provider = provider;
    this.config = validateConfig(config);
    this.contracts = new Map(Object.entries(this.config.addresses).map(([name, address]) =>
      [address.toLowerCase(), { name, parser: new Interface(abis[name]) }]));
    this.file = file;
    this.confirmations = confirmations;
    this.batchSize = batchSize;
    this.state = null;
  }

  async load() {
    const chainId = Number(await this.provider.send("eth_chainId", []));
    if (chainId !== this.config.chainId) throw new Error("RPC повернув іншу мережу");
    const genesis = await this.#block(0);
    if (!genesis?.hash) throw new Error("RPC не надав genesis");
    const identity = keyFor(this.config);
    const empty = { identity, genesis: genesis.hash, checkpoints: [], events: [] };
    try {
      const loaded = JSON.parse(await readFile(this.file, "utf8"));
      if (loaded.identity !== identity || loaded.genesis !== genesis.hash) {
        this.state = empty;
        await save(this.file, this.state);
      } else {
        if (!Array.isArray(loaded.checkpoints) || !Array.isArray(loaded.events)) {
          throw new Error("Файл індексатора пошкоджений");
        }
        this.state = loaded;
      }
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
      this.state = empty;
    }
  }

  async #block(number) {
    return this.provider.send("eth_getBlockByNumber", [toQuantity(number), false]);
  }

  async sync() {
    if (!this.state) await this.load();
    const head = Number(await this.provider.send("eth_blockNumber", []));
    const safeHead = head - this.confirmations;
    let { checkpoints, events } = this.state;
    const oldTip = checkpoints.at(-1)?.number;
    let retained = checkpoints.length;
    while (retained) {
      const current = checkpoints[retained - 1];
      if (current.number <= safeHead && (await this.#block(current.number))?.hash === current.hash) break;
      --retained;
    }
    if (retained < checkpoints.length) {
      checkpoints = checkpoints.slice(0, retained);
      const ancestor = checkpoints.at(-1)?.number ?? this.config.startBlock - 1;
      events = events.filter(event => event.blockNumber <= ancestor);
      await this.#commit(checkpoints, events);
    }
    const rolledBack = oldTip !== checkpoints.at(-1)?.number;
    let from = (checkpoints.at(-1)?.number ?? this.config.startBlock - 1) + 1;
    const seen = new Set(events.map(event => event.key));
    let added = 0;
    while (from <= safeHead) {
      const end = Math.min(safeHead, from + this.batchSize - 1);
      const ending = await this.#block(end);
      if (!ending?.hash) break;
      const anchor = checkpoints.at(-1);
      const logs = await this.provider.send("eth_getLogs", [{
        address: [...this.contracts.keys()], fromBlock: toQuantity(from), toBlock: toQuantity(end),
      }]);
      const canonical = new Map([[end, ending]]);
      const batch = [];
      for (const log of logs) {
        const height = Number(log.blockNumber);
        const contract = this.contracts.get(log.address.toLowerCase());
        if (!contract || height < from || height > end || log.removed) continue;
        if (!canonical.has(height)) canonical.set(height, await this.#block(height));
        const block = canonical.get(height);
        if (!block || block.hash !== log.blockHash) throw new Error("RPC змінив гілку під час читання подій");
        const event = contract.parser.parseLog(log);
        if (!event) continue;
        const key = `${this.config.chainId}:${log.blockHash}:${log.transactionHash}:${log.logIndex}`;
        if (seen.has(key)) continue;
        seen.add(key);
        batch.push({
          key, event: event.name, contract: contract.name, address: log.address,
          blockNumber: height, blockHash: log.blockHash, timestamp: Number(block.timestamp),
          transactionHash: log.transactionHash, index: Number(log.logIndex),
          args: Object.fromEntries(event.fragment.inputs.map((input, i) => [input.name, scalar(event.args[i])])),
        });
      }
      if ((await this.#block(end))?.hash !== ending.hash ||
          (anchor && (await this.#block(anchor.number))?.hash !== anchor.hash)) {
        throw new Error("Ланцюг змінився під час індексації. Наступний цикл повторить перевірку");
      }
      batch.sort((a, b) => a.blockNumber - b.blockNumber || a.index - b.index);
      checkpoints = [...checkpoints, { number: end, hash: ending.hash }];
      events = [...events, ...batch];
      await this.#commit(checkpoints, events);
      added += batch.length;
      from = end + 1;
    }
    return { head, indexedTo: this.state.checkpoints.at(-1)?.number ?? null, rolledBack, added };
  }

  async #commit(checkpoints, events) {
    const next = { ...this.state, checkpoints, events };
    await save(this.file, next);
    this.state = next;
  }

  history({ campaign, account, limit = 30, offset = 0 } = {}) {
    const matches = (this.state?.events ?? []).filter(({ args }) =>
      (campaign == null || args.id === campaign) &&
      (account == null || Object.values(args).some(value =>
        typeof value === "string" && value.toLowerCase() === account.toLowerCase())));
    return {
      total: matches.length,
      items: matches.slice().reverse().slice(offset, offset + limit),
      indexedTo: this.state?.checkpoints.at(-1)?.number ?? null,
    };
  }
}
