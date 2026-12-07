// @vitest-environment node
import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { CSP, config, proxy } from "./proxy";

const nonceOf = (policy: string | null) => /'nonce-([^']+)'/.exec(policy ?? "")?.[1];

describe("proxy", () => {
  it("gives the page and the renderer the same CSP, with a nonce", () => {
    const response = proxy(new NextRequest("http://localhost:3000/login"));
    const sent = response.headers.get(CSP);
    // NextResponse.next() passes the changed request headers on as x-middleware-request-*.
    const forwarded = response.headers.get(`x-middleware-request-${CSP.toLowerCase()}`);

    expect(nonceOf(sent)).toBeTruthy();
    expect(forwarded).toBe(sent);
  });

  it("uses a new nonce for every request", () => {
    const nonces = new Set(
      Array.from({ length: 20 }, () =>
        nonceOf(proxy(new NextRequest("http://localhost:3000/")).headers.get(CSP)),
      ),
    );
    expect(nonces.size).toBe(20);
  });

  it("skips static files and prefetches, which carry no HTML", () => {
    const [matcher] = config.matcher;
    const pattern = new RegExp(`^${matcher.source}$`);
    expect(pattern.test("/login")).toBe(true);
    expect(pattern.test("/projects/p1")).toBe(true);
    expect(pattern.test("/_next/static/chunks/app.js")).toBe(false);
    expect(pattern.test("/favicon.ico")).toBe(false);
    expect(matcher.missing.map((m) => m.key)).toEqual(["next-router-prefetch", "purpose"]);
  });
});
