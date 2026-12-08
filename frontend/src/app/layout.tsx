import type { Metadata } from "next";
import { connection } from "next/server";
import "./globals.css";

import { Providers } from "./providers";

export const metadata: Metadata = {
  title: "Bug Hunter",
  description: "AI exploratory testing agent for web applications",
};

/** Rendered per request: each page's scripts need that response's CSP nonce (src/proxy.ts). */
export const instant = false;

export default async function RootLayout({ children }: LayoutProps<"/">) {
  await connection();
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col bg-slate-50 font-sans text-slate-900">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
