"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { Icon, type IconName } from "@/components/ui/Icon";
import { useToast } from "@/components/ui/Toast";
import { useCreateProject } from "@/lib/projects";

import { ProjectForm } from "./ProjectForm";

export function NewProject() {
  const router = useRouter();
  const create = useCreateProject();
  const toast = useToast();
  return (
    <section aria-labelledby="new-project-heading" className="flex max-w-2xl flex-col gap-8">
      <Link href="/projects" className="back-link">
        ← All projects
      </Link>
      <div className="flex items-start gap-4">
        <span aria-hidden="true" className="grid size-12 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-brand-500 to-violet-600 text-white shadow-lg shadow-brand-600/30">
          <Icon name="plus" className="size-6" />
        </span>
        <div className="flex flex-col gap-1.5">
          <h1 id="new-project-heading" className="page-title">
            New project
          </h1>
          <p className="text-slate-600">Add the website you want the agent to explore. You can change it later.</p>
        </div>
      </div>
      <div className="card">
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
            {
              onSuccess: (project) => {
                toast("Project created");
                router.push(`/projects/${project.id}`);
              },
            },
          )
        }
      />
      </div>
      <ol className="grid gap-3 text-sm text-slate-600 sm:grid-cols-3">
        {[
          ["globe", "Add the site"],
          ["shield", "Confirm you may test it"],
          ["play", "Start a run"],
        ].map(([icon, text], i) => (
          <li key={text} className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2">
            <Icon name={icon as IconName} className="size-4 text-brand-600" />
            <span>
              <span className="sr-only">Step {i + 1}: </span>
              {text}
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}
