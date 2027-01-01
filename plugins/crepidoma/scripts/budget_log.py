"""Reading log for budget.py: one JSON line per usage window and run, shared by every project.

The file is `~/.cache/crepidoma/budget.jsonl` (under XDG_STATE_HOME when set). Each line holds
`at` (UTC), `window`, `utilization` (percent), `resets_at` (null when unknown), `burnout`,
`estimate_hours` and `source` (`endpoint` or `claude`).
"""

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

FIELDS = ("window", "utilization", "resets_at", "burnout", "estimate_hours", "source")


def log_path() -> Path:
    # Usage belongs to the account, so unlike the hook state this is not keyed by project.
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".cache")
    return base / "crepidoma" / "budget.jsonl"  # scrub:allow own state folder in the user cache


def stamp(at: datetime) -> str:
    return at.astimezone().strftime("%Y-%m-%d %H:%M")


def record(rows: list[dict], at: datetime) -> None:
    """Append one run; a failed write warns, since the reading itself is still good."""
    moment = at.astimezone(UTC).isoformat()
    text = "".join(
        json.dumps({"at": moment, **{key: row.get(key) for key in FIELDS}}) + "\n" for row in rows
    )
    path = log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as log:
            log.write(text)
    except OSError as error:
        print(f"Reading not saved to the budget log: {error}", file=sys.stderr)


def usable(entry: object) -> bool:
    """Whether a line is a whole reading; an interrupted write leaves half a line."""
    if not isinstance(entry, dict) or not isinstance(entry.get("utilization"), (int, float)):
        return False
    try:
        keys = ("at", "resets_at") if entry["resets_at"] is not None else ("at",)
        times = [datetime.fromisoformat(entry[key]) for key in keys]
    except (KeyError, TypeError, ValueError):
        return False
    return all(time.tzinfo for time in times) and isinstance(entry.get("window"), str)


def entries() -> list[dict]:
    try:
        text = log_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    found = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if usable(entry):
            found.append(entry)
    return found


def samples() -> list[dict]:
    """The readings the chart can place: those whose reset is known."""
    return [entry for entry in entries() if entry["resets_at"] is not None]


def last_reading(only: list[str] | None = None) -> list[dict]:
    """The windows (or only those named) of the newest run, reset known or not."""
    found = [entry for entry in entries() if not only or entry["window"] in only]
    if not found:
        return []
    newest = max(datetime.fromisoformat(entry["at"]) for entry in found)
    return [entry for entry in found if datetime.fromisoformat(entry["at"]) == newest]
