"""Compare two frame-time recordings: mean, median, percentiles, worst frames, share over budget.

Usage: perf_compare.py BEFORE AFTER [--column NAME] [--after-column NAME] [--unit s|ms|us|ns]
       [--budget-ms N] [--max-rise METRIC=N ...] [--skip-frames N] [--skip-seconds S]
       [--min-frames N] [--where COLUMN=VALUE ...] [--worst N] [--json] [--report FILE]

Percentiles interpolate linearly between the closest ranks (rank = (n - 1) * p / 100), the rule of
NumPy's default and Excel's PERCENTILE.INC. ``--max-rise`` bounds how far AFTER may exceed BEFORE:
percent for mean, median, p95, p99 and max, percentage points for ``over`` (share over budget).
Defaults for column, unit, budget, warm-up, min_frames and max_rise: ``[perf]`` of crepidoma.toml.
Exit 0 compared (within any limits), 1 a limit exceeded, 2 usage or unreadable recording.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

import asset_common as ac
import perf_frames as pf
from project_root import config_table

TIMES = ("mean", "median", "p95", "p99", "max")
METRICS = (*TIMES, "over")
# p99 needs 100 frames before a single frame lies above it.
MIN_FRAMES = 100
NUMBERS = {"budget_ms": None, "min_frames": MIN_FRAMES, "skip_frames": 0, "skip_seconds": 0}


def percentile(ordered: list[float], p: float) -> float:
    """The p-th percentile of sorted values, linear between the two closest ranks."""
    rank = (len(ordered) - 1) * p / 100
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def measure(recording: pf.Recording, args: argparse.Namespace) -> dict:
    """The numbers of one recording after its warm-up; ValueError for too few frames."""
    elapsed, late = 0.0, 0
    for _, ms in recording.frames:
        if elapsed >= args.skip_seconds * 1000:
            break
        elapsed += ms
        late += 1
    skipped = min(max(late, args.skip_frames), len(recording.frames))
    frames = recording.frames[skipped:]
    if len(frames) < max(args.min_frames, 1):
        raise ValueError(f"{len(frames)} frames after warm-up, {max(args.min_frames, 1)} needed")
    ordered = sorted(ms for _, ms in frames)
    found = {
        "column": recording.column,
        "frames": len(frames),
        "skipped": skipped,
        "mean": statistics.fmean(ordered),
        "median": percentile(ordered, 50),
        "p95": percentile(ordered, 95),
        "p99": percentile(ordered, 99),
        "max": ordered[-1],
        "worst": sorted(frames, key=lambda f: (-f[1], f[0]))[: args.worst],
        "mark": recording.mark,
    }
    if args.budget_ms is not None:
        found["over"] = 100 * sum(ms > args.budget_ms for ms in ordered) / len(ordered)
    return found


def rise(name: str, before: dict, after: dict) -> float:
    """How far AFTER exceeds BEFORE: percentage points for ``over``, else percent."""
    old, new = before[name], after[name]
    if name == "over":
        return new - old
    if old == 0:
        return math.inf if new > 0 else 0.0
    return 100 * (new - old) / old


def judge(limits: dict[str, float], before: dict, after: dict) -> tuple[bool, str]:
    if not limits:
        return False, "no limits given: nothing judged"
    unit = {name: " pt" if name == "over" else "%" for name in limits}
    failed = [
        f"{n} {rise(n, before, after):+.1f}{unit[n]} > {limits[n]:g}{unit[n]}"
        for n in limits
        if rise(n, before, after) > limits[n]
    ]
    if failed:
        return True, f"FAIL {'; '.join(failed)}"
    return False, f"within limits: {', '.join(f'{n} <= {v:g}{unit[n]}' for n, v in limits.items())}"


def table(before: dict, after: dict, budget: float | None) -> list[str]:
    def row(label: str, old: str, new: str, change: str = "") -> str:
        return f"{label:<18}{old:>12}{new:>12}{change:>10}".rstrip()

    lines = [row("", "before", "after", "change")]
    lines.append(row("frames", str(before["frames"]), str(after["frames"])))
    for name in TIMES:
        change = rise(name, before, after)
        lines.append(
            row(f"{name} ms", f"{before[name]:.2f}", f"{after[name]:.2f}", f"{change:+.1f}%")
        )
    if budget is not None:
        change = f"{rise('over', before, after):+.1f} pt"
        old, new = f"{before['over']:.1f}%", f"{after['over']:.1f}%"
        lines.append(row(f"over {budget:g} ms", old, new, change))
    return lines


def _worst(side: str, found: dict) -> str:
    frames = ", ".join(f"{ms:.2f} ({found['mark']} {at})" for at, ms in found["worst"])
    return f"worst {side}: {frames}"


def _limit(text: str) -> tuple[str, float]:
    name, _, value = text.partition("=")
    try:
        number = float(value)
    except ValueError:
        number = math.nan
    if name not in METRICS or not math.isfinite(number):
        raise argparse.ArgumentTypeError(f"not METRIC=N with {', '.join(METRICS)}: {text}")
    return name, number


def _configure(args: argparse.Namespace) -> None:
    """Fill what the command line left open from ``[perf]``; ValueError for a wrong entry."""
    table_ = config_table(Path.cwd(), "perf")
    unknown = sorted(set(table_) - {"column", "unit", "max_rise", *NUMBERS})
    if unknown:
        raise ValueError(f"[perf] unknown key: {', '.join(unknown)}")
    for key in ("column", "unit"):
        value = table_.get(key)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"[perf] {key} must be a string")
        setattr(args, key, getattr(args, key) or value)
    if args.unit and args.unit not in pf.TO_MS:
        raise ValueError(f"[perf] unit must be one of {', '.join(pf.TO_MS)}")
    for key, default in NUMBERS.items():
        value = table_.get(key, default)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int | float)):
            raise ValueError(f"[perf] {key} must be a number")
        if getattr(args, key) is None:
            setattr(args, key, value)
    args.skip_frames, args.min_frames = int(args.skip_frames), int(args.min_frames)
    limits = table_.get("max_rise", {})
    if not isinstance(limits, dict):
        raise ValueError("[perf] max_rise must be a table")
    try:
        merged = dict(_limit(f"{k}={v}") for k, v in limits.items())
    except argparse.ArgumentTypeError as error:
        raise ValueError(f"[perf] max_rise: {error}") from None
    args.limits = merged | dict(args.max_rise)
    for key in ("skip_frames", "skip_seconds", "min_frames", "worst"):
        if getattr(args, key) < 0:
            raise ValueError(f"{key} must not be negative")
    if "over" in args.limits and args.budget_ms is None:
        raise ValueError("a limit on 'over' needs --budget-ms or [perf] budget_ms")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare two frame-time recordings.")
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--column")
    parser.add_argument("--after-column")
    parser.add_argument("--unit", choices=tuple(pf.TO_MS))
    parser.add_argument("--budget-ms", type=float)
    parser.add_argument("--max-rise", type=_limit, action="append", default=[])
    parser.add_argument("--skip-frames", type=int)
    parser.add_argument("--skip-seconds", type=float)
    parser.add_argument("--min-frames", type=int)
    parser.add_argument("--where", action="append", default=[])
    parser.add_argument("--worst", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--report")
    return parser


def _compare(args: argparse.Namespace) -> int:
    _configure(args)
    sides = []
    for path, column in (
        (args.before, args.column),
        (args.after, args.after_column or args.column),
    ):
        try:
            recording = pf.read(path, column, args.unit, args.where)
            sides.append((recording.unit, measure(recording, args)))
        except ValueError as error:
            raise ValueError(f"{path.name}: {error}") from None
    (old_unit, before), (new_unit, after) = sides
    if old_unit != new_unit:
        raise ValueError(f"different units: before is in {old_unit}, after in {new_unit}")
    failed, verdict = judge(args.limits, before, after)
    skipped = f"skipped {before['skipped']} and {after['skipped']} warm-up frames"
    columns = " and ".join(dict.fromkeys((before["column"], after["column"])))
    lines = [
        verdict,
        *table(before, after, args.budget_ms),
        f"column {columns}; {skipped}",
        "percentiles: linear interpolation between closest ranks",
        _worst("before", before),
        _worst("after", after),
    ]
    if args.report:
        ac.write_report(args.report, "".join(f"{line}\n" for line in lines))
    if args.json:
        data = {"verdict": verdict, "failed": failed, "before": before, "after": after}
        ac.say(json.dumps(data, ensure_ascii=False))
    else:
        short = [line if len(line) <= 160 else f"{line[:157]}..." for line in lines]
        for line in ac.cap(short):
            ac.say(line)
    return int(failed)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _compare(args)
    except (ValueError, OSError) as error:
        ac.say(f"perf:compare: {error}", sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
