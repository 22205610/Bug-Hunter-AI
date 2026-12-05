"""``bughunter scan <url>``: run one exploratory test from the terminal and write reports
(FR-36, US-32).

Exit codes: 0 no bug at or above ``--fail-on``; 1 such a bug was found; 2 bad arguments or
settings; 3 the run failed (no LLM, browser error); 130 cancelled with Ctrl-C."""

import argparse
import asyncio
import contextlib
import os
import re
import signal
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO
from urllib.parse import urlparse

from bughunter_agent import providers, report
from bughunter_agent.guardrails import DEFAULT_DENY_LIST
from bughunter_agent.loop import AgentLoop, RunConfig, RunResult
from bughunter_agent.models import BugCategory, RunStatus, Severity
from bughunter_agent.sinks import EventCancel, MemorySink

EXIT_OK, EXIT_BUGS, EXIT_USAGE, EXIT_FAILED, EXIT_CANCELLED = 0, 1, 2, 3, 130
SEVERITIES = [s.value for s in sorted(Severity, key=lambda s: -s.rank)]


def http_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise argparse.ArgumentTypeError(f"{value!r} is not an http(s) URL")
    return value


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def positive_float(value: str) -> float:
    number = float(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return number


def categories(value: str) -> tuple[BugCategory, ...]:
    names = [n.strip().lower() for n in value.split(",") if n.strip()]
    try:
        chosen = tuple(BugCategory(n) for n in names)
    except ValueError as exc:
        valid = ", ".join(c.value for c in BugCategory)
        raise argparse.ArgumentTypeError(f"{exc}; choose from {valid}") from exc
    if not chosen:
        raise argparse.ArgumentTypeError("choose at least one category")
    return chosen


def regex(value: str) -> str:
    try:
        re.compile(value)
    except re.error as exc:
        raise argparse.ArgumentTypeError(f"invalid regular expression: {exc}") from exc
    return value


def report_file(value: str) -> Path:
    path = Path(value)
    if path.suffix.lstrip(".") not in report.FORMATS:
        raise argparse.ArgumentTypeError(
            f"the report file must end in {', '.join('.' + f for f in report.FORMATS)}"
        )
    return path


def parser() -> argparse.ArgumentParser:
    main = argparse.ArgumentParser(
        prog="bughunter", description="Bug Hunter: an AI agent that explores a website for bugs."
    )
    commands = main.add_subparsers(dest="command", required=True)
    scan = commands.add_parser(
        "scan",
        help="explore a website and report the bugs found",
        description="Explore a website with an LLM-driven browser and report the bugs found.",
    )
    scan.add_argument("url", type=http_url, help="start page; the agent stays on its origin")
    limits = scan.add_argument_group("limits")
    limits.add_argument("--steps", type=positive_int, default=30, help="max steps (30)")
    limits.add_argument("--minutes", type=positive_float, default=5.0, help="max minutes (5)")
    what = scan.add_argument_group("what to look for")
    what.add_argument(
        "--categories",
        type=categories,
        default=tuple(BugCategory),
        help="comma-separated: " + ",".join(c.value for c in BugCategory) + " (all)",
    )
    judges = what.add_mutually_exclusive_group()
    judges.add_argument(
        "--visual-judge",
        action="store_true",
        help="also let the LLM judge screenshots (slower; small models over-report)",
    )
    judges.add_argument("--no-judges", action="store_true", help="use no LLM judges at all")
    what.add_argument("--focus", help="steer the agent, e.g. 'the checkout flow'")
    what.add_argument(
        "--slow-ms", type=positive_int, default=3000, help="slow-page threshold in ms (3000)"
    )
    what.add_argument(
        "--deny-list",
        type=regex,
        default=DEFAULT_DENY_LIST,
        help="regex of element labels never to click (default: log out, delete account, ...)",
    )
    llm = scan.add_argument_group("LLM (defaults from the environment and .env)")
    llm.add_argument("--provider", choices=providers.KNOWN, help="primary provider")
    llm.add_argument("--fallback", metavar="NAMES", help="comma-separated fallbacks, or 'none'")
    llm.add_argument("--env-file", type=Path, default=Path(".env"), help="settings file (.env)")
    out = scan.add_argument_group("output")
    out.add_argument("--out", type=Path, help="report folder (reports/<host>-<time>)")
    out.add_argument(
        "--report", type=report_file, help="also write one report here (.html/.md/.json)"
    )
    out.add_argument(
        "--fail-on",
        choices=[*SEVERITIES, "never"],
        default="critical",
        help="exit with 1 if a bug at or above this severity is found (critical)",
    )
    out.add_argument("--headed", action="store_true", help="show the browser window")
    out.add_argument("-q", "--quiet", action="store_true", help="only print the summary")
    return main


def default_out_dir(url: str, now: datetime | None = None) -> Path:
    host = re.sub(r"[^a-zA-Z0-9.-]+", "-", urlparse(url).netloc).strip("-") or "site"
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
    return Path("reports") / f"{host}-{stamp}"


def exit_code(result: RunResult, fail_on: str) -> int:
    if result.status is RunStatus.FAILED:
        return EXIT_FAILED
    if result.status is RunStatus.CANCELLED:
        return EXIT_CANCELLED
    if fail_on != "never":
        floor = Severity(fail_on).rank
        if any(b.severity.rank >= floor for b in result.bugs):
            return EXIT_BUGS
    return EXIT_OK


def summary(result: RunResult) -> str:
    counts = [
        f"{n} {s.value}"
        for s in sorted(Severity, key=lambda s: -s.rank)
        if (n := sum(b.severity is s for b in result.bugs))
    ]
    found = f"{len(result.bugs)} bug(s)" + (f" ({', '.join(counts)})" if counts else "")
    return (
        f"Run {result.status.value}" + (f": {result.message}" if result.message else "") + "\n"
        f"{found} in {len(result.steps)} steps, {result.stats.duration_s:g} s, "
        f"{result.stats.llm_calls} LLM calls"
    )


async def scan(args: argparse.Namespace, say: Callable[[str], None]) -> int:
    providers.load_dotenv(args.env_file)
    settings = providers.LLMSettings.from_env(os.environ).with_overrides(
        args.provider, args.fallback
    )
    try:
        chain, notes = providers.build_chain(settings)
    except providers.ConfigError as exc:
        say(f"error: {exc}")
        return EXIT_USAGE
    for note in notes:
        say(f"note: {note}")
    say(f"Scanning {args.url} with {chain.name} (up to {args.steps} steps, {args.minutes:g} min)")

    config = RunConfig(
        base_url=args.url,
        max_steps=args.steps,
        max_duration_s=args.minutes * 60,
        detectors=args.categories,
        visual_judge=args.visual_judge,
        logic_judge=not args.no_judges,
        focus=args.focus,
        deny_list_regex=args.deny_list,
        headless=not args.headed,
        slow_page_threshold_ms=args.slow_ms,
    )
    cancel = EventCancel()
    loop = asyncio.get_running_loop()

    def on_interrupt() -> None:
        say("Stopping after the current step (Ctrl-C again to abort)...")
        cancel.cancel()
        loop.remove_signal_handler(signal.SIGINT)

    with contextlib.suppress(NotImplementedError):  # Windows has no loop signal handlers
        loop.add_signal_handler(signal.SIGINT, on_interrupt)
    try:
        sink = MemorySink(log=None if args.quiet else say)
        result = await AgentLoop(config, chain, sink=sink, cancel=cancel).run()
    finally:
        with contextlib.suppress(NotImplementedError):
            loop.remove_signal_handler(signal.SIGINT)
        await chain.aclose()

    out_dir = args.out or default_out_dir(args.url, result.started_at)
    paths = report.write(result, out_dir)
    if args.report:
        fmt = args.report.suffix.lstrip(".")
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_bytes(paths[fmt].read_bytes())
    say(summary(result))
    say(f"Reports: {paths['html']}  {paths['md']}  {paths['json']}")
    if args.report:
        say(f"         {args.report}")
    return exit_code(result, args.fail_on)


def main(argv: Sequence[str] | None = None, stdout: TextIO | None = None) -> int:
    stream = stdout or sys.stdout

    def say(line: str) -> None:
        print(line, file=stream, flush=True)

    args = parser().parse_args(argv)
    return asyncio.run(scan(args, say))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
