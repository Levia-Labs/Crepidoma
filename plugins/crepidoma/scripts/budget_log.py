"""Reading log for budget.py: one JSON line per usage window and run, shared by every project.

The file is `~/.cache/crepidoma/budget.jsonl` (under XDG_STATE_HOME when set). Each line holds
`at` (UTC), `window`, `utilization` (percent), `resets_at`, `burnout` and `estimate_hours`.
"""

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

FIELDS = ("window", "utilization", "resets_at", "burnout", "estimate_hours")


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
    """Whether a line has what the chart needs; an interrupted write leaves half a line."""
    if not isinstance(entry, dict) or not isinstance(entry.get("utilization"), (int, float)):
        return False
    try:
        times = [datetime.fromisoformat(entry[key]) for key in ("at", "resets_at")]
    except (KeyError, TypeError, ValueError):
        return False
    return all(time.tzinfo for time in times) and isinstance(entry.get("window"), str)


def samples() -> list[dict]:
    try:
        text = log_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    entries = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if usable(entry):
            entries.append(entry)
    return entries
