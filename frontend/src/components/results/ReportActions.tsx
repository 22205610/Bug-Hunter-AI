"use client";

import { Icon } from "@/components/ui/Icon";
import { CardHeading } from "@/components/ui/PageHeader";
import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { resultErrorMessage, saveFile, useReport } from "@/lib/results";

/** US-27: the report as one HTML file (screenshots inside) or as a PDF. */
export function ReportActions({ runId, save = saveFile }: { runId: string; save?: typeof saveFile }) {
  const report = useReport(runId, save);
  const busy = report.isPending ? report.variables : null;
  return (
    <section aria-labelledby="report-heading" className="card flex flex-col gap-4">
      <CardHeading id="report-heading" icon="download" title="Report" />
      <p className="text-sm text-slate-700">
        The summary, every bug with its reproduction steps, and the screenshots, to share with your team.
      </p>
      <FormError message={report.error ? `The report could not be made. ${resultErrorMessage(report.error)}` : null} />
      <div className="flex flex-wrap gap-3">
        <Button variant="secondary" busy={busy === "html"} disabled={busy !== null} onClick={() => report.mutate("html")}>
          {busy !== "html" && <Icon name="download" />}
          {busy === "html" ? "Preparing HTML…" : "Download HTML"}
        </Button>
        <Button busy={busy === "pdf"} disabled={busy !== null} onClick={() => report.mutate("pdf")}>
          {busy !== "pdf" && <Icon name="download" />}
          {busy === "pdf" ? "Preparing PDF…" : "Download PDF"}
        </Button>
      </div>
      {report.isSuccess && (
        <p role="status" className="text-sm text-slate-700">
          The report was downloaded.
        </p>
      )}
    </section>
  );
}
