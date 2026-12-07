import type { Metadata } from "next";

import { RunDetail } from "@/components/runs/RunDetail";

export const metadata: Metadata = { title: "Run · Bug Hunter" };

export default function RunPage() {
  return <RunDetail />;
}
