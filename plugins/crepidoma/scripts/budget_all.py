"""`budget.py all`: the windows, then what Claude Code says contributes to them."""

import json
import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime

import budget_source
import budget_usage
from budget_log import record, stamp
from budget_old import unreadable
from budget_view import table

NO_SECTION = "Claude Code's usage report has no contributing section (empty, or changed format)."


def read(readings: Callable) -> tuple[list[dict], dict | None, str]:
    """(windows, Claude Code's report, what went wrong); Claude Code is asked once."""
    payload, refused = budget_source.endpoint(budget_source.ENDPOINT_SECONDS)
    report, failed = budget_source.from_claude(budget_source.TOTAL_SECONDS)
    if report is not None:
        failed = budget_usage.problem(report)
    rows = readings(payload) if payload is not None else []
    if not rows and report is not None and report["windows"]:
        rows = readings(budget_usage.payload(report))
    if not rows:
        failed = f"{refused}\nClaude Code: {failed}" if refused else failed
    elif report is not None and not failed and not report["periods"]:
        failed = NO_SECTION
    return rows, report, failed


def document(at: datetime, rows: list[dict], report: dict | None, failed: str) -> dict:
    data = {"ok": not failed, "at": at.isoformat(), "windows": rows}
    data["source"] = rows[0]["source"]
    if failed:
        data["reason"] = failed
    if report is not None:
        data["contributing"] = {
            "source": "claude",
            "note": report["note"],
            "periods": report["periods"],
            "other": report["extra"],
        }
        data["other"] = report["other"]
    return data


def text(at: datetime, rows: list[dict], report: dict | None) -> None:
    print(stamp(at))
    colour = sys.stdout.isatty() and "NO_COLOR" not in os.environ
    for line in table(rows, colour):
        print(line)
    print(f"source: {budget_source.SOURCES[rows[0]['source']]}")
    if report is None:
        return
    for line in report["other"]:
        print(line)
    if report["section"]:
        print()
        # As Claude Code wrote it, its own note about being approximate included.
        print("\n".join(report["section"]).rstrip())


def everything(args: object, readings: Callable) -> int:
    rows, report, failed = read(readings)
    if not rows:
        return unreadable(args, failed)
    at = datetime.now(UTC)
    record(rows, at)
    if args.json:
        print(json.dumps(document(at, rows, report, failed)))
    else:
        text(at, rows, report)
        if failed:
            print(failed, file=sys.stderr)
    return 1 if failed else 0
