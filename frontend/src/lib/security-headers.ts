/**
 * Security headers for every dashboard response (applied in next.config.ts). See
 * docs/security/review.md. Pure functions, so the policy is tested without a server.
 */

export type HeaderOptions = {
  /** The API origin the browser talks to (NEXT_PUBLIC_API_URL). */
  apiUrl: string;
  /** `next dev` needs eval for React's debugging aids; production never gets it. */
  dev: boolean;
};

/** A fresh, unguessable value for one response's CSP (128 random bits, base64). */
export function makeNonce(): string {
  return btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(16))));
}

/** The API's origin, and the WebSocket origin of the same host (live run events). */
export function apiOrigins(apiUrl: string): { http: string; ws: string } {
  const url = new URL(apiUrl);
  const ws = new URL(url.origin);
  ws.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return { http: url.origin, ws: ws.origin };
}

/**
 * The CSP of one page. Scripts and styles run only from this origin or with this response's
 * nonce, which Next.js puts on its own inline scripts; 'strict-dynamic' lets those load the
 * app's chunks. An injected script has no nonce and does not run.
 */
export function contentSecurityPolicy({ apiUrl, dev }: HeaderOptions, nonce: string): string {
  const api = apiOrigins(apiUrl);
  const directives: Record<string, string[]> = {
    "default-src": ["'self'"],
    "script-src": ["'self'", `'nonce-${nonce}'`, "'strict-dynamic'", ...(dev ? ["'unsafe-eval'"] : [])],
    // The dev overlay injects styles without a nonce.
    "style-src": ["'self'", dev ? "'unsafe-inline'" : `'nonce-${nonce}'`],
    "img-src": ["'self'", "data:", "blob:", api.http], // run screenshots come from the API
    "font-src": ["'self'"],
    "connect-src": ["'self'", api.http, api.ws],
    "object-src": ["'none'"],
    "base-uri": ["'self'"],
    "form-action": ["'self'"],
    "frame-ancestors": ["'none'"],
  };
  // Only when the API is on HTTPS: on plain-HTTP development it would rewrite the API calls.
  const upgrade = apiUrl.startsWith("https:") ? ["upgrade-insecure-requests"] : [];
  return [
    ...Object.entries(directives).map(([name, values]) => `${name} ${values.join(" ")}`),
    ...upgrade,
  ].join("; ");
}

/** The headers that are the same on every response (the CSP is per response: src/proxy.ts). */
export function securityHeaders(): { key: string; value: string }[] {
  return [
    { key: "X-Frame-Options", value: "DENY" },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "no-referrer" },
    { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
    {
      key: "Permissions-Policy",
      value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    },
  ];
}
