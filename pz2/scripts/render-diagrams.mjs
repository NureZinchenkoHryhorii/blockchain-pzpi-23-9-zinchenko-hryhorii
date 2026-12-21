import { existsSync } from "node:fs";
import { mkdir, readFile } from "node:fs/promises";
import { resolve, sep } from "node:path";
import { chromium } from "playwright-core";

const output = resolve(process.argv[2] ?? "runtime/diagrams");
const vendor = resolve("node_modules/mermaid/dist");
const chrome = process.env.CHROME_PATH || [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
].find(existsSync);
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ executablePath: chrome, headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 2 });
  await page.route("http://crowdfund-diagrams.local/**", async route => {
    const { pathname } = new URL(route.request().url());
    if (pathname === "/") {
      return route.fulfill({ contentType: "text/html", body:
        '<html lang="uk"><meta charset="utf-8"><style>body{margin:0;background:#fff} main{display:inline-block;padding:28px} div{max-width:1280px}</style><main><div id="diagram"></div></main></html>' });
    }
    const filename = resolve(vendor, "." + pathname);
    if (!filename.startsWith(vendor + sep)) return route.abort();
    return route.fulfill({ path: filename, contentType: "text/javascript" });
  });
  await page.goto("http://crowdfund-diagrams.local/");
  for (const name of ["architecture", "states"]) {
    const source = await readFile(`docs/${name}.mmd`, "utf8");
    await page.evaluate(async ({ source, name }) => {
      const engine = (await import("/mermaid.esm.min.mjs")).default;
      engine.initialize({
        startOnLoad: false, securityLevel: "strict", theme: "base",
        themeVariables: { fontFamily: "Segoe UI, Arial", primaryColor: "#eaf4e9", primaryTextColor: "#183830",
          primaryBorderColor: "#3e745d", lineColor: "#3e745d", secondaryColor: "#eef0f6", fontSize: "16px" },
      });
      const { svg } = await engine.render(name, source);
      const container = document.getElementById("diagram");
      container.innerHTML = svg;
      const diagram = container.querySelector("svg");
      const width = Math.min(1150, Math.max(800, Math.ceil(diagram.viewBox.baseVal.width)));
      container.style.width = width + "px";
      diagram.style.width = width + "px";
      diagram.style.maxWidth = "none";
      diagram.style.height = "auto";
    }, { source, name });
    await page.locator("main").screenshot({ path: resolve(output, name + ".png") });
    console.log(`Rendered ${name}.mmd → ${name}.png`);
  }
} finally { await browser.close(); }
