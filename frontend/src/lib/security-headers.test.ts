import { describe, expect, it } from "vitest";

import { apiOrigins, contentSecurityPolicy, makeNonce, securityHeaders } from "./security-headers";

const parse = (policy: string) =>
  Object.fromEntries(
    policy.split("; ").map((d) => {
      const [name, ...values] = d.split(" ");
      return [name, values];
    }),
  );

describe("contentSecurityPolicy", () => {
  const prod = parse(contentSecurityPolicy({ apiUrl: "http://localhost:8000/", dev: false }, "N0nce"));

  it("runs scripts only from this origin or with the nonce, and never eval or inline code", () => {
    expect(prod["script-src"]).toEqual(["'self'", "'nonce-N0nce'", "'strict-dynamic'"]);
    expect(prod["style-src"]).toEqual(["'self'", "'nonce-N0nce'"]);
    const all = Object.values(prod).flat();
    expect(all).not.toContain("'unsafe-inline'");
    expect(all).not.toContain("'unsafe-eval'");
  });

  it("talks only to itself and the API, over HTTP and WebSocket", () => {
    expect(prod["connect-src"]).toEqual(["'self'", "http://localhost:8000", "ws://localhost:8000"]);
    expect(prod["img-src"]).toEqual(["'self'", "data:", "blob:", "http://localhost:8000"]);
    expect(prod["default-src"]).toEqual(["'self'"]);
  });

  it("cannot be framed, load plugins, change the base URL or post forms elsewhere", () => {
    expect(prod["frame-ancestors"]).toEqual(["'none'"]);
    expect(prod["object-src"]).toEqual(["'none'"]);
    expect(prod["base-uri"]).toEqual(["'self'"]);
    expect(prod["form-action"]).toEqual(["'self'"]);
  });

  it("upgrades insecure requests only when the API is on HTTPS", () => {
    expect(prod).not.toHaveProperty("upgrade-insecure-requests");
    const https = parse(contentSecurityPolicy({ apiUrl: "https://api.example.com", dev: false }, "n"));
    expect(https).toHaveProperty("upgrade-insecure-requests");
    expect(https["connect-src"]).toContain("wss://api.example.com");
  });

  it("allows eval and inline styles in development only, for Next's tooling", () => {
    const dev = parse(contentSecurityPolicy({ apiUrl: "http://localhost:8000", dev: true }, "n"));
    expect(dev["script-src"]).toContain("'unsafe-eval'");
    expect(dev["style-src"]).toEqual(["'self'", "'unsafe-inline'"]);
  });
});

describe("apiOrigins", () => {
  it("keeps the origin only and maps it to WebSocket", () => {
    expect(apiOrigins("https://api.example.com:8443/base/")).toEqual({
      http: "https://api.example.com:8443",
      ws: "wss://api.example.com:8443",
    });
  });
});

describe("makeNonce", () => {
  it("is 128 random bits, new every time", () => {
    const nonces = new Set(Array.from({ length: 100 }, makeNonce));
    expect(nonces.size).toBe(100);
    for (const nonce of nonces) expect(atob(nonce)).toHaveLength(16);
  });
});

describe("securityHeaders", () => {
  it("forbid framing and sniffing, send no referrer, and turn off device APIs", () => {
    const headers = Object.fromEntries(securityHeaders().map((h) => [h.key, h.value]));
    expect(headers).toEqual({
      "X-Frame-Options": "DENY",
      "X-Content-Type-Options": "nosniff",
      "Referrer-Policy": "no-referrer",
      "Cross-Origin-Opener-Policy": "same-origin",
      "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    });
  });
});
