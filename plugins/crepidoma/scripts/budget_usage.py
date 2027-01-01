"""The text of Claude Code's `/usage`: the windows, then what contributes to them.

Every line that is not understood is kept as it came. A limit line that cannot be read makes the
reading incomplete: a changed report must never pass for spare allowance.
"""

import re
from datetime import datetime

from budget_zone import reset_time

INTRO = "You are currently using"
HEADING = re.compile(r"^What.s contributing")
# What a limit looks like, in a wording not known yet too.
LIMIT = re.compile(r"\d\s*% used|^\s*Current ")
WINDOW = re.compile(
    r"^Current (?P<what>session|week)(?: \((?P<model>[^()]+)\))?: "
    r"(?P<used>\d+(?:\.\d+)?)% used(?P<rest>(?: · .*)?)$"
)
PERIOD = re.compile(r"^(?P<period>Last [^·]+?)(?: · (?P<detail>.*))?$")
BEHAVIOUR = re.compile(r"^\s+(?P<percent>\d+(?:\.\d+)?)%\s+(?P<text>.+)$")
TOP = re.compile(r"^\s+Top (?P<kind>skills|subagents|plugins): (?P<items>.+)$")
ITEM = re.compile(r"^(?P<name>.+) (?P<percent>\d+(?:\.\d+)?)%$")
MORE = re.compile(r"^\+(\d+) more$")
KINDS = ("skills", "subagents", "plugins")


def window(match: re.Match, now: datetime) -> dict:
    model = (match["model"] or "").removesuffix(" only")
    if match["what"] == "session":
        key, label = "five_hour", "Session (5 hour)"
    elif model in ("", "all models"):
        key, label = "seven_day", "Weekly (7 day)"
    else:
        key = "seven_day_" + re.sub(r"\W+", "_", model.lower()).strip("_")
        label = f"Weekly {model}"
    resets = [part for part in match["rest"].split(" · ") if part.startswith("resets ")]
    reset = reset_time(resets[0].removeprefix("resets "), now) if resets else None
    return {
        "window": key,
        "label": label,
        "utilization": float(match["used"]),
        "resets_at": reset.isoformat() if reset else None,
    }


def head(lines: list[str], now: datetime, report: dict) -> None:
    for line in lines:
        match = WINDOW.match(line.strip())
        if match and all(w["window"] != window(match, now)["window"] for w in report["windows"]):
            report["windows"].append(window(match, now))
        elif line.strip() and not line.startswith(INTRO):
            report["other"].append(line)
            if LIMIT.search(line):
                report["changed"].append(line.strip())


def new_period(match: re.Match) -> dict:
    counts = {}
    for part in (match["detail"] or "").split(" · "):
        number, _, unit = part.partition(" ")
        if number.isdigit() and unit.rstrip("s") in ("request", "session"):
            counts[unit.rstrip("s") + "s"] = int(number)
    return {
        "period": match["period"],
        "detail": match["detail"] or "",
        **counts,
        "behaviours": [],
        **{kind: [] for kind in KINDS},
        "more": {},
        "other": [],
    }


def top(period: dict, kind: str, items: str, line: str) -> None:
    for item in items.split(", "):
        if more := MORE.match(item):
            period["more"][kind] = int(more[1])
        elif found := ITEM.match(item):
            period[kind].append({"name": found["name"], "percent": float(found["percent"])})
        else:
            period["other"].append(line)
            return


def contributions(lines: list[str], report: dict) -> None:
    period = None
    for line in lines[1:]:
        if not line.strip():
            continue
        if heading := PERIOD.match(line):
            period = new_period(heading)
            report["periods"].append(period)
        elif period is None:
            if line.startswith("Approximate") and not report["note"]:
                report["note"] = line
            else:
                report["extra"].append(line)
        elif found := BEHAVIOUR.match(line):
            share = {"percent": float(found["percent"]), "text": found["text"]}
            period["behaviours"].append(share)
        elif found := TOP.match(line):
            top(period, found["kind"], found["items"], line)
        else:
            period["other"].append(line)


def parse(text: str, now: datetime) -> dict:
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if HEADING.match(line)), len(lines))
    report = {"windows": [], "other": [], "changed": [], "section": lines[start:]}
    report |= {"note": "", "periods": [], "extra": []}
    head(lines[:start], now, report)
    contributions(report["section"], report)
    return report


def unread(lines: list[str]) -> str:
    return "The reading is incomplete, unread limit line(s): " + "; ".join(lines)


def incomplete(payload: dict) -> str:
    """Why a payload may not hold every limit; empty when it does."""
    return unread(payload["_unread"]) if payload.get("_unread") else ""


def problem(report: dict) -> str:
    """Why the report's windows cannot be trusted; empty when they can."""
    if report["changed"]:
        return "Claude Code's usage report has changed. " + unread(report["changed"])
    if not report["windows"]:
        return "Claude Code's usage report has no windows (empty, or its format changed)."
    return ""


def payload(report: dict) -> dict:
    """The windows in the shape of the usage endpoint's answer."""
    windows = {row["window"]: row for row in report["windows"]}
    extra = {"_unread": report["changed"]} if report["changed"] else {}
    return {"_source": "claude", **extra, **windows}
