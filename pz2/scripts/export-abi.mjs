import { readFile, mkdir, writeFile } from "node:fs/promises";

await mkdir(new URL("../shared/", import.meta.url), { recursive: true });
for (const name of ["Crowdfunding", "CreatorRegistry", "RewardToken"]) {
  const { abi } = JSON.parse(await readFile(new URL(`../out/${name}.sol/${name}.json`, import.meta.url)));
  await writeFile(new URL(`../shared/${name}.json`, import.meta.url), JSON.stringify(abi, null, 2) + "\n");
}
