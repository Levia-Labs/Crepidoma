"""The last logged reading, shown as old when neither source can be read."""

import json
import sys
from datetime import UTC, datetime

from budget_log import last_reading, stamp
from budget_view import span, table


def old_rows(entries: list[dict], now: datetime) -> list[dict]:
    """The logged windows with the time left as of now; pace says nothing about an old figure."""
    rows = []
    for entry in entries:
        reset = entry.get("resets_at")
        left = int((datetime.fromisoformat(reset) - now).total_seconds()) if reset else None
        rows.append(
            {
                **entry,
                "seconds_until_reset": left if left is not None and left > 0 else None,
                "burnout": None,
                "estimate_hours": None,
                "reset_since": left is not None and left <= 0,
            }
        )
    return rows


def unreadable(args: object, reason: str) -> int:
    """Say why, then show the last reading, clearly old; exit 1 all the same."""
    now = datetime.now(UTC)
    entries = last_reading(args.window)
    at = datetime.fromisoformat(entries[0]["at"]) if entries else None
    age = int((now - at).total_seconds()) if at else 0
    rows = old_rows(entries, now)
    if args.json:
        stale = {"at": entries[0]["at"], "age_seconds": age, "windows": rows} if entries else None
        print(json.dumps({"ok": False, "reason": reason, "stale": stale}))
        return 1
    print(reason, file=sys.stderr)
    if not entries:
        return 1
    print(f"OLD reading from {stamp(at)}, {span(age)} ago. Not the current usage.")
    for line in table(rows):
        print(line)
    for row in rows:
        if row["reset_since"]:
            print(f"{row['window']} has reset since that reading.")
    return 1
