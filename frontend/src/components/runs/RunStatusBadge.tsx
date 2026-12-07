import { Badge } from "@/components/ui/Badge";
import { STATUS_TEXT, type RunStatus } from "@/lib/runs";

const TONE = {
  queued: "neutral",
  running: "info",
  completed: "good",
  failed: "bad",
  cancelled: "neutral",
  timed_out: "warning",
} as const;

export function RunStatusBadge({ status }: { status: RunStatus }) {
  return <Badge tone={TONE[status]}>{STATUS_TEXT[status]}</Badge>;
}
