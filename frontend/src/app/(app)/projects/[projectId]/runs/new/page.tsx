import type { Metadata } from "next";

import { NewRun } from "@/components/runs/NewRun";

export const metadata: Metadata = { title: "New run · Bug Hunter" };

export default function NewRunPage() {
  return <NewRun />;
}
