/** A date and time in the user's locale, e.g. "7 Dec 2026, 10:42". */
export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
