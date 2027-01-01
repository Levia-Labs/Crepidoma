"""Read one frame-time recording, a CSV or JSON file with a named column, as milliseconds.

Usage: imported by ``perf_compare``; not run on its own.

Two exports are known by their header, so that they need no column name:
- PresentMon CSV (has ``SwapChainAddress``): ``msBetweenPresents``, else ``FrameTime``, in ms.
- Unity Profile Analyzer frame time export (``;`` separated): ``Frame Time (ms)``.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

TO_MS = {"s": 1000.0, "ms": 1.0, "us": 0.001, "ns": 0.000001}
# Column names the two vendors write, compared without letter case.
PROFILE_ANALYZER = ("frame time (ms)",)
PRESENTMON_MARK = "swapchainaddress"
PRESENTMON = ("msbetweenpresents", "frametime")
PRESENTMON_CHAIN = ("processid", PRESENTMON_MARK)
UNIT_PATTERNS = (
    re.compile(r"\((ms|us|µs|ns|s)\)\s*$", re.IGNORECASE),
    re.compile(r"[_ ](ms|us|µs|ns|s|sec|seconds)$", re.IGNORECASE),
    re.compile(r"^[Mm]s(?=[A-Z_])"),
    re.compile(r"(?<=[a-z])Ms$"),
)


@dataclass(frozen=True)
class Recording:
    column: str
    unit: str
    frames: list[tuple[int, float]]  # (line of a CSV or item of a JSON array, milliseconds)
    mark: str  # what the first number of a frame counts


def unit_of(name: str) -> str | None:
    """The time unit a column name states, or None."""
    for at, pattern in enumerate(UNIT_PATTERNS):
        if match := pattern.search(name.strip()):
            if at >= 2:
                return "ms"
            word = match.group(1).lower()
            return {"µs": "us", "sec": "s", "seconds": "s"}.get(word, word)
    return None


def _csv_rows(text: str) -> tuple[list[str], list[tuple[int, dict]], str]:
    first = text.partition("\n")[0]
    delimiter = max(",;\t", key=first.count)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter, skipinitialspace=True)
    try:
        header = [name.strip() for name in next(reader, [])]
        rows = [(reader.line_num, dict(zip(header, r, strict=False))) for r in reader if r]
    except csv.Error as error:
        raise ValueError(f"not a CSV: {error}") from None
    return header, rows, delimiter


def _json_rows(text: str) -> tuple[list[str], list[tuple[int, dict]], str]:
    data = json.loads(text)
    if isinstance(data, dict):
        columns = {k: v for k, v in data.items() if isinstance(v, list)}
        size = max(map(len, columns.values()), default=0)
        data = [{k: v[i] for k, v in columns.items() if i < len(v)} for i in range(size)]
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise ValueError("JSON must be an array of objects or an object of column arrays")
    header = list(dict.fromkeys(k for row in data for k in row))
    return header, list(enumerate(data, 1)), ""


def _number(value: object, delimiter: str) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str) and delimiter not in ("", ",") and "." not in value:
        value = value.replace(",", ".", 1)  # a decimal comma, possible beside another delimiter
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _column(header: list[str], wanted: str | None, presentmon: bool) -> str:
    names = {name.casefold(): name for name in header}
    if wanted:
        if wanted in header:
            return wanted
        choices = (wanted.casefold(),)
    else:
        choices = PROFILE_ANALYZER + (PRESENTMON if presentmon else ())
    found = next((names[c] for c in choices if c in names), None)
    if found is None:
        what = f"no column '{wanted}'" if wanted else "name the frame-time column with --column"
        raise ValueError(f"{what}; columns: {', '.join(header)[:300] or 'none'}")
    return found


def read(path: Path, column: str | None, unit: str | None, where: list[str]) -> Recording:
    """The frames of one recording; ValueError for anything that cannot be measured."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    as_json = path.suffix.lower() == ".json"
    header, rows, delimiter = (_json_rows if as_json else _csv_rows)(text)
    names = {name.casefold(): name for name in header}
    for condition in where:
        name, equals, value = condition.partition("=")
        if not equals or name.casefold() not in names:
            raise ValueError(f"--where {condition}: not COLUMN=VALUE with a column of the file")
        key = names[name.casefold()]
        rows = [(at, row) for at, row in rows if str(row.get(key, "")).strip() == value]
    presentmon = PRESENTMON_MARK in names
    chains = [names[c] for c in PRESENTMON_CHAIN if c in names]
    if presentmon and len({tuple(row.get(c) for c in chains) for _, row in rows}) > 1:
        raise ValueError("several processes or swap chains in one recording; pick one with --where")
    chosen = _column(header, column, presentmon)
    stated = unit_of(chosen) or ("ms" if presentmon and chosen.casefold() in PRESENTMON else None)
    if stated and unit and stated != unit:
        raise ValueError(f"column '{chosen}' is in {stated}, --unit says {unit}")
    if not (stated or unit):
        raise ValueError(f"column '{chosen}' states no unit: give --unit {'|'.join(TO_MS)}")
    factor = TO_MS[stated or unit]
    frames = []
    for at, row in rows:
        number = _number(row.get(chosen), delimiter)
        if number is None:
            mark = "item" if as_json else "line"
            raise ValueError(f"{mark} {at}: '{row.get(chosen)}' is not a frame time")
        frames.append((at, number * factor))
    return Recording(chosen, stated or unit, frames, "item" if as_json else "line")
