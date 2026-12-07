import type { InputHTMLAttributes } from "react";

import { FieldText } from "./FieldText";
import { useFieldIds } from "./field";

type Props = Omit<InputHTMLAttributes<HTMLInputElement>, "id" | "type"> & {
  label: string;
  error?: string;
};

export function CheckboxField({ label, error, ...input }: Props) {
  const ids = useFieldIds(undefined, error);
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-start gap-2">
        <input
          id={ids.id}
          type="checkbox"
          aria-invalid={ids.invalid}
          aria-describedby={ids.describedBy}
          className="mt-1 size-4 accent-blue-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-700"
          {...input}
        />
        <label htmlFor={ids.id} className="text-sm text-zinc-800">
          {label}
        </label>
      </div>
      <FieldText hintId={ids.hintId} error={error} errorId={ids.errorId} />
    </div>
  );
}
