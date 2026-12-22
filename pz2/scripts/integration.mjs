import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { closeSync, existsSync, openSync } from "node:fs";
import { mkdir, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { createConnection } from "node:net";
import { resolve, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { promisify } from "node:util";
import { Contract, Interface, JsonRpcProvider, parseEther } from "ethers";
import { chromium } from "playwright-core";

const exec = promisify(execFile);
const rpcPort = Number(process.env.CROWDFUND_TEST_RPC_PORT ?? 8545);
const webPort = Number(process.env.CROWDFUND_TEST_WEB_PORT ?? 5173);
const indexerPort = Number(process.env.CROWDFUND_TEST_INDEXER_PORT ?? 8787);
const rpcUrl = `http://127.0.0.1:${rpcPort}`;
const site = `http://127.0.0.1:${webPort}`;
const api = `http://127.0.0.1:${indexerPort}`;
const out = resolve(process.argv[2] ?? "runtime/integration-evidence");
const screenshots = resolve(process.argv[3] ?? join(out, "screenshots"));
const processes = [];
const logger = (event, data) => console.log(event, JSON.stringify(data));
const rpc = new JsonRpcProvider(rpcUrl, 31337, { staticNetwork: true, cacheTimeout: -1 });
rpc.pollingInterval = 180;
let browser;

async function isOpen(port) {
  return new Promise(resolveResult => {
    const socket = createConnection({ port, host: "127.0.0.1" });
    socket.setTimeout(300);
    socket.once("connect", () => { socket.destroy(); resolveResult(true); });
    for (const event of ["error", "timeout"]) {
      socket.once(event, () => { socket.destroy(); resolveResult(false); });
    }
  });
}

function start(executable, args, logfile, env = process.env) {
  const descriptor = openSync(join(out, logfile), "w");
  try {
    const process = spawn(executable, args, { env, windowsHide: true, stdio: ["ignore", descriptor, descriptor] });
    process.once("error", error => console.error(`${executable}: ${error.code}`));
    processes.push(process);
    return process;
  } finally { closeSync(descriptor); }
}

async function stop(process) {
  if (!process || process.exitCode != null || process.signalCode != null) return;
  await new Promise(resolveStop => {
    const timeout = setTimeout(resolveStop, 3000);
    process.once("exit", () => { clearTimeout(timeout); resolveStop(); });
    process.kill();
  });
}

async function waitFor(probe, title) {
  for (let attempt = 0; attempt < 100; ++attempt) {
    try {
      const result = await probe();
      if (result) return result;
    } catch { /* Wait for another poll of the local test service. */ }
    await sleep(230);
  }
  throw new Error(`Не вдалося підтвердити: ${title}`);
}

async function json(url) {
  const response = await fetch(url);
  assert(response.ok, `HTTP ${response.status} for ${url}`);
  return response.json();
}

async function save(name, value) {
  await writeFile(join(out, name), JSON.stringify(value, null, 2) + "\n");
}

async function attachBrowserWallet(page, account, sent, parser, rejections, initialChain = "0x7a69") {
  await page.exposeFunction("anvilWalletRequest", async (method, params) => {
    try {
      if (method === "eth_sendTransaction") {
        assert.equal(params[0].from.toLowerCase(), account.toLowerCase());
        const hash = await rpc.send(method, params);
        const tx = parser.parseTransaction({ data: params[0].data, value: params[0].value ?? 0 });
        sent.push({ action: tx?.name ?? "unknown", from: account, hash });
        return { result: hash };
      }
      return { result: await rpc.send(method, params) };
    } catch (error) {
      // Playwright's binding copies the error message alone. Forward the actual RPC revert data separately.
      const failure = error.info?.error;
      if (!failure) throw error;
      const data = typeof error.data === "string" ? error.data : failure.data;
      if (method === "eth_estimateGas" && typeof data === "string") {
        const call = parser.parseTransaction({ data: params[0].data, value: params[0].value ?? 0 });
        rejections.push({ method, function: call?.name, to: params[0].to,
          valueWei: call?.value.toString(), error: parser.parseError(data)?.name, data });
      }
      return { failure: { code: failure.code, message: failure.message, data } };
    }
  });
  await page.addInitScript(({ address, initial }) => {
    let connected = false;
    let chainId = initial;
    const handlers = new Map();
    function emit(name, value) {
      for (const handler of handlers.get(name) ?? []) handler(value);
    }
    window.ethereum = {
      async request({ method, params = [] }) {
        if (method === "eth_accounts") return connected ? [address] : [];
        if (method === "eth_requestAccounts") {
          connected = true;
          emit("accountsChanged", [address]);
          return [address];
        }
        if (method === "eth_chainId") return chainId;
        if (method === "wallet_switchEthereumChain") {
          if (params[0].chainId !== "0x7a69") throw new Error("Anvil adapter only");
          chainId = "0x7a69";
          emit("chainChanged", chainId);
          return null;
        }
        const { result, failure } = await window.anvilWalletRequest(method, params);
        if (failure) throw Object.assign(new Error(failure.message), failure);
        return result;
      },
      on(name, callback) {
        if (!handlers.has(name)) handlers.set(name, new Set());
        handlers.get(name).add(callback);
      },
      removeListener(name, callback) { handlers.get(name)?.delete(callback); },
    };
  }, { address: account, initial: initialChain });
}

async function screenshot(page, file) {
  await page.screenshot({ path: join(screenshots, file), fullPage: true, animations: "disabled" });
}

async function confirm(page, title) {
  await page.getByRole("status").filter({ hasText: new RegExp(title + ".*Підтверджено у блоці") })
    .waitFor({ timeout: 28_000 });
}

async function campaignForm(page, title, description, goal, deadline) {
  await page.getByRole("button", { name: "Створити кампанію", exact: true }).click();
  await page.getByLabel("Назва").fill(title);
  await page.getByLabel("Опис").fill(description);
  await page.getByLabel("Ціль (ETH)").fill(goal);
  await page.getByLabel("Дедлайн").fill(deadline);
  await page.getByRole("button", { name: "Підтвердити створення" }).click();
  await confirm(page, "Створення кампанії");
}

async function verifyContributionError(page, crowd, account, sent, rejections) {
  const campaign = page.locator('[data-campaign="0"]');
  const input = campaign.getByLabel("Сума внеску (ETH)");
  const expected = "Введіть суму внеску більше нуля.";
  const chainId = Number(await rpc.send("eth_chainId", []));
  assert.equal(chainId, 31337);
  const start = { block: await rpc.getBlockNumber(), nonce: await rpc.getTransactionCount(account),
    contributionWei: (await crowd.contributionOf(0, account)).amount.toString() };
  const sentBefore = sent.length;
  const rejectedBefore = rejections.length;

  await input.fill("0");
  assert.equal(await input.evaluate(field => field.validity.rangeUnderflow), true);
  // Bypass only native form validation to exercise the contract-side error in the normal submit handler.
  await input.evaluate(field => { field.form.noValidate = true; });
  await campaign.getByRole("button", { name: "Зробити внесок" }).click();
  await page.getByRole("status").getByText(expected, { exact: true }).waitFor();
  const end = { block: await rpc.getBlockNumber(), nonce: await rpc.getTransactionCount(account),
    contributionWei: (await crowd.contributionOf(0, account)).amount.toString() };
  assert.deepEqual(end, start);
  assert.equal(sent.length, sentBefore);
  assert.equal(rejections.length, rejectedBefore + 1);
  const rejection = rejections.at(-1);
  assert.equal(rejection.to.toLowerCase(), (await crowd.getAddress()).toLowerCase());
  assert.equal(rejection.function, "contribute");
  assert.equal(rejection.valueWei, "0");
  assert.equal(rejection.error, "ZeroContribution");

  const file = "22_anvil_dapp_readable_error.png";
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: join(screenshots, file), animations: "disabled" });
  await save("anvil-dapp-error.json", { chainId, campaignId: 0, message: expected, screenshot: file,
    wallet: "Anvil EIP-1193", rejection, before: start, after: end, broadcastDuringCheck: sent.length - sentBefore });
  logger("DAPP_REJECTION", { chainId, error: rejection.error, message: expected, block: end.block, broadcast: false });
  await input.evaluate(field => { field.form.noValidate = false; });
}

async function main() {
  await mkdir(out, { recursive: true });
  await mkdir(screenshots, { recursive: true });
  await mkdir("runtime", { recursive: true });
  const scratch = await mkdtemp(resolve("runtime/integration-"));
  const ports = [rpcPort, webPort, indexerPort];
  assert(new Set(ports).size === 3 && ports.every(port => Number.isInteger(port) && port > 0 && port < 65536));
  for (const port of ports) assert(!(await isOpen(port)), `Порт ${port} зайнятий`);
  if (!process.env.FOUNDRY_SOLC && existsSync(".tools/solc.exe")) process.env.FOUNDRY_SOLC = resolve(".tools/solc.exe");
  start("anvil", ["--port", String(rpcPort), "--host", "127.0.0.1", "--chain-id", "31337", "--accounts", "3", "--silent"], "anvil.log");
  const accounts = await waitFor(async () => (await isOpen(rpcPort)) && rpc.send("eth_accounts", []), "Anvil");
  const [creator, backer] = accounts;
  const env = { ...process.env, CROWDFUND_CHAIN_ID: "31337", CROWDFUND_ADMIN: creator,
    CROWDFUND_INITIAL_CREATOR: creator, CROWDFUND_RPC_URL: rpcUrl };
  const deploy = await exec("forge", ["script", "script/Deploy.s.sol:Deploy", "--rpc-url", rpcUrl,
    "--sender", creator, "--unlocked", "--broadcast", "--offline"], { env, windowsHide: true });
  await writeFile(join(out, "anvil-deploy.log"), deploy.stdout + deploy.stderr);
  const deploymentFile = join(scratch, "deployment.json");
  await exec(process.execPath, ["scripts/export-deployment.mjs", "31337", deploymentFile]);
  const config = JSON.parse(await readFile(deploymentFile, "utf8"));
  await save("anvil-deployment.json", config);
  logger("DEPLOY", { chainId: config.chainId, addresses: config.addresses, receipts: config.receipts.length });

  const indexerEnv = { ...env, CROWDFUND_DEPLOYMENT: deploymentFile, INDEXER_PORT: String(indexerPort),
    INDEXER_CONFIRMATIONS: "0", INDEXER_STATE: join(scratch, "events.json") };
  let indexer = start(process.execPath, ["indexer/server.mjs"], "indexer-service.log", indexerEnv);
  await waitFor(() => json(api + "/api/config"), "API індексатора");
  start(process.execPath, ["node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", String(webPort)],
    "vite-dev.log", { ...process.env, VITE_INDEXER_URL: api, VITE_ANVIL_RPC_URL: rpcUrl });
  await waitFor(async () => (await fetch(site)).ok, "сервер Vite");

  const chrome = process.env.CHROME_PATH || [
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  ].find(existsSync);
  browser = await chromium.launch({ executablePath: chrome, headless: true });
  const [authorPage, funderPage] = await Promise.all([browser.newPage({ viewport: { width: 1440, height: 980 } }),
    browser.newPage({ viewport: { width: 1440, height: 980 } })]);
  const abi = JSON.parse(await readFile("shared/Crowdfunding.json", "utf8"));
  const tokenAbi = JSON.parse(await readFile("shared/RewardToken.json", "utf8"));
  const parser = new Interface(abi);
  const crowd = new Contract(config.addresses.crowdfunding, abi, rpc);
  const token = new Contract(config.addresses.token, tokenAbi, rpc);
  const sent = [];
  const rejections = [];
  await attachBrowserWallet(authorPage, creator, sent, parser, rejections);
  await attachBrowserWallet(funderPage, backer, sent, parser, rejections, "0xaa36a7");
  for (const page of [authorPage, funderPage]) {
    await page.goto(site);
    await page.getByText("Anvil", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Підключити MetaMask" }).click();
  }
  await funderPage.getByRole("button", { name: "Перемкнути мережу" }).click();
  await authorPage.getByText("Адмін і автор", { exact: true }).waitFor();
  await funderPage.getByText("Вкладник", { exact: true }).waitFor();

  const block = await rpc.getBlock("latest");
  const input = await authorPage.evaluate(time => {
    const local = new Date(time * 1000);
    return new Date(local.getTime() - local.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  }, block.timestamp + 720);
  await campaignForm(authorPage, "Майстерня спільноти", "Обладнання для відкритих занять із робототехніки.", "0.5", input);
  await campaignForm(authorPage, "Збір на навчальні набори", "Тестова кампанія для перевірки повернення внеску.", "1", input);
  await funderPage.getByRole("heading", { name: "Майстерня спільноти" }).waitFor();
  await funderPage.getByRole("heading", { name: "Збір на навчальні набори" }).waitFor();
  await screenshot(authorPage, "01_campaigns_author.png");

  await verifyContributionError(funderPage, crowd, backer, sent, rejections);

  for (const [id, value] of [[0, "0.8"], [1, "0.1"]]) {
    const card = funderPage.locator(`[data-campaign="${id}"]`);
    await card.getByLabel("Сума внеску (ETH)").fill(value);
    await card.getByRole("button", { name: "Зробити внесок" }).click();
    await confirm(funderPage, "Внесок");
  }
  assert.equal(await crowd.totalEscrow(), parseEther("0.9"));
  await screenshot(funderPage, "02_contributions_backer.png");

  const deadline = Number((await crowd.getCampaign(1)).deadline);
  await rpc.send("evm_setNextBlockTimestamp", [deadline]);
  await rpc.send("evm_mine", []);
  for (const id of [0, 1]) {
    await funderPage.locator(`[data-campaign="${id}"]`).getByRole("button", { name: "Завершити кампанію" }).click();
    await confirm(funderPage, "Завершення кампанії");
  }

  const creatorBefore = await rpc.getBalance(creator);
  await authorPage.getByRole("button", { name: "Забрати кошти" }).click();
  await confirm(authorPage, "Виплата автору");
  const payoutReceipt = await rpc.getTransactionReceipt(sent.at(-1).hash);
  const creatorGain = (await rpc.getBalance(creator)) - creatorBefore + payoutReceipt.fee;
  assert.equal(creatorGain, parseEther("0.8"));
  assert.equal(await crowd.totalEscrow(), parseEther("0.1"));
  await screenshot(authorPage, "03_creator_payout.png");

  const backerBefore = await rpc.getBalance(backer);
  await funderPage.getByRole("button", { name: "Повернути внесок" }).click();
  await confirm(funderPage, "Повернення внеску");
  const refundReceipt = await rpc.getTransactionReceipt(sent.at(-1).hash);
  const backerRefund = (await rpc.getBalance(backer)) - backerBefore + refundReceipt.fee;
  assert.equal(backerRefund, parseEther("0.1"));
  assert.equal(await crowd.totalEscrow(), 0n);
  await screenshot(funderPage, "04_backer_refund.png");

  await funderPage.getByRole("button", { name: "Отримати CFW" }).click();
  await confirm(funderPage, "Видача винагороди");
  assert.equal(await token.balanceOf(backer), parseEther("0.8"));
  await funderPage.getByText("Нараховано винагороду", { exact: true }).waitFor();
  await screenshot(funderPage, "05_reward_and_history.png");

  const receipts = [];
  for (const tx of sent) {
    const receipt = await rpc.getTransactionReceipt(tx.hash);
    assert(receipt?.status === 1);
    receipts.push({ ...tx, blockNumber: receipt.blockNumber, status: receipt.status, gasUsed: Number(receipt.gasUsed) });
  }
  assert.equal(receipts.length, 9);
  await save("anvil-campaign-receipts.json", receipts);
  logger("USER_FLOW", { creator, backer, creatorGainWei: creatorGain.toString(), refundWei: backerRefund.toString(),
    rewardUnits: (await token.balanceOf(backer)).toString(), escrowWei: (await crowd.totalEscrow()).toString(),
    statuses: [(await crowd.getCampaign(0)).status.toString(), (await crowd.getCampaign(1)).status.toString()], receipts: receipts.length });

  const snapshot = await rpc.send("evm_snapshot", []);
  const author = crowd.connect(await rpc.getSigner(creator));
  const orphanTx = await author.createCampaign("Гілка до реорганізації", "Контрольна подія", 1n, deadline + 900);
  await orphanTx.wait();
  await waitFor(async () => (await json(api + "/api/history?campaign=2")).items
    .find(event => event.transactionHash === orphanTx.hash), "Індексація відкинутої гілки");
  assert(await rpc.send("evm_revert", [snapshot]));
  const replacement = await author.createCampaign("Канонічна гілка", "Подія після відновлення", 2n, deadline + 900);
  await replacement.wait();
  const canonical = await waitFor(async () => {
    const events = await json(api + "/api/history?campaign=2");
    return events.items.length === 1 && events.items[0].transactionHash === replacement.hash && events;
  }, "Заміна історії після реорганізації");
  await stop(indexer);
  indexer = start(process.execPath, ["indexer/server.mjs"], "indexer-restarted.log", indexerEnv);
  const restarted = await waitFor(async () => {
    const events = await json(api + "/api/history?campaign=2");
    return events.items[0]?.transactionHash === replacement.hash && events;
  }, "Відновлення індексатора з диска");
  assert.deepEqual(restarted, canonical);
  const evidence = { orphan: orphanTx.hash, replacement: replacement.hash, restoredFromDisk: true,
    eventCountForCampaign: restarted.total, canonical: restarted.items[0] };
  await save("indexer-reorg.json", evidence);
  logger("INDEXER_REORG", evidence);
  logger("PASS", { users: 2, productionContracts: 3, scenarios: 2, adapter: "Anvil EIP-1193" });
}

try {
  await main();
} catch (error) {
  console.error(error);
  if (browser) {
    const pages = browser.contexts().flatMap(context => context.pages());
    for (let i = 0; i < pages.length; ++i) {
      await screenshot(pages[i], `diagnostic-${i}.png`).catch(() => undefined);
    }
  }
  process.exitCode = 1;
} finally {
  await browser?.close();
  for (const process of processes.reverse()) await stop(process);
  rpc.destroy();
}
