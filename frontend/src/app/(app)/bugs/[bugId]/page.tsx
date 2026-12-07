import type { Metadata } from "next";

import { BugDetail } from "@/components/results/BugDetail";

export const metadata: Metadata = { title: "Bug · Bug Hunter" };

export default function BugPage() {
  return <BugDetail />;
}
