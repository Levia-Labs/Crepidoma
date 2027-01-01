"""The rows budget.py judges: one per window a usage reading reports."""

from datetime import UTC, datetime

from budget_view import pace

WINDOWS = (
    ("five_hour", "Session (5 hour)"),
    ("seven_day", "Weekly (7 day)"),
    ("seven_day_opus", "Weekly Opus"),
    ("seven_day_sonnet", "Weekly Sonnet"),
)
# A reading without these cannot say there is allowance left.
REQUIRED = ("five_hour", "seven_day")
WEEK = 7 * 24 * 60


class Lengths(dict):
    """Every per-model window is weekly, whichever models Claude Code names."""

    def get(self, key: str, default: int | None = None) -> int | None:
        return super().get(key, WEEK if key.startswith("seven_day_") else default)


# Each window's length: with its reset time, how far into itself a window already is.
WINDOW_MINUTES = Lengths(
    five_hour=5 * 60, seven_day=WEEK, seven_day_opus=WEEK, seven_day_sonnet=WEEK
)


def parse_reset(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def readings(
    payload: dict, now: datetime | None = None, only: list[str] | None = None
) -> list[dict]:
    """One row per window the payload reports (or only those named); absent is skipped, not zero."""
    now = now or datetime.now(UTC)
    source = payload.get("_source", "endpoint")
    windows = dict(WINDOWS)
    if source == "claude":
        windows |= {key: row["label"] for key, row in payload.items() if not key.startswith("_")}
    rows = []
    for key, label in windows.items():
        if only and key not in only:
            continue
        window = payload.get(key)
        if not isinstance(window, dict):
            continue
        used = window.get("utilization")
        if isinstance(used, bool) or not isinstance(used, (int, float)):
            continue
        reset = parse_reset(window.get("resets_at"))
        left = max(0, int((reset - now).total_seconds())) if reset else None
        length = WINDOW_MINUTES.get(key) * 60
        burnout, estimate = pace(float(used), left, length) or (None, None)
        rows.append(
            {
                "window": key,
                "label": label,
                "utilization": float(used),
                "resets_at": reset.isoformat() if reset else None,
                "seconds_until_reset": left,
                "burnout": burnout,
                "estimate_hours": estimate,
                "source": source,
            }
        )
    return rows


def missing(rows: list[dict], only: list[str] | None = None) -> str:
    """Why these rows are not enough to judge the named windows (all when none named)."""
    seen = {row["window"] for row in rows}
    gone = [key for key in REQUIRED if key not in seen and (not only or key in only)]
    return f"The usage reading lacks {', '.join(gone)}: it cannot be judged." if gone else ""
