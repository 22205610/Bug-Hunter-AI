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
    <div role="status" aria-live="polite" className="rounded-lg border border-zinc-200 p-4 text-sm">
      {state.kind === "loading" && <span className="text-zinc-600">Checking backend…</span>}
      {state.kind === "ok" && (
        <span className="text-green-700">
          Backend online · v{state.health.version} ({state.health.environment})
        </span>
      )}
      {state.kind === "error" && (
        <span className="text-red-700">Backend unreachable: {state.message}</span>
      )}
    </div>
  );
}
