import type { ButtonHTMLAttributes } from "react";

const BASE =
  "inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold transition-all duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600 active:scale-[0.98] disabled:cursor-not-allowed disabled:active:scale-100";

export const STYLES = {
  primary: `${BASE} bg-brand-600 text-white shadow-sm shadow-brand-600/30 hover:bg-brand-700 hover:shadow-md hover:shadow-brand-600/30 disabled:bg-brand-200 disabled:text-brand-800 disabled:shadow-none`,
  secondary: `${BASE} border border-slate-300 bg-white text-slate-800 shadow-sm hover:border-slate-400 hover:bg-slate-50 disabled:text-slate-500`,
  /** On the dark sidebar. */
  sidebar: `${BASE} border border-white/15 bg-white/5 text-slate-200 hover:bg-white/10 hover:text-white`,
  danger: `${BASE} bg-red-600 text-white shadow-sm shadow-red-600/30 hover:bg-red-700 disabled:bg-red-200 disabled:text-red-900`,
};

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: keyof typeof STYLES;
  /** Disables the button and says why (aria-busy) while a request is running. */
  busy?: boolean;
};

function Spinner() {
  return (
    <span
      aria-hidden="true"
      className="size-3.5 animate-spin rounded-full border-2 border-current border-r-transparent"
    />
  );
}

export function Button({ variant = "primary", busy = false, className, disabled, children, ...rest }: Props) {
  return (
    <button
      type="button"
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={`${STYLES[variant]} ${className ?? ""}`}
      {...rest}
    >
      {busy && <Spinner />}
      {children}
    </button>
  );
}
