import type { TextareaHTMLAttributes } from "react";

import { FieldText } from "./FieldText";
import { INPUT, useFieldIds } from "./field";

type Props = Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, "id"> & {
  label: string;
  error?: string;
  hint?: string;
};

export function TextAreaField({ label, error, hint, className, ...textarea }: Props) {
  const ids = useFieldIds(hint, error);
  return (
    <div className={`flex flex-col gap-1.5 ${className ?? ""}`}>
      <label htmlFor={ids.id} className="text-sm font-medium text-slate-800">
        {label}
      </label>
      <textarea
        id={ids.id}
        rows={3}
        aria-invalid={ids.invalid}
        aria-describedby={ids.describedBy}
        className={INPUT}
        {...textarea}
      />
      <FieldText hint={hint} hintId={ids.hintId} error={error} errorId={ids.errorId} />
    </div>
  );
}
