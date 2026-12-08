"use client";

import { useEffect, useState } from "react";

import { fetchHealth, type HealthResponse } from "@/lib/api/health";

type State =
  | { kind: "loading" }
  | { kind: "ok"; health: HealthResponse }
  | { kind: "error"; message: string };

export function BackendStatus({ check = fetchHealth }: { check?: () => Promise<HealthResponse> }) {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    let cancelled = false;
    check()
      .then((health) => !cancelled && setState({ kind: "ok", health }))
      .catch((err: unknown) => {
        if (!cancelled) {
          setState({ kind: "error", message: err instanceof Error ? err.message : String(err) });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [check]);

  return (
    <div role="status" aria-live="polite" className="inline-flex items-center gap-2 rounded-full bg-white px-4 py-1.5 text-sm shadow-card ring-1 ring-slate-200">
      <span
        aria-hidden="true"
        className={`size-2 rounded-full ${state.kind === "ok" ? "bg-emerald-500" : state.kind === "error" ? "bg-red-500" : "animate-pulse bg-slate-400"}`}
      />
      {state.kind === "loading" && <span className="text-slate-600">Checking backend…</span>}
      {state.kind === "ok" && (
        <span className="text-emerald-800">
          Backend online · v{state.health.version} ({state.health.environment})
        </span>
      )}
      {state.kind === "error" && (
        <span className="text-red-700">Backend unreachable: {state.message}</span>
      )}
    </div>
  );
}
