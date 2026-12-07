const TONES = {
  good: { box: "border-green-300 bg-green-50 text-green-800", mark: "✓" },
  warning: { box: "border-amber-300 bg-amber-50 text-amber-900", mark: "!" },
  neutral: { box: "border-zinc-300 bg-zinc-50 text-zinc-700", mark: "–" },
  info: { box: "border-blue-300 bg-blue-50 text-blue-800", mark: "●" },
  bad: { box: "border-red-300 bg-red-50 text-red-800", mark: "✕" },
};

/** A short status. The symbol and the words carry the meaning, never the colour alone. */
export function Badge({ tone, children }: { tone: keyof typeof TONES; children: string }) {
  const { box, mark } = TONES[tone];
  return (
    <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium ${box}`}>
      <span aria-hidden="true">{mark}</span>
      {children}
    </span>
  );
}
