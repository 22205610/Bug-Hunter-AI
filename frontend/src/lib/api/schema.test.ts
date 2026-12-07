/**
 * schema.d.ts must match docs/architecture/openapi.yaml: after changing the contract, run
 * `npm run api:types`. A stale file would let the dashboard compile against an API that no
 * longer exists.
 */
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

const root = resolve(__dirname, "../../..");

describe("generated API types", () => {
  it("are up to date with the OpenAPI contract", () => {
    const generated = execFileSync(
      process.execPath,
      [
        resolve(root, "node_modules/openapi-typescript/bin/cli.js"),
        resolve(root, "../docs/architecture/openapi.yaml"),
      ],
      { encoding: "utf8" },
    );
    const committed = readFileSync(resolve(__dirname, "schema.d.ts"), "utf8");

    expect(committed, "schema.d.ts is stale: run `npm run api:types`").toBe(generated);
  }, 30_000);
});
