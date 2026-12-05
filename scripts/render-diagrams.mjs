// Render every ```mermaid block in README.md and docs/**/*.md with the real Mermaid renderer.
// A syntax error in any diagram fails with a non-zero exit code and the file and diagram number.
//
// Browser: set PUPPETEER_EXECUTABLE_PATH, otherwise Playwright's cached Chromium is used if found.
// Usage: npm --prefix scripts run diagrams [-- --out <dir>] [-- --root <dir>]
//   --out   also write each diagram as SVG into <dir> (for visual review)
//   --root  check every .md file under <dir> instead of README.md + docs/ (used by tests)

import { renderMermaid } from "@mermaid-js/mermaid-cli";
import { existsSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");

function markdownFiles(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (name === "node_modules" || name.startsWith(".")) return [];
    if (statSync(path).isDirectory()) return markdownFiles(path);
    return name.endsWith(".md") ? [path] : [];
  });
}

export function extractDiagrams(markdown) {
  return [...markdown.matchAll(/^```mermaid\n([\s\S]*?)^```/gm)].map((m) => m[1]);
}

export function findChromium() {
  if (process.env.PUPPETEER_EXECUTABLE_PATH) return process.env.PUPPETEER_EXECUTABLE_PATH;
  const cache = join(homedir(), "Library/Caches/ms-playwright");
  if (!existsSync(cache)) return undefined; // let puppeteer use its own browser
  for (const dir of readdirSync(cache).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse()) {
    const app = join(cache, dir, "chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing");
    if (existsSync(app)) return app;
  }
  return undefined;
}

async function main() {
  const arg = (name) => {
    const i = process.argv.indexOf(name);
    return i > -1 ? resolve(process.argv[i + 1]) : undefined;
  };
  const outDir = arg("--out");
  const root = arg("--root");
  const files = root ? markdownFiles(root) : [join(ROOT, "README.md"), ...markdownFiles(join(ROOT, "docs"))];
  const browser = await puppeteer.launch({ headless: true, executablePath: findChromium(), args: ["--no-sandbox"] });
  let total = 0;
  const failures = [];
  try {
    for (const file of files) {
      const diagrams = extractDiagrams(readFileSync(file, "utf8"));
      for (const [i, code] of diagrams.entries()) {
        total += 1;
        const label = `${relative(root ?? ROOT, file)} #${i + 1}`;
        try {
          const { data } = await renderMermaid(browser, code, "svg");
          if (outDir) {
            mkdirSync(outDir, { recursive: true });
            writeFileSync(join(outDir, `${label.replace(/[^\w.-]+/g, "_")}.svg`), data);
          }
          console.log(`ok    ${label}`);
        } catch (err) {
          failures.push(label);
          console.error(`FAIL  ${label}: ${String(err?.message ?? err).split("\n")[0]}`);
        }
      }
    }
  } finally {
    await browser.close();
  }
  console.log(`${total - failures.length}/${total} diagrams rendered`);
  if (total === 0 || failures.length) process.exit(1);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  await main();
}
