"use client";

import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/Button";
import { FormError } from "@/components/ui/FormError";
import { TextAreaField } from "@/components/ui/TextAreaField";
import { TextField } from "@/components/ui/TextField";
import type { ApiError } from "@/lib/api/client";
import { projectErrorMessage, projectErrors, type ProjectErrors } from "@/lib/projects";

export type ProjectValues = { name: string; base_url: string; description: string };

/**
 * The name, URL and description of a project, for creating and for editing. Checks the values
 * before calling `onSubmit`; field errors from the API are shown on their fields.
 */
export function ProjectForm({
  initial,
  submitLabel,
  busyLabel,
  pending,
  error,
  onSubmit,
  urlHint,
  label,
}: {
  initial: ProjectValues;
  submitLabel: string;
  busyLabel: string;
  pending: boolean;
  error: ApiError | null;
  onSubmit: (values: ProjectValues) => void;
  urlHint?: (url: string) => string | undefined;
  label: string;
}) {
  const [values, setValues] = useState(initial);
  const [errors, setErrors] = useState<ProjectErrors>({});
  const server = error?.fieldErrors ?? {};

  function set(field: keyof ProjectValues, value: string) {
    setValues((v) => ({ ...v, [field]: value }));
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = projectErrors(values);
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    onSubmit({
      name: values.name.trim(),
      base_url: values.base_url.trim(),
      description: values.description.trim(),
    });
  }

  return (
    <form noValidate onSubmit={submit} aria-label={label} className="flex flex-col gap-4">
      <FormError message={error ? projectErrorMessage(error) : null} />
      <TextField
        label="Name"
        name="name"
        required
        value={values.name}
        onChange={(e) => set("name", e.target.value)}
        error={errors.name ?? server.name}
      />
      <TextField
        label="Site URL"
        name="base_url"
        type="url"
        inputMode="url"
        required
        placeholder="https://shop.example.com"
        value={values.base_url}
        onChange={(e) => set("base_url", e.target.value)}
        error={errors.base_url ?? server.base_url}
        hint={urlHint?.(values.base_url.trim()) ?? "The agent stays on this site (same scheme, host and port)."}
      />
      <TextAreaField
        label="Description (optional)"
        name="description"
        value={values.description}
        onChange={(e) => set("description", e.target.value)}
        error={errors.description ?? server.description}
      />
      <div>
        <Button type="submit" busy={pending}>
          {pending ? busyLabel : submitLabel}
        </Button>
      </div>
    </form>
  );
}
