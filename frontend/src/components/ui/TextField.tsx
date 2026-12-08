import type { InputHTMLAttributes } from "react";

import { FieldText } from "./FieldText";
import { INPUT, useFieldIds } from "./field";

type Props = Omit<InputHTMLAttributes<HTMLInputElement>, "id"> & {
  label: string;
  /** Shown under the field and announced with it (aria-describedby). */
  error?: string;
  hint?: string;
};

/** A labelled input whose hint and error are tied to it for screen readers. */
export function TextField({ label, error, hint, className, ...input }: Props) {
  const ids = useFieldIds(hint, error);
  return (
    <div className={`flex flex-col gap-1.5 ${className ?? ""}`}>
      <label htmlFor={ids.id} className="text-sm font-medium text-slate-800">
        {label}
      </label>
      <input
        id={ids.id}
        aria-invalid={ids.invalid}
        aria-describedby={ids.describedBy}
        className={INPUT}
        {...input}
      />
      <FieldText hint={hint} hintId={ids.hintId} error={error} errorId={ids.errorId} />
    </div>
  );
}
