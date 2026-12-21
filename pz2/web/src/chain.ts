import { Interface, formatEther, type Eip1193Provider } from "ethers";
import crowdAbi from "../../shared/Crowdfunding.json";
import registryAbi from "../../shared/CreatorRegistry.json";
import tokenAbi from "../../shared/RewardToken.json";

export const abis = { crowdfunding: crowdAbi, registry: registryAbi, token: tokenAbi };
export const api = (import.meta.env.VITE_INDEXER_URL || "http://127.0.0.1:8787").replace(/\/$/, "");
export const anvilRpc = import.meta.env.VITE_ANVIL_RPC_URL || "http://127.0.0.1:8545";
export const networks = { 31337: "Anvil", 11155111: "Sepolia" } as const;

export type Wallet = Eip1193Provider & {
  on?: (event: string, handler: (...args: unknown[]) => void) => void;
  removeListener?: (event: string, handler: (...args: unknown[]) => void) => void;
};
export function injected(): Wallet | undefined {
  return (window as Window & { ethereum?: Wallet }).ethereum;
}
export type Config = {
  chainId: keyof typeof networks;
  startBlock: number;
  addresses: Record<keyof typeof abis, string>;
};

export type Activity = {
  key: string;
  contract: string;
  event: string;
  transactionHash: string;
  timestamp: number;
  blockNumber: number;
  args: Record<string, string>;
};
export type History = { items: Activity[]; indexedTo: number | null; total: number };

export const short = (address: string) => `${address.slice(0, 6)}…${address.slice(-4)}`;
export const eth = (value: bigint) => formatEther(value).replace(/\.0$/, "");
export const date = (seconds: number) => new Date(seconds * 1000).toLocaleString("uk-UA", {
  day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
});

const errors: Record<string, string> = {
  NotCreator: "Створювати кампанії можуть лише зареєстровані автори.",
  InvalidText: "Перевірте довжину назви (до 80 байтів) та опису (до 512 байтів).",
  InvalidGoal: "Ціль має бути більшою за нуль.",
  InvalidDeadline: "Дедлайн має бути пізніше за поточний час мережі.",
  DeadlineReached: "Дедлайн минув. Внески вже закриті.",
  DeadlinePending: "Кампанія ще приймає внески.",
  WrongStatus: "Дія недоступна на поточному етапі кампанії.",
  NotCampaignOwner: "Вилучити кошти може тільки автор цієї кампанії.",
  ZeroContribution: "Введіть суму внеску більше нуля.",
  ContributionTooLarge: "Сума перевищує допустиму межу внеску.",
  NothingToClaim: "Для цього рахунку немає доступної виплати.",
  RewardAlreadyClaimed: "Цю винагороду вже отримано.",
  EnforcedPause: "Операції тимчасово призупинені адміністратором.",
  AccessControlUnauthorizedAccount: "Цій адресі бракує повноважень для дії.",
  TransferFailed: "Адреса отримувача відхилила переказ ETH. Стан внеску збережено.",
  ReentrancyGuardReentrantCall: "Контракт заблокував вкладений виклик.",
  ZeroAccount: "Вкажіть ненульову адресу.",
};
const interfaces = Object.values(abis).map(value => new Interface(value));
const field = (value: unknown, key: string): unknown => value && typeof value === "object"
  ? (value as Record<string, unknown>)[key] : undefined;

export function readableError(error: unknown): string {
  const nested = field(field(error, "info"), "error");
  const code = field(error, "code") ?? field(nested, "code");
  if (code === 4001 || code === "ACTION_REJECTED") return "Ви відхилили запит у гаманці.";
  if (code === "INSUFFICIENT_FUNDS") return "Недостатньо ETH для суми внеску й комісії.";
  const revertName = field(field(error, "revert"), "name");
  if (typeof revertName === "string" && errors[revertName]) return errors[revertName];
  const data = field(error, "data") ?? field(nested, "data");
  if (typeof data === "string") {
    for (const abi of interfaces) {
      try {
        const name = abi.parseError(data)?.name;
        if (name && errors[name]) return errors[name];
      } catch { /* Continue with other interfaces. */ }
    }
  }
  if (code === "INVALID_ARGUMENT" || code === "NUMERIC_FAULT") return "Перевірте формат адреси або суми ETH.";
  return "Операцію не виконано. Перевірте мережу, баланс і поточний стан кампанії.";
}
