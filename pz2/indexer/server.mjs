import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { JsonRpcProvider, isAddress } from "ethers";
import { EventIndexer, validateConfig } from "./indexer.mjs";

const { CROWDFUND_RPC_URL = "http://127.0.0.1:8545", CROWDFUND_CHAIN_ID = "31337",
  INDEXER_PORT = "8787", INDEXER_CONFIRMATIONS, INDEXER_STATE, CROWDFUND_DEPLOYMENT } = process.env;
const path = CROWDFUND_DEPLOYMENT || `deployments/${CROWDFUND_CHAIN_ID}.json`;
const config = validateConfig(JSON.parse(await readFile(path, "utf8")));
if (Number(CROWDFUND_CHAIN_ID) !== config.chainId) throw new Error("Налаштування має інший chainId");
const abis = {};
for (const [source, name] of [["registry", "CreatorRegistry"], ["token", "RewardToken"], ["crowdfunding", "Crowdfunding"]]) {
  abis[source] = JSON.parse(await readFile(new URL(`../shared/${name}.json`, import.meta.url), "utf8"));
}
const provider = new JsonRpcProvider(CROWDFUND_RPC_URL, undefined, { cacheTimeout: -1 });
const indexer = new EventIndexer(provider, config, abis, INDEXER_STATE || `runtime/events-${config.chainId}.json`, {
  confirmations: Number(INDEXER_CONFIRMATIONS ?? (config.chainId === 11155111 ? 6 : 0)),
});

await indexer.load();
let status = { available: true, indexedTo: indexer.history().indexedTo };
let closed = false;
let timer;
async function poll() {
  try {
    status = { available: true, ...(await indexer.sync()) };
    if (status.added || status.rolledBack) console.log(JSON.stringify(status));
  } catch {
    // RPC errors may include a URL containing an API credential.
    status = { available: false, indexedTo: indexer.history().indexedTo };
    console.error("Індексація тимчасово недоступна, цикл буде повторено.");
  } finally {
    if (!closed) timer = setTimeout(poll, 1800);
  }
}
const server = createServer((request, response) => {
  const url = new URL(request.url, "http://localhost");
  function reply(statusCode, body) {
    response.writeHead(statusCode, { "Content-Type": "application/json; charset=utf-8",
      "Access-Control-Allow-Origin": "*", "Cache-Control": "no-store" });
    response.end(JSON.stringify(body));
  }
  if (request.method !== "GET") return reply(405, { error: "Доступні запити GET" });
  if (url.pathname === "/api/config") return reply(200, config);
  if (url.pathname === "/api/status") return reply(200, status);
  if (url.pathname !== "/api/history") return reply(404, { error: "Маршрут відсутній" });
  const account = url.searchParams.get("account") ?? undefined;
  const campaign = url.searchParams.get("campaign") ?? undefined;
  const limit = Number(url.searchParams.get("limit") ?? "30");
  const offset = Number(url.searchParams.get("offset") ?? "0");
  if ((account != null && !isAddress(account)) || (campaign != null && !/^\d{1,78}$/.test(campaign)) ||
      !Number.isSafeInteger(limit) || limit < 1 || limit > 100 || !Number.isSafeInteger(offset) || offset < 0) {
    return reply(400, { error: "Некоректні параметри пагінації або фільтрації" });
  }
  return reply(200, indexer.history({ account, campaign, limit, offset }));
});
server.listen(Number(INDEXER_PORT), "127.0.0.1", () => console.log(`Індексатор http://127.0.0.1:${INDEXER_PORT}`));
void poll();
for (const signal of ["SIGINT", "SIGTERM"]) process.once(signal, () => {
  closed = true;
  clearTimeout(timer);
  server.close(() => provider.destroy());
});
