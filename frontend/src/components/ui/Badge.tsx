const TONES = {
  good: { box: "bg-emerald-50 text-emerald-800 ring-emerald-600/20", mark: "✓" },
  warning: { box: "bg-amber-50 text-amber-900 ring-amber-600/25", mark: "!" },
  neutral: { box: "bg-slate-100 text-slate-700 ring-slate-500/20", mark: "–" },
  info: { box: "bg-brand-50 text-brand-800 ring-brand-600/20", mark: "●" },
  bad: { box: "bg-red-50 text-red-800 ring-red-600/20", mark: "✕" },
};

/** A short status. The symbol and the words carry the meaning, never the colour alone. */
export function Badge({ tone, children }: { tone: keyof typeof TONES; children: string }) {
  const { box, mark } = TONES[tone];
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap ring-1 ring-inset ${box}`}
    >
      <span aria-hidden="true" className={tone === "info" ? "animate-pulse" : undefined}>
        {mark}
      </span>
      {children}
    </span>
  );
}
