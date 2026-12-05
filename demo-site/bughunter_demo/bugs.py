"""Registry of planted bugs and the switch that turns them on or off.

The ground truth (category, steps, expected severity) lives in ``planted_bugs.json``; a test
checks that its IDs are exactly :data:`BUG_IDS`. In the code every planted behaviour is guarded
by ``bug("<ID>")``, so with ``DEMO_BUGS=none`` the site is fully correct, and the buggy and clean
sites differ only in the planted bugs.
"""

BUG_IDS: tuple[str, ...] = (
    "CON-1",
    "CON-2",
    "CON-3",
    "CON-4",
    "NET-1",
    "NET-2",
    "NET-3",
    "NET-4",
    "PERF-1",
    "PERF-2",
    "PERF-3",
    "VIS-1",
    "VIS-2",
    "VIS-3",
    "VIS-4",
    "VAL-1",
    "VAL-2",
    "VAL-3",
    "VAL-4",
    "VAL-5",
)

# Real-world delays in seconds (multiplied by DEMO_SLOW_SCALE; tests use a small scale).
# The agent's performance detector reports pages that take longer than 3 s to load.
PLANTED_DELAYS: dict[str, float] = {"PERF-1": 4.0, "PERF-2": 7.0, "PERF-3": 5.0}


def parse_bug_selection(value: str) -> frozenset[str]:
    """Parse ``DEMO_BUGS``: ``all``, ``none`` (or empty) or a comma-separated list of IDs."""
    text = value.strip()
    if text.lower() == "all":
        return frozenset(BUG_IDS)
    if text.lower() in {"", "none"}:
        return frozenset()
    chosen = {part.strip().upper() for part in text.split(",") if part.strip()}
    unknown = sorted(chosen - set(BUG_IDS))
    if unknown:
        raise ValueError(f"unknown bug IDs: {', '.join(unknown)}")
    return frozenset(chosen)
