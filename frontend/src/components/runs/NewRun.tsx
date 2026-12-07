"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ConsentSection } from "@/components/projects/ConsentSection";
import { Button } from "@/components/ui/Button";
import { CheckboxField } from "@/components/ui/CheckboxField";
import { FormError } from "@/components/ui/FormError";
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
    <div role="note" className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
      <p className="font-medium">Privacy: Gemini runs on Google&apos;s computers, not on yours.</p>
      <p>
        On the free tier, Google may use the data it receives to improve its products: the
        page text, form labels and URLs the agent sees, and its reasoning. Use it only for sites
        without personal or confidential data, such as the demo shop. Ollama runs the model on
        your own computer and keeps the data there. Your saved site password is never sent to any
        model.
      </p>
    </div>
  );
}

export function NewRun() {
  const { projectId } = useParams<{ projectId: string }>();
  const router = useRouter();
  const project = useProject(projectId);
  const start = useStartRun(projectId);
  const [form, setForm] = useState<RunForm>(DEFAULT_FORM);
  const [errors, setErrors] = useState<RunFormErrors>({});
  const [needsConsent, setNeedsConsent] = useState(false);
  const server = formFieldErrors(start.error);

  if (project.isPending) return <p role="status" className="text-zinc-600">Loading project…</p>;
  if (project.isError) {
    return (
      <div className="flex flex-col items-start gap-4">
        <Link href="/projects" className="text-sm text-blue-700 underline">← All projects</Link>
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
    start.mutate(toRunConfig(form), { onSuccess: (run) => router.push(`/runs/${run.id}`) });
  }

  const consentMissing = needsConsent && !p.has_consent;
  const alert = consentMissing
    ? "Confirm that you may test this site first (Testing permission, above)."
    : start.error
      ? runErrorMessage(start.error)
      : null;

  return (
    <div className="flex max-w-2xl flex-col gap-6">
      <Link href={`/projects/${p.id}`} className="text-sm text-blue-700 underline">
        ← {p.name}
      </Link>
      <header className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold tracking-tight">New run</h1>
        <p className="break-all text-zinc-700">{p.base_url}</p>
      </header>

      {!p.has_consent && <ConsentSection project={p} />}

      <form noValidate onSubmit={submit} aria-label="Run settings" className="flex flex-col gap-5">
        <FormError message={alert} />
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

        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-sm font-medium text-zinc-800">AI model</legend>
          {PROVIDERS.map((provider) => (
            <label key={provider.id} className="flex items-start gap-2 text-sm">
              <input
                type="radio"
                name="llm_provider"
                value={provider.id}
                checked={form.provider === provider.id}
                onChange={() => set("provider", provider.id)}
                className="mt-1 size-4 accent-blue-700"
              />
              <span>
                <span className="font-medium">{provider.label}</span>
                <span className="text-zinc-600"> — {provider.hint}</span>
              </span>
            </label>
          ))}
          {form.provider === "gemini" && <GeminiNotice />}
        </fieldset>

        <fieldset
          className="flex flex-col gap-3"
          aria-describedby={errors.detectors ?? server.detectors ? "detectors-error" : undefined}
        >
          <legend className="mb-1 text-sm font-medium text-zinc-800">Look for</legend>
          {DETECTORS.map((d) => (
            <CheckboxField
              key={d.id}
              label={d.label}
              hint={d.hint}
              checked={form.detectors.includes(d.id)}
              onChange={(e) => toggle(d.id, e.target.checked)}
            />
          ))}
          {(errors.detectors ?? server.detectors) && (
            <p id="detectors-error" className="text-sm text-red-700">
              {errors.detectors ?? server.detectors}
            </p>
          )}
        </fieldset>

        <TextAreaField
          label="Focus (optional)"
          name="focus"
          value={form.focus}
          onChange={(e) => set("focus", e.target.value)}
          error={errors.focus ?? server.focus}
          hint={`What to concentrate on, e.g. "test the checkout form". At most ${FOCUS_MAX} characters.`}
        />

        <div>
          <Button type="submit" busy={start.isPending}>
            {start.isPending ? "Starting…" : "Start run"}
          </Button>
        </div>
      </form>
    </div>
  );
}
