#!/usr/bin/env python3
"""Claude usage windows against a ceiling: show, gate, wait.

Usage: budget.py {show [--json] | check [--ceiling N] | wait [--ceiling N] [--poll S] [--timeout S]}
       budget.py all [--json]  (the windows and what Claude Code says contributes to them)
       budget.py chart   (burnout per day and forecast; `show` and `chart` log every reading)
       budget.py --json --ceiling N   (hook contract: ok, over_ceiling, wait_seconds, windows)
Every mode takes --window NAME (repeatable) to judge only those windows; `wait --window five_hour
--ceiling 20` blocks until a fresh session, where the weekly figure would hold the wait for days.

Exit codes: 0 under ceiling, 1 unknown, 2 usage error, 3 at or over ceiling.
Reads the undocumented OAuth usage endpoint with the token from the Claude credentials file, or
on macOS, which keeps no such file, from the login Keychain; when that cannot be read, asks
Claude Code (`claude -p "/usage"`). The output names the source. A reading that failed both ways
is never replaced by an old one, except that `show` prints it marked as old, with exit 1.
The token is never printed and never placed in a subprocess argv.
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import UTC, datetime

from budget_all import everything
from budget_chart import chart
from budget_log import record, stamp
from budget_old import unreadable as show_old
from budget_rows import WINDOW_MINUTES, WINDOWS, missing, readings  # noqa: F401 - names of budget's
from budget_source import SOURCES, fetch
from budget_usage import incomplete
from budget_view import span, table

DEFAULT_CEILING = 95.0
DEFAULT_POLL = 300
# The endpoint answers 429 to a tight poll.
MIN_POLL = 60
UNDER, ERROR, OVER = 0, 1, 3
NO_WINDOWS = "The usage reading has no windows (none reported, or none match --window)."


def breached(rows: list[dict], ceiling: float) -> list[dict]:
    return [row for row in rows if row["utilization"] >= ceiling]


def soonest_reset(rows: list[dict]) -> int:
    waits = [row["seconds_until_reset"] for row in rows if row["seconds_until_reset"] is not None]
    return min(waits) if waits else DEFAULT_POLL


def read(only: list[str] | None = None) -> tuple[list[dict] | None, str, str]:
    """(rows, why there are none, why those there are may not be all)."""
    payload, reason = fetch()
    if payload is None:
        return None, reason, ""
    warning = incomplete(payload)
    rows = readings(payload, only=only)
    if not rows:
        return None, " ".join(filter(None, [NO_WINDOWS, warning])), ""
    return rows, "", warning


def load(only: list[str] | None, ceiling: float) -> tuple[list[dict] | None, str, str]:
    """(rows a gate may judge, why there are none, what those judged over may not include).

    A spent window is over whatever else went unread; under needs everything.
    """
    rows, reason, warning = read(only)
    if rows is None:
        return None, reason, ""
    gap = warning or missing(rows, only)
    if gap and not breached(rows, ceiling):
        return None, gap, ""
    return rows, "", gap


def unreadable(args: argparse.Namespace, reason: str) -> int:
    if args.json:
        print(json.dumps({"ok": False, "reason": reason}))
    else:
        print(reason, file=sys.stderr)
    return ERROR


def named(rows: list[dict]) -> str:
    return SOURCES[rows[0]["source"]]


def show(args: argparse.Namespace) -> int:
    rows, reason, warning = read(args.window)
    if rows is None:
        return show_old(args, reason)
    at = datetime.now(UTC)
    record(rows, at)
    if args.json:
        document = {"ok": not warning, "at": at.isoformat(), "source": rows[0]["source"]}
        if warning:
            document["reason"] = warning
        print(json.dumps({**document, "windows": rows}))
        return ERROR if warning else UNDER
    print(f"{stamp(at)} (source: {SOURCES[rows[0]['source']]})")
    colour = sys.stdout.isatty() and "NO_COLOR" not in os.environ
    for line in table(rows, colour):
        print(line)
    if warning:
        print(warning, file=sys.stderr)
    return ERROR if warning else UNDER


def check(args: argparse.Namespace) -> int:
    rows, reason, gap = load(args.window, args.ceiling)
    if rows is None:
        return unreadable(args, reason)
    over = breached(rows, args.ceiling)
    if gap and not args.json:
        print(gap, file=sys.stderr)
    if args.json:
        print(
            json.dumps(
                {
                    "ok": True,
                    "source": rows[0]["source"],
                    "ceiling": args.ceiling,
                    "over_ceiling": bool(over),
                    "breached": [row["window"] for row in over],
                    "wait_seconds": soonest_reset(over) if over else 0,
                    "windows": rows,
                    **({"reason": gap} if gap else {}),
                }
            )
        )
    elif over:
        names = ", ".join(row["window"] for row in over)
        left = span(soonest_reset(over))
        print(f"over {args.ceiling:g}%: {names}; reset in {left} (source: {named(over)})")
    else:
        print(f"under {args.ceiling:g}% (source: {named(rows)})")
    return OVER if over else UNDER


def finish(args: argparse.Namespace) -> int:
    """The deadline arrived: one last read decides, so a window that just cleared is not over."""
    rows, reason, gap = load(args.window, args.ceiling)
    if rows is None:
        print(f"timed out; usage unknown: {reason}", file=sys.stderr)
        return ERROR
    over = breached(rows, args.ceiling)
    if gap:
        print(gap, file=sys.stderr)
    if not over:
        print(f"under {args.ceiling:g}% (source: {named(rows)})")
        return UNDER
    print("timed out still over the ceiling", file=sys.stderr)
    return OVER


def wait(args: argparse.Namespace) -> int:
    poll = max(MIN_POLL, args.poll)
    deadline = time.monotonic() + args.timeout if args.timeout else None
    while True:
        rows, reason, gap = load(args.window, args.ceiling)
        if rows is None and reason == NO_WINDOWS:
            # No window to wait on (bad filter or changed payload): waiting cannot help.
            print(reason, file=sys.stderr)
            return ERROR
        if rows is None:
            # A failed read is not an exhausted allowance: report and keep waiting.
            print(f"waiting: {reason}", file=sys.stderr, flush=True)
            nap = poll
        else:
            over = breached(rows, args.ceiling)
            if gap:
                print(gap, file=sys.stderr, flush=True)
            if not over:
                print(f"under {args.ceiling:g}% (source: {named(rows)})")
                return UNDER
            nap = max(MIN_POLL, min(poll, soonest_reset(over) + 30))
            names = ", ".join(row["window"] for row in over)
            print(f"over {args.ceiling:g}%: {names}; next check in {span(nap)}", flush=True)
        if deadline is not None:
            left = deadline - time.monotonic()
            # Too little time to poll again is the deadline arriving; never poll under the floor.
            if left <= MIN_POLL:
                if left > 0:
                    time.sleep(left)
                return finish(args)
            nap = min(nap, int(left))
        time.sleep(nap)


def window_name(value: str) -> str:
    """A window to judge; per-model weekly ones are named by whoever reports them."""
    if value != "five_hour" and not re.fullmatch(r"seven_day(_[a-z0-9_]+)?", value):
        raise argparse.ArgumentTypeError(f"not a window: {value!r}")
    return value


def add_window(parser: argparse.ArgumentParser, default: object) -> None:
    parser.add_argument("--window", action="append", type=window_name, default=default)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Claude usage windows against a ceiling.")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--ceiling", type=float, default=DEFAULT_CEILING, help="percent (95)")
    add_window(parser, None)
    commands = parser.add_subparsers(dest="command")

    # SUPPRESS keeps a subcommand from overwriting a flag given before it.
    sub_show = commands.add_parser("show", help="one line per window")
    sub_show.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    add_window(sub_show, argparse.SUPPRESS)
    commands.add_parser("chart", help="burnout per day, forecast to the weekly reset")
    sub_all = commands.add_parser("all", help="windows and what contributes to them")
    sub_all.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    sub_check = commands.add_parser("check", help="exit 0 under, 3 over, 1 unknown")
    sub_check.add_argument("--ceiling", type=float, default=argparse.SUPPRESS)
    sub_check.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    add_window(sub_check, argparse.SUPPRESS)

    sub_wait = commands.add_parser("wait", help="block until under the ceiling")
    sub_wait.add_argument("--ceiling", type=float, default=argparse.SUPPRESS)
    add_window(sub_wait, argparse.SUPPRESS)
    sub_wait.add_argument("--poll", type=int, default=DEFAULT_POLL, help="seconds between reads")
    sub_wait.add_argument(
        "--timeout", type=int, default=0, help="give up after S seconds (0 = never)"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    # A console or pipe that cannot hold a character gets "?" for it, never a crash.
    for stream in (sys.stdout, sys.stderr):
        if reconfigure := getattr(stream, "reconfigure", None):
            reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    if args.command == "all":
        return everything(args, readings)
    if args.command == "show":
        return show(args)
    if args.command == "chart":
        return chart(*read())
    if args.command == "wait":
        return wait(args)
    return check(args)


if __name__ == "__main__":
    sys.exit(main())
