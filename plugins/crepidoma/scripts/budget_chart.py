"""Burnout table for budget.py: logged usage per day, then a forecast up to the window's reset.

The forecast continues the average burn of the window so far (usage divided by days elapsed), so
one reading is enough; logged readings fill in the past days. Only the weekly windows are
charted: the 5 hour one has no days.
"""

import os
import sys
from datetime import UTC, datetime, time, timedelta

from budget_log import record, samples, stamp
from budget_source import SOURCES
from budget_view import GREEN, PLAIN, RED, label, span

ERROR = 1
ORANGE = "\x1b[38;5;208m"
DAY = timedelta(days=1)
WEEK = timedelta(days=7)
# The reset time jitters between reads; a real new window moves it by days.
SAME_WINDOW = timedelta(hours=1)
# Before this the average divides by almost nothing and forecasts nonsense.
MIN_ELAPSED = timedelta(hours=1)

Point = tuple[datetime, float | None]


def day_ends(start: datetime, reset: datetime) -> list[datetime]:
    """Local midnights inside the window, then the reset itself."""
    ends = []
    day = start.astimezone().date() + DAY
    while (midnight := datetime.combine(day, time.min).astimezone()) < reset:
        ends.append(midnight)
        day += DAY
    return [*ends, reset]


def history(window: str, reset: datetime, at: datetime, log: list[dict]) -> list[tuple]:
    """(time, percent) of the logged readings of this very window, oldest first."""
    found = []
    for entry in log:
        moment = datetime.fromisoformat(entry["at"])
        same = abs(datetime.fromisoformat(entry["resets_at"]) - reset) < SAME_WINDOW
        if entry["window"] == window and same and moment <= at:
            found.append((moment, entry["utilization"]))
    return sorted(found)


def burnout(row: dict, at: datetime, log: list[dict]) -> list[Point]:
    """(time, percent) at the end of each day of the window, with the reading itself between."""
    reset = datetime.fromisoformat(row["resets_at"])
    opened, used = reset - WEEK, row["utilization"]
    elapsed = at - opened
    rate = used / (elapsed / DAY) if elapsed >= MIN_ELAPSED else None
    known = history(row["window"], reset, at, log)
    past: list[Point] = []
    ahead: list[Point] = []
    for end in day_ends(opened, reset):
        if end <= at:
            in_day = [percent for moment, percent in known if opened <= moment < end]
            past.append((end, in_day[-1] if in_day else None))
        else:
            ahead.append((end, None if rate is None else used + rate * ((end - at) / DAY)))
        opened = end
    return [*past, (at, used), *ahead]


def date(moment: datetime) -> str:
    local = moment.astimezone()
    # A day's end is the next day's 00:00, which would read as the wrong date.
    return stamp(local - timedelta(minutes=1) if local.time() == time.min else local)


def tint(used: float) -> str:
    shown = round(used, 1)
    if shown > 100:
        return RED
    return ORANGE if shown >= 90 else GREEN


def table(points: list[Point], colour: bool) -> list[str]:
    texts = ["-" if used is None else f"{used:.1f}%" for _, used in points]
    width = max(len(text) for text in ["used", *texts])
    out = [f"{'date':<16} | {'used':>{width}}"]
    for (moment, used), text in zip(points, texts, strict=True):
        # Pad before colouring: escape codes have no width but count in len().
        cell = text.rjust(width)
        if colour and used is not None:
            cell = f"{tint(used)}{cell}{PLAIN}"
        out.append(f"{date(moment)} | {cell}")
    return out


def lines(rows: list[dict], at: datetime, log: list[dict], colour: bool = False) -> list[str]:
    weekly = [row for row in rows if row["window"].startswith("seven_day")]
    out = []
    for row in weekly:
        if len(weekly) > 1:
            out += ["", label(row["window"])]
        if row["resets_at"]:
            out += table(burnout(row, at, log), colour)
        else:
            out.append("reset unknown, no forecast")
    return out


def last_logged(log: list[dict]) -> tuple[list[dict], datetime | None]:
    """The weekly rows of the newest run whose window is still open."""
    now = datetime.now(UTC)
    fresh = [
        entry
        for entry in log
        if entry["window"].startswith("seven_day")
        and datetime.fromisoformat(entry["resets_at"]) > now
    ]
    if not fresh:
        return [], None
    at = max(datetime.fromisoformat(entry["at"]) for entry in fresh)
    return [entry for entry in fresh if datetime.fromisoformat(entry["at"]) == at], at


def heading(at: datetime, source: str, old: bool) -> str:
    named = f"(source: {SOURCES.get(source, source)})"
    if not old:
        return f"{stamp(at)} {named}"
    age = span(int((datetime.now(UTC) - at).total_seconds()))
    return f"OLD reading from {stamp(at)}, {age} ago {named}. Not the current usage."


def chart(rows: list[dict] | None, reason: str, warning: str = "") -> int:
    """Log and chart a live reading; with none, chart the last logged one, marked old."""
    at: datetime | None = datetime.now(UTC)
    old = rows is None
    if old:
        print(reason, file=sys.stderr)
        rows, at = last_logged(samples())
        if at is None:
            return ERROR
    else:
        record(rows, at)
    print(heading(at, rows[0].get("source") or "endpoint", old))
    colour = sys.stdout.isatty() and "NO_COLOR" not in os.environ
    for line in lines(rows, at, samples(), colour):
        print(line)
    if warning:
        print(warning, file=sys.stderr)
    return ERROR if warning else 0
