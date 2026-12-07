/**
 * Gives every page its own Content-Security-Policy with a fresh nonce. Next.js reads the nonce
 * from the request's CSP header and adds it to the scripts it renders, so pages are rendered per
 * request (src/app/layout.tsx). Static files and prefetches carry no HTML and are skipped.
 */
import { NextResponse, type NextRequest } from "next/server";

import { contentSecurityPolicy, makeNonce } from "@/lib/security-headers";

export const CSP = "Content-Security-Policy";

export function proxy(request: NextRequest): NextResponse {
  const policy = contentSecurityPolicy(
    {
      apiUrl: process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000",
      dev: process.env.NODE_ENV === "development",
    },
    makeNonce(),
  );
  const headers = new Headers(request.headers);
  headers.set(CSP, policy);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set(CSP, policy);
  return response;
}

export const config = {
  matcher: [
    {
      source: "/((?!_next/static|_next/image|favicon.ico).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
