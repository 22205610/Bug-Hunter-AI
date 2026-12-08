"use client";

import Link from "next/link";
import { useState } from "react";

import { formatDateTime } from "@/components/projects/format";
import { Button } from "@/components/ui/Button";
import { ButtonLink } from "@/components/ui/ButtonLink";
import { FormError } from "@/components/ui/FormError";
import { Icon } from "@/components/ui/Icon";
import { CardHeading } from "@/components/ui/PageHeader";
import type { Project } from "@/lib/projects";
import { HISTORY_PAGE, runDuration, runErrorMessage, useRunHistory } from "@/lib/runs";

import { RunStatusBadge } from "./RunStatusBadge";

/** The project's runs, newest first, with state, duration and bug count (US-26). */
export function RunHistory({ project }: { project: Project }) {
  const [offset, setOffset] = useState(0);
  const history = useRunHistory(project.id, offset);
  const data = history.data;

  return (
    <section aria-labelledby="runs-heading" className="card flex flex-col gap-4">
      <CardHeading id="runs-heading" icon="play" title="Runs">
        <ButtonLink href={`/projects/${project.id}/runs/new`}>
          <Icon name="plus" />
          New run
        </ButtonLink>
      </CardHeading>

      {history.isPending && <p role="status" className="text-sm text-slate-600">Loading runs…</p>}
      {history.isError && (
        <div className="flex flex-col items-start gap-2">
          <FormError message={runErrorMessage(history.error)} />
          <Button variant="secondary" onClick={() => history.refetch()}>Try again</Button>
        </div>
      )}
      {data && data.total === 0 && (
        <p className="rounded-lg border border-dashed border-slate-300 bg-slate-50 px-4 py-8 text-center text-sm text-slate-600">
          No runs yet.{" "}
          {project.has_consent
            ? "Start one to let the agent explore the site."
            : "Confirm the testing permission below, then start one."}
        </p>
      )}
      {data && data.items.length > 0 && (
        <div className="-mx-6 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Runs of {project.name}, newest first</caption>
            <thead className="border-y border-slate-200 bg-slate-50 text-xs tracking-wide text-slate-500 uppercase">
              <tr>
                <th scope="col" className="py-2.5 pr-4 pl-6 font-semibold">Created</th>
                <th scope="col" className="py-2.5 pr-4 font-semibold">State</th>
                <th scope="col" className="py-2.5 pr-4 font-semibold">Duration</th>
                <th scope="col" className="py-2.5 pr-4 text-right font-semibold">Steps</th>
                <th scope="col" className="py-2.5 pr-6 text-right font-semibold">Bugs</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((run) => (
                <tr key={run.id} className="border-b border-slate-100 transition-colors last:border-0 hover:bg-slate-50">
                  <td className="py-3 pr-4 pl-6">
                    <Link href={`/runs/${run.id}`} className="link">
                      {formatDateTime(run.created_at)}
                    </Link>
                  </td>
                  <td className="py-3 pr-4"><RunStatusBadge status={run.status} /></td>
                  <td className="py-3 pr-4 text-slate-700">{runDuration(run) ?? "—"}</td>
                  <td className="py-3 pr-4 text-right text-slate-700 tabular-nums">{run.stats.steps}</td>
                  <td className="py-3 pr-6 text-right font-semibold tabular-nums">{run.stats.bugs}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && data.total > HISTORY_PAGE && (
        <nav aria-label="Run pages" className="flex items-center justify-between gap-3 text-sm">
          <span className="text-slate-700">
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
