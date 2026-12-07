import type { ButtonHTMLAttributes } from "react";

export const STYLES = {
  primary: "bg-blue-700 text-white hover:bg-blue-800 disabled:bg-blue-400",
  secondary: "border border-zinc-400 bg-white text-zinc-900 hover:bg-zinc-100 disabled:text-zinc-500",
  danger: "bg-red-700 text-white hover:bg-red-800 disabled:bg-red-400",
};

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: keyof typeof STYLES;
  /** Disables the button and says why (aria-busy) while a request is running. */
  busy?: boolean;
};

export function Button({ variant = "primary", busy = false, className, disabled, ...rest }: Props) {
  return (
    <button
      type="button"
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={`rounded-md px-4 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-700 disabled:cursor-not-allowed ${STYLES[variant]} ${className ?? ""}`}
      {...rest}
    />
  );
}
