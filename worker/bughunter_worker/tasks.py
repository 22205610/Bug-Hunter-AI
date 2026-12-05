"""Job functions executed by the worker. Test-run jobs are added in Phase 5."""

from typing import Any


async def ping(ctx: dict[str, Any]) -> str:
    """Trivial job used to verify the backend -> Redis -> worker pipeline."""
    return "pong"
