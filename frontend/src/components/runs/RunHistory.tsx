"use client";

import Link from "next/link";
import { useState } from "react";

import { formatDateTime } from "@/components/projects/format";
import { Button } from "@/components/ui/Button";
import { ButtonLink } from "@/components/ui/ButtonLink";
import { FormError } from "@/components/ui/FormError";
import type { Project } from "@/lib/projects";
import { HISTORY_PAGE, runDuration, runErrorMessage, useRunHistory } from "@/lib/runs";

import { RunStatusBadge } from "./RunStatusBadge";

/** The project's runs, newest first, with state, duration and bug count (US-26). */
export function RunHistory({ project }: { project: Project }) {
  const [offset, setOffset] = useState(0);
  const history = useRunHistory(project.id, offset);
  const data = history.data;

  return (
    <section aria-labelledby="runs-heading" className="flex flex-col gap-3 rounded-lg border border-zinc-200 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="runs-heading" className="text-lg font-semibold">Runs</h2>
        <ButtonLink href={`/projects/${project.id}/runs/new`}>New run</ButtonLink>
      </div>

      {history.isPending && <p role="status" className="text-sm text-zinc-600">Loading runs…</p>}
      {history.isError && (
        <div className="flex flex-col items-start gap-2">
          <FormError message={runErrorMessage(history.error)} />
          <Button variant="secondary" onClick={() => history.refetch()}>Try again</Button>
        </div>
      )}
      {data && data.total === 0 && (
        <p className="text-sm text-zinc-700">
          No runs yet.{" "}
          {project.has_consent
            ? "Start one to let the agent explore the site."
            : "Confirm the testing permission below, then start one."}
        </p>
      )}
      {data && data.items.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Runs of {project.name}, newest first</caption>
            <thead className="border-b border-zinc-200 text-zinc-600">
              <tr>
                <th scope="col" className="py-2 pr-4 font-medium">Created</th>
                <th scope="col" className="py-2 pr-4 font-medium">State</th>
                <th scope="col" className="py-2 pr-4 font-medium">Duration</th>
                <th scope="col" className="py-2 pr-4 text-right font-medium">Steps</th>
                <th scope="col" className="py-2 text-right font-medium">Bugs</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((run) => (
                <tr key={run.id} className="border-b border-zinc-100">
                  <td className="py-2 pr-4">
                    <Link href={`/runs/${run.id}`} className="text-blue-700 underline">
                      {formatDateTime(run.created_at)}
                    </Link>
                  </td>
                  <td className="py-2 pr-4"><RunStatusBadge status={run.status} /></td>
                  <td className="py-2 pr-4">{runDuration(run) ?? "—"}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">{run.stats.steps}</td>
                  <td className="py-2 text-right tabular-nums">{run.stats.bugs}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && data.total > HISTORY_PAGE && (
        <nav aria-label="Run pages" className="flex items-center justify-between gap-3 text-sm">
          <span className="text-zinc-700">
            {data.offset + 1}–{data.offset + data.items.length} of {data.total}
          </span>
          <div className="flex gap-2">
            <Button variant="secondary" disabled={offset === 0} onClick={() => setOffset(offset - HISTORY_PAGE)}>
              Newer
            </Button>
            <Button
              variant="secondary"
              disabled={offset + HISTORY_PAGE >= data.total}
              onClick={() => setOffset(offset + HISTORY_PAGE)}
            >
              Older
            </Button>
          </div>
        </nav>
      )}
    </section>
  );
}
