import type { Metadata } from "next";

import { NewProject } from "@/components/projects/NewProject";

export const metadata: Metadata = { title: "New project · Bug Hunter" };

export default function NewProjectPage() {
  return <NewProject />;
}
