"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import { ScreenshotImage } from "@/components/runs/ScreenshotImage";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { useApi } from "@/lib/api/provider";
import {
  CATEGORY_TEXT,
  SEVERITY_TEXT,
  SEVERITY_TONE,
  TRIAGE_TEXT,
  TRIAGE_TONE,
  evidenceRows,
  resultErrorMessage,
  useBug,
  type Bug,
} from "@/lib/results";

import { TriageSelect } from "./TriageSelect";

function Facts({ bug }: { bug: Bug }) {
  const rows: [string, string][] = [
    ["Type", CATEGORY_TEXT[bug.category]],
    ["Severity", SEVERITY_TEXT[bug.severity]],
    ["Page", bug.url],
    ["Seen", bug.occurrences === 1 ? "Once" : `${bug.occurrences} times`],
    ["Found by", bug.detector],
    ["Confidence", `${Math.round(bug.confidence * 100)}%`],
  ];
  return <Rows rows={rows} />;
}

function Rows({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
      {rows.map(([term, value], i) => (
        <div key={`${term}-${i}`} className="contents">
          <dt className="text-zinc-600">{term}</dt>
          <dd className="break-all">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3 rounded-lg border border-zinc-200 p-5">
      <h2 id={id} className="text-lg font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

/** FR-24, FR-28, FR-29: one bug with its evidence, how to reproduce it, and its review. */
export function BugDetail() {
  const { bugId } = useParams<{ bugId: string }>();
  const bug = useBug(bugId);
  const { baseUrl } = useApi();

  if (bug.isPending) return <p role="status" className="text-zinc-600">Loading bug…</p>;
  if (bug.isError) {
    const missing = bug.error.status === 404 || bug.error.status === 422;
    return (
      <div className="flex flex-col items-start gap-4">
        <Link href="/projects" className="text-sm text-blue-700 underline">← All projects</Link>
        <h1 className="text-2xl font-semibold tracking-tight">{missing ? "Bug not found" : "Bug unavailable"}</h1>
        {missing ? (
          <p className="text-zinc-700">It may have been deleted with its project, or the link is wrong.</p>
        ) : (
          <>
            <FormError message={resultErrorMessage(bug.error)} />
            <Button variant="secondary" onClick={() => bug.refetch()}>Try again</Button>
          </>
        )}
      </div>
    );
  }

  const b = bug.data;
  const evidence = evidenceRows(b.evidence as Record<string, unknown>);
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <Link href={`/runs/${b.run_id}`} className="text-sm text-blue-700 underline">
        ← Run
      </Link>
      <header className="flex flex-col gap-2">
        <h1 className="break-words text-2xl font-semibold tracking-tight">{b.title}</h1>
        <p className="flex flex-wrap items-center gap-2">
          <Badge tone={SEVERITY_TONE[b.severity]}>{SEVERITY_TEXT[b.severity]}</Badge>
          <Badge tone={TRIAGE_TONE[b.triage]}>{TRIAGE_TEXT[b.triage]}</Badge>
        </p>
        {b.description && <p className="break-words text-zinc-700">{b.description}</p>}
      </header>
      <Section id="review-heading" title="Review">
        <p className="text-sm text-zinc-700">Is this a real bug? Your answer counts in the run’s precision.</p>
        <TriageSelect bug={b} label="Review of this bug" />
      </Section>
      <Section id="details-heading" title="Details">
        <Facts bug={b} />
      </Section>
      <Section id="repro-heading" title="Steps to reproduce">
        {b.repro_steps.length === 0 ? (
          <p className="text-sm text-zinc-700">No steps were recorded.</p>
        ) : (
          <ol className="list-decimal space-y-1 pl-6 text-sm">
            {b.repro_steps.map((step, i) => (
              <li key={i} className="break-words">{step.replace(/^\d+\.\s*/, "")}</li>
            ))}
          </ol>
        )}
      </Section>
      <Section id="evidence-heading" title="Evidence">
        {evidence.length === 0 ? <p className="text-sm text-zinc-700">None recorded.</p> : <Rows rows={evidence} />}
      </Section>
      <Section id="screenshot-heading" title="Screenshot">
        {b.screenshot_id ? (
          <ScreenshotImage id={b.screenshot_id} alt={`The page ${b.url} when the bug was found`} baseUrl={baseUrl} />
        ) : (
          <p className="text-sm text-zinc-700">No screenshot (none was taken, or they were deleted).</p>
        )}
      </Section>
    </div>
  );
}
