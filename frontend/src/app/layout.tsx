import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Bug Hunter",
  description: "AI exploratory testing agent for web applications",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col bg-white font-sans text-zinc-900">{children}</body>
    </html>
  );
}
