import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { BrowserProvider, Contract, JsonRpcProvider, ZeroAddress, ZeroHash, getAddress,
  parseEther, toQuantity, type ContractTransactionResponse } from "ethers";
import { abis, anvilRpc, api, date, eth, injected, networks, readableError, short,
  type Activity, type Config, type History } from "./chain";
import "./style.css";

const MAX_PAGE = 6;
const statuses = ["", "Активна", "Успішна", "Неуспішна", "Виплачено"];
const activityLabels: Record<string, string> = {
  CampaignCreated: "Створено кампанію", Contributed: "Зараховано внесок", CampaignFinalized: "Завершено кампанію",
  FundsWithdrawn: "Виплачено автору", RefundClaimed: "Повернуто внесок", RewardClaimed: "Нараховано винагороду",
  RoleGranted: "Надано роль", RoleRevoked: "Відкликано роль", Paused: "Роботу призупинено",
  Unpaused: "Роботу відновлено", Transfer: "Переказ CFW", Approval: "Підтверджено дозвіл CFW",
};
type Campaign = {
  id: bigint; title: string; description: string; creator: string; goal: bigint;
  raised: bigint; deadline: bigint; status: number; own: bigint; rewarded: boolean;
};
type Board = {
  campaigns: Campaign[]; total: number; admin: boolean; creator: boolean;
  paused: boolean; tokens: bigint; now: number;
};
type Notice = { kind: "pending" | "ok" | "error"; message: string; hash?: string };
const emptyBoard: Board = { campaigns: [], total: 0, admin: false, creator: false, paused: false, tokens: 0n, now: 0 };

function defaultDeadline() {
  const next = new Date(Date.now() + 24 * 60 * 60 * 1000);
  return new Date(next.getTime() - next.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function App() {
  const [config, setConfig] = useState<Config>();
  const [account, setAccount] = useState("");
  const [chain, setChain] = useState(0);
  const [board, setBoard] = useState<Board>(emptyBoard);
  const [page, setPage] = useState(0);
  const [history, setHistory] = useState<History>();
  const [historyPage, setHistoryPage] = useState(0);
  const [notice, setNotice] = useState<Notice>();
  const [loadError, setLoadError] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [amounts, setAmounts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  const readProvider = useMemo(() => {
    if (config?.chainId === 31337) return new JsonRpcProvider(anvilRpc, 31337, { cacheTimeout: -1 });
    const wallet = injected();
    return config && chain === config.chainId && wallet ? new BrowserProvider(wallet, chain) : undefined;
  }, [config, chain]);
  const wrongChain = Boolean(account && config && chain !== config.chainId);
  const ready = Boolean(account && config && chain === config.chainId && !busy);

  const updateWallet = useCallback(async () => {
    const wallet = injected();
    if (!wallet) return;
    const [accounts, chainId] = await Promise.all([
      wallet.request({ method: "eth_accounts" }), wallet.request({ method: "eth_chainId" }),
    ]) as [string[], string];
    setAccount(accounts[0] ? getAddress(accounts[0]) : "");
    setChain(Number(chainId));
  }, []);

  useEffect(() => {
    const wallet = injected();
    const update = () => { void updateWallet().catch(() => undefined); };
    update();
    wallet?.on?.("accountsChanged", update);
    wallet?.on?.("chainChanged", update);
    let cancel = false;
    async function readConfig() {
      try {
        const response = await fetch(api + "/api/config");
        if (!response.ok) throw new Error();
        const value = await response.json() as Config;
        if (!(value.chainId in networks)) throw new Error();
        if (!cancel) { setConfig(previous => JSON.stringify(previous) === JSON.stringify(value) ? previous : value); }
      } catch {
        if (!cancel) setLoadError("Запустіть індексатор CrowdFund, щоб завантажити адреси контрактів.");
      }
    }
    void readConfig();
    const timer = setInterval(() => { if (!cancel) void readConfig(); }, 5000);
    return () => {
      cancel = true;
      clearInterval(timer);
      wallet?.removeListener?.("accountsChanged", update);
      wallet?.removeListener?.("chainChanged", update);
    };
  }, [updateWallet]);

  useEffect(() => () => readProvider?.destroy(), [readProvider]);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    if (!config || !readProvider) return;
    const crowd = new Contract(config.addresses.crowdfunding, abis.crowdfunding, readProvider);
    const registry = new Contract(config.addresses.registry, abis.registry, readProvider);
    const token = new Contract(config.addresses.token, abis.token, readProvider);
    try {
      const current = account || ZeroAddress;
      const [result, paused, admin, creator, tokens, block] = await Promise.all([
        crowd.getCampaignPage(page * MAX_PAGE, MAX_PAGE), crowd.paused(),
        registry.hasRole(ZeroHash, current), registry.isCreator(current),
        token.balanceOf(current), readProvider.getBlock("latest"),
      ]);
      const campaigns = await Promise.all(Array.from(result[0] as Campaign[], async (item, index) => {
        const id = BigInt(page * MAX_PAGE + index);
        const [own, rewarded] = await crowd.contributionOf(id, current);
        return { id, title: item.title, description: item.description, creator: item.creator,
          goal: item.goal, raised: item.raised, deadline: item.deadline, status: Number(item.status), own, rewarded };
      }));
      if (!signal?.aborted) {
        setBoard({ campaigns, total: Number(result[1]), paused, admin, creator, tokens, now: block?.timestamp ?? 0 });
        setLoadError("");
      }
    } catch {
      if (!signal?.aborted) {
        if (page > 0) setPage(0);
        else setLoadError("Не вдалося прочитати кампанії. Перевірте, чи працює обрана тестова мережа.");
      }
    }
  }, [account, config, page, readProvider]);

  const refreshHistory = useCallback(async (signal?: AbortSignal) => {
    try {
      const response = await fetch(`${api}/api/history?limit=8&offset=${8 * historyPage}`, { signal });
      if (!response.ok) throw new Error();
      const value = await response.json() as History;
      if (!signal?.aborted) setHistory(value);
    } catch { if (!signal?.aborted) setHistory(undefined); }
  }, [historyPage]);

  useEffect(() => {
    const controller = new AbortController();
    const update = () => { void refresh(controller.signal); void refreshHistory(controller.signal); };
    update();
    const timer = setInterval(update, 3500);
    const filters = Object.values(config?.addresses ?? {}).map(address => ({ address }));
    if (readProvider) {
      for (const filter of filters) void readProvider.on(filter, update).catch(() => undefined);
    }
    return () => {
      controller.abort();
      clearInterval(timer);
      if (readProvider) {
        for (const filter of filters) void readProvider.off(filter, update).catch(() => undefined);
      }
    };
  }, [config, readProvider, refresh, refreshHistory]);

  async function connect() {
    try {
      const wallet = injected();
      if (!wallet) {
        setNotice({ kind: "error", message: "Встановіть MetaMask і відкрийте сторінку у браузері з розширенням." });
        return;
      }
      await wallet.request({ method: "eth_requestAccounts" });
      await updateWallet();
      setNotice(undefined);
    } catch (error) { setNotice({ kind: "error", message: readableError(error) }); }
  }

  async function switchChain() {
    const wallet = injected();
    if (!wallet || !config) return;
    const chainId = toQuantity(config.chainId);
    try {
      await wallet.request({ method: "wallet_switchEthereumChain", params: [{ chainId }] });
    } catch (error) {
      if ((error as { code?: number }).code !== 4902) {
        setNotice({ kind: "error", message: readableError(error) });
        return;
      }
      try {
        const local = config.chainId === 31337;
        await wallet.request({ method: "wallet_addEthereumChain", params: [{
          chainId, chainName: networks[config.chainId],
          rpcUrls: [local ? anvilRpc : "https://rpc.sepolia.org"],
          nativeCurrency: { name: "Ether", symbol: "ETH", decimals: 18 },
          ...(local ? {} : { blockExplorerUrls: ["https://sepolia.etherscan.io"] }),
        }] });
        await wallet.request({ method: "wallet_switchEthereumChain", params: [{ chainId }] });
      } catch (failure) { setNotice({ kind: "error", message: readableError(failure) }); }
    } finally { void updateWallet().catch(() => undefined); }
  }

  async function send(label: string, contract: keyof typeof abis,
      action: (writer: Contract) => Promise<ContractTransactionResponse>) {
    const wallet = injected();
    if (!ready || !config || !wallet) return false;
    setBusy(true);
    setNotice({ kind: "pending", message: `${label}. Підтвердьте транзакцію в гаманці.` });
    let provider: BrowserProvider | undefined;
    try {
      provider = new BrowserProvider(wallet, config.chainId);
      const writer = new Contract(config.addresses[contract], abis[contract], await provider.getSigner(account));
      const tx = await action(writer);
      setNotice({ kind: "pending", message: `${label}. Очікуємо підтвердження мережі.`, hash: tx.hash });
      const receipt = await tx.wait();
      if (receipt?.status !== 1) throw new Error("Transaction not confirmed");
      setNotice({ kind: "ok", message: `${label}. Підтверджено у блоці №${receipt.blockNumber}.`, hash: tx.hash });
      await Promise.all([refresh(), refreshHistory()]);
      return true;
    } catch (error) {
      setNotice({ kind: "error", message: readableError(error) });
      return false;
    } finally { provider?.destroy(); setBusy(false); }
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const title = String(values.get("title")).trim();
    const description = String(values.get("description")).trim();
    const deadline = Math.floor(new Date(String(values.get("deadline"))).getTime() / 1000);
    if (!title || !description || new TextEncoder().encode(title).length > 80 ||
        new TextEncoder().encode(description).length > 512 || deadline <= board.now) {
      setNotice({ kind: "error", message: "Перевірте назву, опис і майбутній дедлайн кампанії." });
      return;
    }
    if (await send("Створення кампанії", "crowdfunding",
      contract => contract.createCampaign(title, description, parseEther(String(values.get("goal"))), deadline))) {
      setPage(0); setFormOpen(false);
    }
  }

  return <>
    <header className="top"><div className="shell nav">
      <a href="#" className="brand"><span className="mark" aria-hidden="true">✦</span> CrowdFund</a>
      <nav aria-label="Розділи"><a href="#campaigns">Кампанії</a><a href="#history">Історія</a></nav>
      <div className="navigator">
        {config && <span className="network"><i />{networks[config.chainId]}</span>}
        {account ? <span className="account" title={account}>{short(account)}</span> :
          <button className="button primary compact" onClick={connect}>Підключити MetaMask</button>}
      </div>
    </div></header>
    <main className="shell">
      <section className="hero">
        <div>
          {config && <span className="eyebrow">Тестова мережа Ethereum</span>}
          <h1>Кампанії фінансування</h1>
          <p>Підтримайте збір або створіть власний. Якщо цілі не досягнуто, внесок можна повернути.</p>
        </div>
        <dl className="stats">
          <div><dt>Кампаній</dt><dd>{board.total}</dd></div>
          <div><dt>Баланс винагород</dt><dd>{eth(board.tokens)} <small>CFW</small></dd></div>
          <div><dt>Роль</dt><dd className="role">{account ? board.admin && board.creator ? "Адмін і автор"
            : board.admin ? "Адміністратор" : board.creator ? "Автор" : "Вкладник" : "Гість"}</dd></div>
        </dl>
      </section>
      {wrongChain && <div className="banner error">Гаманець у мережі {chain}. Потрібна мережа {config && networks[config.chainId]}.
        <button className="button secondary compact" onClick={switchChain}>Перемкнути мережу</button></div>}
      {board.paused && <div className="banner error">Внески та виплати тимчасово призупинено.</div>}
      {loadError && <div className="banner error" role="status">{loadError}</div>}
      {config?.chainId === 11155111 && !readProvider && <div className="banner">Підключіть MetaMask до Sepolia для читання кампаній.</div>}
      {notice && <div className={`banner ${notice.kind}`} role="status">
        <span>{notice.message}</span>{notice.hash && (config?.chainId === 11155111 ?
          <a href={`https://sepolia.etherscan.io/tx/${notice.hash}`} target="_blank" rel="noreferrer">Транзакція ↗</a> :
          <code title={notice.hash}>{short(notice.hash)}</code>)}</div>}
      <section id="campaigns" className="section">
        <div className="section-line"><div><h2>Кампанії</h2><p>Мета, внески та стан кожного збору</p></div>
          {board.creator && <button className="button primary" disabled={!ready || board.paused}
            onClick={() => setFormOpen(!formOpen)}>{formOpen ? "Закрити форму" : "Створити кампанію"}</button>}</div>
        {formOpen && ready && board.creator && <form className="panel create" onSubmit={create}>
          <div className="form-grid">
            <label>Назва<input name="title" required maxLength={80}/></label>
            <label>Ціль (ETH)<input name="goal" type="number" step="any" min="0.000000000000000001" required /></label>
            <label>Дедлайн<input name="deadline" type="datetime-local" defaultValue={defaultDeadline()} required /></label>
          </div>
          <label>Опис<textarea name="description" required maxLength={512} rows={3}/></label>
          <button className="button primary" type="submit">Підтвердити створення</button>
        </form>}
        {board.total === 0 && !loadError && <div className="panel empty">Кампанії ще не створено.</div>}
        <div className="campaigns">
          {board.campaigns.map(c => {
            const id = c.id.toString();
            const expired = board.now >= Number(c.deadline);
            const canContribute = c.status === 1 && !expired;
            const canFinalize = c.status === 1 && expired;
            const canWithdraw = c.status === 2 && account.toLowerCase() === c.creator.toLowerCase();
            const percent = Number(c.raised * 100n / c.goal);
            return <article className="panel campaign" key={id} data-campaign={id}>
              <div className="card-top"><span className="serial">Кампанія №{id}</span>
                <span className={`state state-${c.status}`}>{canFinalize ? "До завершення" : statuses[c.status]}</span></div>
              <h3>{c.title}</h3><p className="description">{c.description}</p>
              <div className="amount"><strong>{eth(c.raised)} ETH</strong><span>ціль {eth(c.goal)} ETH</span></div>
              <progress max={100} value={Math.min(percent, 100)} aria-label="Прогрес збору" />
              <dl className="facts">
                <div><dt>Дедлайн</dt><dd>{date(Number(c.deadline))}</dd></div>
                <div><dt>Автор</dt><dd title={c.creator}>{short(c.creator)}</dd></div>
                {account && <div><dt>Ваш внесок</dt><dd>{eth(c.own)} ETH</dd></div>}
              </dl>
              <div className="action">
                {canContribute && <form onSubmit={e => {
                  e.preventDefault();
                  const amount = amounts[id] ?? "";
                  void send("Внесок", "crowdfunding", contract => contract.contribute(c.id, { value: parseEther(amount) }));
                }}><input aria-label="Сума внеску (ETH)" placeholder="0,00 ETH" required type="number" step="any"
                    min="0.000000000000000001" value={amounts[id] || ""} onChange={e => setAmounts({ ...amounts, [id]: e.target.value })} />
                  <button className="button primary" disabled={!ready || board.paused}>Зробити внесок</button></form>}
                {canFinalize && <button className="button secondary" disabled={!ready}
                  onClick={() => send("Завершення кампанії", "crowdfunding", contract => contract.finalize(c.id))}>Завершити кампанію</button>}
                {canWithdraw && <button className="button primary" disabled={!ready || board.paused}
                  onClick={() => send("Виплата автору", "crowdfunding", contract => contract.withdraw(c.id))}>Забрати кошти</button>}
                {c.status === 3 && c.own > 0n && <button className="button secondary" disabled={!ready || board.paused}
                  onClick={() => send("Повернення внеску", "crowdfunding", contract => contract.refund(c.id))}>Повернути внесок</button>}
                {(c.status === 2 || c.status === 4) && c.own > 0n && (c.rewarded ?
                  <span className="token-note">✓ Винагороду отримано</span> :
                  <button className="button secondary" disabled={!ready || board.paused}
                    onClick={() => send("Видача винагороди", "crowdfunding", contract => contract.claimReward(c.id))}>Отримати CFW</button>)}
              </div>
            </article>;
          })}
        </div>
        {board.total > MAX_PAGE && <Pager page={page} total={board.total} size={MAX_PAGE} change={setPage} />}
      </section>
      {board.admin && <section className="section panel admin"><h2>Реєстр авторів</h2>
        <form onSubmit={event => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          void send("Оновлення ролі", "registry", contract =>
            contract.setCreator(getAddress(String(values.get("address"))), values.get("role") === "grant"));
        }}>
          <label>Адреса автора<input name="address" placeholder="0x…" required /></label>
          <label>Дія<select name="role"><option value="grant">Надати роль</option><option value="revoke">Відкликати роль</option></select></label>
          <button className="button secondary" disabled={!ready}>Зберегти</button>
        </form></section>}
      <section id="history" className="section">
        <div className="section-line"><div><h2>Історія операцій</h2>
          <p>{history?.indexedTo != null ? `Події індексовано до блока №${history.indexedTo}` :
            "Події з локального індексатора"}</p></div></div>
        <div className="panel history">
          {history?.items.length ? <table><thead><tr><th>Подія</th><th>Дані</th><th>Блок</th><th>Транзакція</th></tr></thead>
            <tbody>{history.items.map(item => <HistoryRow key={item.key} item={item} config={config}/>)}</tbody></table>
            : <p>{history ? "Подій ще немає." : "Індексатор наразі недоступний."}</p>}
        </div>
        {history && history.total > 8 && <Pager page={historyPage} total={history.total} size={8} change={setHistoryPage} />}
      </section>
    </main>
    <footer><div className="shell"><span>CrowdFund</span><span>ПЗ № 2 · Зінченко Г. Є. · ПЗПІ-23-9</span></div></footer>
  </>;
}

function Pager({ page, total, size, change }: { page: number; total: number; size: number; change: (page: number) => void }) {
  return <div className="pager">
    <button className="button secondary compact" disabled={page === 0} onClick={() => change(page - 1)}>Назад</button>
    <span>Сторінка {page + 1} із {Math.ceil(total / size)}</span>
    <button className="button secondary compact" disabled={(page + 1) * size >= total} onClick={() => change(page + 1)}>Далі</button>
  </div>;
}

function HistoryRow({ item, config }: { item: Activity; config?: Config }) {
  const value = item.args.amount ?? item.args.value;
  const unit = item.event === "RewardClaimed" || item.contract === "token" ? "CFW" : "ETH";
  const details = [item.args.id !== undefined ? `№${item.args.id}` : "",
    value !== undefined ? `${eth(BigInt(value))} ${unit}` : item.args.title ?? ""].filter(Boolean).join(" · ");
  return <tr>
    <td>{activityLabels[item.event] ?? item.event}</td><td>{details || "—"}</td>
    <td title={date(item.timestamp)}>{item.blockNumber}</td>
    <td>{config?.chainId === 11155111 ? <a href={`https://sepolia.etherscan.io/tx/${item.transactionHash}`}
      target="_blank" rel="noreferrer">{short(item.transactionHash)}</a> :
      <code title={item.transactionHash}>{short(item.transactionHash)}</code>}</td>
  </tr>;
}

createRoot(document.getElementById("root")!).render(<App />);
