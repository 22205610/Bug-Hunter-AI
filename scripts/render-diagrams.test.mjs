// Tests for render-diagrams.mjs. Run: npm --prefix scripts test
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import { renderMermaid } from "@mermaid-js/mermaid-cli";
import puppeteer from "puppeteer";

import { extractDiagrams, findChromium } from "./render-diagrams.mjs";

test("extracts only mermaid fences", () => {
  const md = "# T\n```mermaid\nflowchart LR\n  a-->b\n```\n```python\nx = 1\n```\n```mermaid\nerDiagram\n```\n";
  const diagrams = extractDiagrams(md);
  assert.equal(diagrams.length, 2);
  assert.match(diagrams[0], /^flowchart LR/);
  assert.match(diagrams[1], /^erDiagram/);
});

test("finds no diagrams in plain markdown", () => {
  assert.deepEqual(extractDiagrams("no diagrams here"), []);
});

test("renders a valid diagram and rejects a broken one", async () => {
  const browser = await puppeteer.launch({ headless: true, executablePath: findChromium(), args: ["--no-sandbox"] });
  try {
    const { data } = await renderMermaid(browser, "flowchart LR\n  a-->b", "svg");
    assert.match(Buffer.from(data).toString(), /<svg/);
    await assert.rejects(renderMermaid(browser, "flowchart LR\n  a-->>>[[b", "svg"));
  } finally {
    await browser.close();
  }
});

test("CLI exits non-zero when a document contains a broken diagram", () => {
  const dir = mkdtempSync(join(tmpdir(), "diagrams-"));
  try {
    writeFileSync(join(dir, "bad.md"), "```mermaid\nsequenceDiagram\n  A->>\n```\n");
    assert.throws(() =>
      execFileSync("node", ["render-diagrams.mjs", "--root", dir], { cwd: import.meta.dirname, stdio: "pipe" }),
    );
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
