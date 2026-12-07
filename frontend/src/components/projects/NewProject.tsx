"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { useCreateProject } from "@/lib/projects";

import { ProjectForm } from "./ProjectForm";

export function NewProject() {
  const router = useRouter();
  const create = useCreateProject();
  return (
    <section aria-labelledby="new-project-heading" className="flex max-w-xl flex-col gap-6">
      <Link href="/projects" className="text-sm text-blue-700 underline">
        ← All projects
      </Link>
      <h1 id="new-project-heading" className="text-2xl font-semibold tracking-tight">
        New project
      </h1>
      <ProjectForm
        label="New project"
        initial={{ name: "", base_url: "", description: "" }}
        submitLabel="Create project"
        busyLabel="Creating…"
        pending={create.isPending}
        error={create.error}
        onSubmit={(values) =>
          create.mutate(
            { ...values, description: values.description || undefined },
            { onSuccess: (project) => router.push(`/projects/${project.id}`) },
          )
        }
      />
    </section>
  );
}
