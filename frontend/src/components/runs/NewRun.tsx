"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ConsentSection } from "@/components/projects/ConsentSection";
import { Button } from "@/components/ui/Button";
import { CheckboxField } from "@/components/ui/CheckboxField";
import { FormError } from "@/components/ui/FormError";
import { Icon } from "@/components/ui/Icon";
import { useToast } from "@/components/ui/Toast";
import { CardHeading, PageHeader } from "@/components/ui/PageHeader";
import { TextAreaField } from "@/components/ui/TextAreaField";
import { TextField } from "@/components/ui/TextField";
import { projectErrorMessage, useProject } from "@/lib/projects";
import {
  DEFAULT_FORM,
  DETECTORS,
  FOCUS_MAX,
  MINUTES,
  STEPS,
  formFieldErrors,
  runErrorMessage,
  runFormErrors,
  toRunConfig,
  useStartRun,
  type Provider,
  type RunForm,
  type RunFormErrors,
} from "@/lib/runs";

const PROVIDERS: { id: Provider; label: string; hint: string }[] = [
  {
    id: "gemini",
    label: "Gemini (Google, online)",
    hint: "Runs on Google's computers over the internet. Fast: a run takes a few minutes. What the agent sees of the site is sent to Google.",
  },
  {
    id: "ollama",
    label: "Ollama (on this computer)",
    hint: "Runs on your own computer. Private: nothing leaves it. Much slower, and Ollama must be installed first.",
  },
];

/** US-7: what a free-tier hosted model may do with the data, and the local alternative. */
export function GeminiNotice() {
  return (
    <div role="note" className="flex gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
      <Icon name="info" className="mt-0.5 size-5 text-amber-600" />
      <div className="flex flex-col gap-1">
      <p className="font-semibold">Privacy: Gemini runs on Google&apos;s computers, not on yours.</p>
      <p>
        On the free tier, Google may use the data it receives to improve its products: the
        page text, form labels and URLs the agent sees, and its reasoning. Use it only for sites
        without personal or confidential data, such as the demo shop. Ollama runs the model on
        your own computer and keeps the data there. Your saved site password is never sent to any
        model.
      </p>
      </div>
    </div>
  );
}

export function NewRun() {
  const { projectId } = useParams<{ projectId: string }>();
  const router = useRouter();
  const project = useProject(projectId);
  const start = useStartRun(projectId);
  const toast = useToast();
  const [form, setForm] = useState<RunForm>(DEFAULT_FORM);
  const [errors, setErrors] = useState<RunFormErrors>({});
  const [needsConsent, setNeedsConsent] = useState(false);
  const server = formFieldErrors(start.error);

  if (project.isPending) return <p role="status" className="text-slate-600">Loading project…</p>;
  if (project.isError) {
    return (
      <div className="flex flex-col items-start gap-4">
        <Link href="/projects" className="back-link">← All projects</Link>
        <FormError message={projectErrorMessage(project.error)} />
      </div>
    );
  }
  const p = project.data;

  function set<K extends keyof RunForm>(key: K, value: RunForm[K]) {
    setForm((f) => ({ ...f, [key]: value }));
  }

  function toggle(id: RunForm["detectors"][number], on: boolean) {
    set("detectors", on ? [...form.detectors, id] : form.detectors.filter((d) => d !== id));
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = runFormErrors(form);
    setErrors(found);
    if (!p.has_consent) {
      setNeedsConsent(true); // US-6: refused, and the user is asked to confirm
      return;
    }
    setNeedsConsent(false);
    if (Object.keys(found).length > 0) return;
    start.mutate(toRunConfig(form), {
      onSuccess: (run) => {
        toast("Run started");
        router.push(`/runs/${run.id}`);
      },
    });
  }

  const consentMissing = needsConsent && !p.has_consent;
  const alert = consentMissing
    ? "Confirm that you may test this site first (Testing permission, above)."
    : start.error
      ? runErrorMessage(start.error)
      : null;

  // Floated, so the legend sits inside the card instead of on its border.
  const LEGEND = "float-left mb-4 flex w-full items-center gap-3 text-lg font-semibold text-slate-900";
  return (
    <div className="flex max-w-4xl flex-col gap-8">
      <PageHeader back={{ href: `/projects/${p.id}`, label: p.name }} icon="play" eyebrow={p.name} title="New run">
        <p className="flex items-center gap-1.5 break-all text-slate-600">
          <Icon name="link" className="size-4 text-slate-400" />
          {p.base_url}
        </p>
      </PageHeader>

      {!p.has_consent && <ConsentSection project={p} />}

      <form noValidate onSubmit={submit} aria-label="Run settings" className="flex flex-col gap-6">
        <FormError message={alert} />
        <div className="card flex flex-col gap-4">
          <CardHeading id="limits-heading" icon="clock" title="Limits" />
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField
              label="Max steps"
              name="max_steps"
              type="number"
              inputMode="numeric"
              min={STEPS.min}
              max={STEPS.max}
              value={form.maxSteps}
              onChange={(e) => set("maxSteps", e.target.value)}
              error={errors.maxSteps ?? server.maxSteps}
              hint={`${STEPS.min}–${STEPS.max}. Each step is one action, such as a click.`}
            />
            <TextField
              label="Time limit (minutes)"
              name="minutes"
              type="number"
              inputMode="numeric"
              min={MINUTES.min}
              max={MINUTES.max}
              value={form.minutes}
              onChange={(e) => set("minutes", e.target.value)}
              error={errors.minutes ?? server.minutes}
              hint={`${MINUTES.min}–${MINUTES.max}. The run stops when either limit is reached.`}
            />
          </div>
        </div>

        <fieldset className="card flex flex-col gap-3">
          <legend className={LEGEND}>
            <span aria-hidden="true" className="grid size-8 place-items-center rounded-lg bg-brand-50 text-brand-600">
              <Icon name="sparkles" className="size-[18px]" />
            </span>
            AI model
          </legend>
          <div className="clear-both grid gap-3 md:grid-cols-2">
            {PROVIDERS.map((provider) => (
              <label
                key={provider.id}
                className="flex cursor-pointer items-start gap-3 rounded-xl border-2 border-slate-200 p-4 text-sm transition-all hover:border-brand-300 has-checked:border-brand-600 has-checked:bg-brand-50/50 has-checked:shadow-card has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-brand-600"
              >
                <input
                  type="radio"
                  name="llm_provider"
                  value={provider.id}
                  checked={form.provider === provider.id}
                  onChange={() => set("provider", provider.id)}
                  className="mt-0.5 size-4 accent-brand-600 focus-visible:outline-none"
                />
                <span className="flex flex-col gap-1">
                  <span className="font-semibold text-slate-900">{provider.label}</span>
                  <span className="text-slate-600">{provider.hint}</span>
                </span>
              </label>
            ))}
          </div>
          {form.provider === "gemini" && <GeminiNotice />}
        </fieldset>

        <fieldset
          className="card flex flex-col gap-3"
          aria-describedby={errors.detectors ?? server.detectors ? "detectors-error" : undefined}
        >
          <legend className={LEGEND}>
            <span aria-hidden="true" className="grid size-8 place-items-center rounded-lg bg-brand-50 text-brand-600">
              <Icon name="bug" className="size-[18px]" />
            </span>
            Look for
          </legend>
          <div className="clear-both grid gap-3 sm:grid-cols-2">
            {DETECTORS.map((d) => (
              <div
                key={d.id}
                className="rounded-xl border border-slate-200 p-3.5 transition-colors hover:border-brand-300 has-checked:border-brand-300 has-checked:bg-brand-50/40"
              >
                <CheckboxField
                  label={d.label}
                  hint={d.hint}
                  checked={form.detectors.includes(d.id)}
                  onChange={(e) => toggle(d.id, e.target.checked)}
                />
              </div>
            ))}
          </div>
          {(errors.detectors ?? server.detectors) && (
            <p id="detectors-error" className="text-sm text-red-700">
              {errors.detectors ?? server.detectors}
            </p>
          )}
        </fieldset>

        <div className="card">
          <TextAreaField
            label="Focus (optional)"
            name="focus"
            value={form.focus}
            onChange={(e) => set("focus", e.target.value)}
            error={errors.focus ?? server.focus}
            hint={`What to concentrate on, e.g. "test the checkout form". At most ${FOCUS_MAX} characters.`}
          />
        </div>

        <div className="sticky bottom-4 z-10 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white/90 p-4 shadow-lifted backdrop-blur">
          <p className="text-sm text-slate-600">
            The agent stays on {p.base_url} and stops at the first limit.
          </p>
          <Button type="submit" busy={start.isPending} className="px-6">
            {!start.isPending && <Icon name="play" />}
            {start.isPending ? "Starting…" : "Start run"}
          </Button>
        </div>
      </form>
    </div>
  );
}
