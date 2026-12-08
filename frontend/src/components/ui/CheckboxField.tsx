import type { InputHTMLAttributes } from "react";

import { FieldText } from "./FieldText";
import { useFieldIds } from "./field";

type Props = Omit<InputHTMLAttributes<HTMLInputElement>, "id" | "type"> & {
  label: string;
  error?: string;
  hint?: string;
};

export function CheckboxField({ label, error, hint, ...input }: Props) {
  const ids = useFieldIds(hint, error);
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-start gap-2">
        <input
          id={ids.id}
          type="checkbox"
          aria-invalid={ids.invalid}
          aria-describedby={ids.describedBy}
          className="mt-0.5 size-4 accent-brand-600 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600"
          {...input}
        />
        <label htmlFor={ids.id} className="text-sm font-medium text-slate-800">
          {label}
        </label>
      </div>
      <div className="pl-6">
        <FieldText hint={hint} hintId={ids.hintId} error={error} errorId={ids.errorId} />
      </div>
    </div>
  );
}
