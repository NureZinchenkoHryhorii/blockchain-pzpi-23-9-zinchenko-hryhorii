import { mkdir, readFile, writeFile } from "node:fs/promises";
import { getAddress } from "ethers";

const chainId = Number(process.argv[2]);
if (![31337, 11155111].includes(chainId)) throw new Error("Підтримуються тільки Anvil та Sepolia");
const destination = process.argv[3] ?? `deployments/${chainId}.json`;
const broadcast = JSON.parse(await readFile(`broadcast/Deploy.s.sol/${chainId}/run-latest.json`, "utf8"));
const contractNames = { CreatorRegistry: "registry", RewardToken: "token", Crowdfunding: "crowdfunding" };
const addresses = {};
const receipts = broadcast.receipts.map(receipt => {
  const tx = broadcast.transactions.find(item => item.hash === receipt.transactionHash);
  if (!tx || Number(receipt.status) !== 1) throw new Error("Відсутня успішна квитанція розгортання");
  const contractAddress = receipt.contractAddress ? getAddress(receipt.contractAddress) : null;
  if (contractAddress && contractNames[tx.contractName]) addresses[contractNames[tx.contractName]] = contractAddress;
  return { action: tx.function ?? tx.contractName, hash: receipt.transactionHash, status: Number(receipt.status),
    blockNumber: Number(receipt.blockNumber), gasUsed: Number(receipt.gasUsed), from: receipt.from,
    to: receipt.to, contractAddress,
    ...(chainId === 11155111 ? { transactionUrl: `https://sepolia.etherscan.io/tx/${receipt.transactionHash}` } : {}) };
});
if (Object.keys(addresses).length !== 3 || receipts.length < 5) throw new Error("Неповне розгортання");
const deployment = { chainId, addresses, startBlock: Math.min(...receipts.map(receipt => receipt.blockNumber)), receipts };
await mkdir("deployments", { recursive: true });
await writeFile(destination, JSON.stringify(deployment, null, 2) + "\n");
console.log(JSON.stringify(deployment, null, 2));
