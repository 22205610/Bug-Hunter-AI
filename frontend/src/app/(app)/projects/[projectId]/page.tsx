import type { Metadata } from "next";

import { ProjectDetail } from "@/components/projects/ProjectDetail";

export const metadata: Metadata = { title: "Project · Bug Hunter" };

export default function ProjectPage() {
  return <ProjectDetail />;
}
