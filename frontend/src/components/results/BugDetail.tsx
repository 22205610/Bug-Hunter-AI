"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import { BrowserFrame } from "@/components/runs/LiveRun";
import { ScreenshotImage } from "@/components/runs/ScreenshotImage";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { type IconName } from "@/components/ui/Icon";
import { CardHeading, PageHeader } from "@/components/ui/PageHeader";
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
    <dl className="flex flex-col divide-y divide-slate-100 text-sm">
      {rows.map(([term, value], i) => (
        <div key={`${term}-${i}`} className="flex flex-col gap-0.5 py-2.5 first:pt-0 last:pb-0">
          <dt className="text-xs font-medium tracking-wide text-slate-500 uppercase">{term}</dt>
          <dd className="font-medium break-all text-slate-800">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Section({ id, title, icon, children }: { id: string; title: string; icon: IconName; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="card flex flex-col gap-4">
      <CardHeading id={id} icon={icon} title={title} />
      {children}
    </section>
  );
}

/** FR-24, FR-28, FR-29: one bug with its evidence, how to reproduce it, and its review. */
export function BugDetail() {
  const { bugId } = useParams<{ bugId: string }>();
  const bug = useBug(bugId);
  const { baseUrl } = useApi();

  if (bug.isPending) return <p role="status" className="text-slate-600">Loading bug…</p>;
  if (bug.isError) {
    const missing = bug.error.status === 404 || bug.error.status === 422;
    return (
      <div className="flex flex-col items-start gap-4">
        <Link href="/projects" className="back-link">← All projects</Link>
        <h1 className="page-title">{missing ? "Bug not found" : "Bug unavailable"}</h1>
        {missing ? (
          <p className="text-slate-700">It may have been deleted with its project, or the link is wrong.</p>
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
    <div className="flex flex-col gap-8">
      <PageHeader back={{ href: `/runs/${b.run_id}`, label: "Run" }} icon="bug" eyebrow={`${CATEGORY_TEXT[b.category]} bug`} title={b.title}>
        <p className="flex flex-wrap items-center gap-2">
          <Badge tone={SEVERITY_TONE[b.severity]}>{SEVERITY_TEXT[b.severity]}</Badge>
          <Badge tone={TRIAGE_TONE[b.triage]}>{TRIAGE_TEXT[b.triage]}</Badge>
        </p>
        {b.description && <p className="max-w-3xl break-words text-slate-600">{b.description}</p>}
      </PageHeader>
      <div className="grid items-start gap-6 xl:grid-cols-3">
        <div className="flex min-w-0 flex-col gap-6 xl:col-span-2">
          <Section id="screenshot-heading" title="Screenshot" icon="camera">
            {b.screenshot_id ? (
              <BrowserFrame url={b.url}>
                <ScreenshotImage id={b.screenshot_id} alt={`The page ${b.url} when the bug was found`} baseUrl={baseUrl} />
              </BrowserFrame>
            ) : (
              <p className="text-sm text-slate-700">No screenshot (none was taken, or they were deleted).</p>
            )}
          </Section>
          <Section id="repro-heading" title="Steps to reproduce" icon="list">
            {b.repro_steps.length === 0 ? (
              <p className="text-sm text-slate-700">No steps were recorded.</p>
            ) : (
              <ol className="flex flex-col gap-3 text-sm [counter-reset:step]">
                {b.repro_steps.map((step, i) => (
                  <li
                    key={i}
                    className="flex items-start gap-3 leading-6 break-words text-slate-800 [counter-increment:step] before:grid before:size-6 before:shrink-0 before:place-items-center before:rounded-full before:bg-brand-50 before:text-xs before:font-semibold before:text-brand-700 before:content-[counter(step)]"
                  >
                    {step.replace(/^\d+\.\s*/, "")}
                  </li>
                ))}
              </ol>
            )}
          </Section>
          <Section id="evidence-heading" title="Evidence" icon="code">
            {evidence.length === 0 ? (
              <p className="text-sm text-slate-700">None recorded.</p>
            ) : (
              <div className="rounded-lg bg-slate-50 p-4 font-mono text-xs">
                <Rows rows={evidence} />
              </div>
            )}
          </Section>
        </div>
        <div className="flex min-w-0 flex-col gap-6">
          <Section id="review-heading" title="Review" icon="check">
            <p className="text-sm text-slate-600">Is this a real bug? Your answer counts in the run’s precision.</p>
            <TriageSelect bug={b} label="Review of this bug" />
          </Section>
          <Section id="details-heading" title="Details" icon="info">
            <Facts bug={b} />
          </Section>
        </div>
      </div>
    </div>
  );
}
