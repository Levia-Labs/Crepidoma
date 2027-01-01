"""Reset times as Claude Code prints them: "Jan 6, 6am (Europe/Paris)", with no year.

The next matching date is picked. A named zone needs zone data; Windows ships none for Python,
so there the time is taken as local only when the machine is set to that very zone (Windows' own
ICU maps the name to the id the registry holds). Anything else is unknown, never guessed.
"""

import contextlib
import ctypes
import os
import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

RESET = re.compile(
    r"^(?:(?P<month>[A-Z][a-z]{2}) (?P<day>\d{1,2}))?"
    r"(?:(?:,| at)? ?(?P<hour>\d{1,2})(?::(?P<minute>\d\d))? ?(?P<half>[ap]m))?"
    r" ?\((?P<zone>[^()]+)\)$"
)
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
UTC_NAMES = {"UTC", "Etc/UTC", "GMT", "Etc/GMT"}  # scrub:allow IANA zones
# A report can be a few minutes older than the clock: a reset that recently passed is the one it
# means, not the next one. Any longer, and a time a day ahead would be read as passed.
GRACE = timedelta(minutes=15)
# No window is longer than a week; a date further out than this was misread.
FURTHEST = timedelta(days=32)


def windows_zone_id(name: str) -> str | None:
    """The Windows id of an IANA zone, from the ICU library Windows 10 and later ship."""
    try:
        convert = ctypes.CDLL("icu.dll").ucal_getWindowsTimeZoneID
    except (OSError, AttributeError):
        return None
    convert.restype = ctypes.c_int32
    text, size, status = ctypes.c_wchar_p, ctypes.c_int32, ctypes.POINTER(ctypes.c_int)
    convert.argtypes = [text, size, text, size, status]
    found, error = ctypes.create_unicode_buffer(128), ctypes.c_int(0)
    length = convert(name, -1, found, len(found), ctypes.byref(error))
    return found.value if error.value <= 0 and length > 0 else None


def windows_local_id() -> str | None:
    try:
        import winreg

        key = r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation"  # scrub:allow registry key
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as opened:
            return str(winreg.QueryValueEx(opened, "TimeZoneKeyName")[0]).split("\0")[0]
    except (ImportError, OSError):
        return None


def windows_matches(name: str, local_id: str | None, convert: Callable) -> bool:
    return bool(local_id) and convert(name) == local_id


def local_zone_is(name: str) -> bool:
    if sys.platform == "win32":
        return windows_matches(name, windows_local_id(), windows_zone_id)
    current = os.environ.get("TZ", "").lstrip(":")
    if not current:
        with contextlib.suppress(OSError):
            current = (
                Path("/etc/localtime")  # scrub:allow POSIX zone
                .resolve()
                .as_posix()
                .partition("zoneinfo/")[2]
            )
    return current == name


def zone(name: str, zone_of: Callable, is_local: Callable) -> tuple[bool, tzinfo | None]:
    """(known, zone); a known zone of None is the machine's local time."""
    if name in UTC_NAMES:
        return True, UTC
    try:
        return True, zone_of(name)
    except (KeyError, ValueError, OSError):
        return is_local(name), None


def reset_time(
    text: str, now: datetime, zone_of: Callable = ZoneInfo, is_local: Callable = local_zone_is
) -> datetime | None:
    """The moment the text means, in UTC; None when it cannot be known.

    A date without a time is its first moment; a time without a date is the next such time.
    """
    match = RESET.match(text.strip())
    if not match or not (match["month"] or match["hour"]):
        return None
    hour, minute = int(match["hour"] or 12), int(match["minute"] or 0)
    if not 1 <= hour <= 12 or minute > 59 or (match["month"] and match["month"] not in MONTHS):
        return None
    hour = hour % 12 + (12 if match["half"] == "pm" else 0) if match["hour"] else 0
    known, place = zone(match["zone"].strip(), zone_of, is_local)
    if not known:
        return None
    today = (now.astimezone(place) if place else now.astimezone()).date()
    if match["month"]:
        month, day = MONTHS.index(match["month"]) + 1, int(match["day"])
        dates = [(year, month, day) for year in (today.year - 1, today.year, today.year + 1)]
    else:
        near = [today + timedelta(days=shift) for shift in (-1, 0, 1)]
        dates = [(date.year, date.month, date.day) for date in near]
    for year, month, day in dates:
        try:
            moment = datetime(year, month, day, hour, minute, tzinfo=place)
        except ValueError:
            continue
        moment = (moment if place else moment.astimezone()).astimezone(UTC)
        if moment >= now - GRACE:
            return moment if moment - now <= FURTHEST else None
    return None
