"""Run Go benchmarks and compare them with a saved result under a given limit.

Usage: go_bench.py --baseline FILE (--limit PCT | --save) [--bench REGEX] [--count N]
       [--package PKG] [--metric UNIT]... [--project DIR] [--go PATH] [--report FILE]
Keys in `[go]` of crepidoma.toml: bench_baseline, bench_limit. The median of `--count` runs is
compared; units ending in "/s" are better when higher. A benchmark that vanished fails.
"""

import argparse
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

from path_guard import checked
from project_root import config_table, find_root, repo_top

# go prints the name and a tab, runs, then the result: anything printed meanwhile lands between
STARTED = re.compile(r"(Benchmark\S*) *\t(.*)$")
RESULT = re.compile(r"(\d+)[ \t]*\t *(\S+ ns/op.*)$")
VALUE = re.compile(r"([\d.eE+]+)\s+(\S+)")
SHOWN = 10


def scan(output: str) -> tuple[list, list[str]]:
    """(package, name, values) per result, and what started or finished without its other half."""
    rows, lost, package, pending = [], [], "", None
    for line in output.splitlines():
        if line.startswith("pkg: "):
            lost += [pending[1]] if pending else []
            package, pending = line[5:].strip(), None
            continue
        if started := STARTED.search(line):
            lost += [pending[1]] if pending else []
            pending, line = (package, started[1]), started[2]
        if not (result := RESULT.search(line)):
            continue
        if not pending:
            lost.append(line.strip()[:80])
            continue
        values = VALUE.findall(result[2])
        # a run that skipped part way reports NaN, which is over no limit
        if values and values[0][1] == "ns/op":
            rows.append((*pending, values))
        else:
            lost.append(pending[1])
        pending = None
    return rows, [*lost, *([pending[1]] if pending else [])]


def parse(output: str) -> dict[str, dict[str, float]]:
    """Median of each metric per benchmark, keyed by package and name."""
    return read(output)[0]


def read(output: str) -> tuple[dict[str, dict[str, float]], list[str]]:
    """The medians, and the benchmarks without a usable result."""
    rows, lost = scan(output)
    # go appends -GOMAXPROCS to every name; a suffix that differs belongs to the name itself
    suffixes = {(re.search(r"-\d+$", name) or [""])[0] for _, name, _ in rows}
    cut = len(suffixes.pop()) if len(suffixes) == 1 else 0
    samples: dict[str, dict[str, list[float]]] = {}
    for package, name, values in rows:
        key = f"{package} {name[: len(name) - cut]}".strip()
        for number, unit in values:
            samples.setdefault(key, {}).setdefault(unit, []).append(float(number))
    medians = {k: {u: statistics.median(v) for u, v in m.items()} for k, m in samples.items()}
    return medians, list(dict.fromkeys(lost))


def change(unit: str, old: float, new: float) -> float:
    """Percent by which the metric got worse; negative when it improved."""
    if unit.endswith("/s"):
        old, new = new, old
    if old == 0:
        return math.inf if new else 0.0
    return (new - old) / old * 100


def compare(saved: dict, current: dict, metrics: list[str], limit: float):
    """Failing lines, every compared row, and the number of benchmarks compared."""
    bad, rows, compared = [], [], 0
    for name, old in sorted(saved.items()):
        if name not in current:
            bad.append(f"missing: {name}")
            continue
        shared = []
        for unit in metrics:
            sides = [("saved", old), ("current", current[name])]
            gone = [side for side, values in sides if unit not in values]
            if gone:
                bad.append(f"no {unit} in the {' and '.join(gone)} result: {name}")
            else:
                shared.append(unit)
        compared += bool(shared)
        for unit in shared:
            worse = change(unit, old[unit], current[name][unit])
            row = f"{name} {unit} {old[unit]:g} -> {current[name][unit]:g} ({worse:+.1f}% worse)"
            rows.append(row)
            if worse > limit:
                bad.append(row)
    return bad, rows, compared


def load(path: Path) -> dict[str, dict[str, float]]:
    try:
        saved = json.loads(path.read_text(encoding="utf-8-sig"))["benchmarks"]
        assert saved and all(isinstance(m, dict) for m in saved.values())
        assert all(isinstance(v, int | float) for m in saved.values() for v in m.values())
    except FileNotFoundError:
        raise ValueError(f"no saved result at {path}; create it with --save") from None
    except (KeyError, TypeError, AttributeError, AssertionError, json.JSONDecodeError):
        raise ValueError(f"{path} holds no saved benchmarks; rewrite it with --save") from None
    return saved


def inputs(args: argparse.Namespace, cwd: Path) -> tuple[Path, float]:
    table = config_table(cwd, "go")
    if args.baseline:
        baseline = cwd / args.baseline
    elif table.get("bench_baseline"):
        baseline = repo_top(cwd) / str(table["bench_baseline"])
    else:
        raise ValueError("pass --baseline FILE or set bench_baseline under [go]")
    limit = args.limit if args.limit is not None else table.get("bench_limit")
    if limit is None and not args.save:
        raise ValueError("pass --limit PCT or set bench_limit under [go]")
    limit = 0.0 if limit is None else float(str(limit))
    if not 0 <= limit < math.inf:
        raise ValueError("--limit / bench_limit must be a percent of 0 or more")
    return baseline, limit


def main(argv: list[str] | None = None, run=subprocess.run) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    for flag in ("--baseline", "--project", "--go", "--report"):
        parser.add_argument(flag)
    parser.add_argument("--limit", type=float)
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--bench", default=".")
    parser.add_argument("--count", type=int, default=5)
    parser.add_argument("--package", default="./...")
    parser.add_argument("--metric", action="append")
    args = parser.parse_args(argv)
    go = args.go or os.environ.get("GO") or shutil.which("go")
    try:
        if not go:
            raise ValueError("go not found; pass --go PATH or set GO")
        if args.package.startswith("-") or args.count < 1:
            raise ValueError("--package must be a package pattern and --count at least 1")
        cwd = Path.cwd()
        baseline, limit = inputs(args, cwd)
        target = checked(baseline) if args.save else baseline
        report = checked(Path(args.report)) if args.report else None
        saved = None if args.save else load(baseline)
        root = find_root("go", cwd, args.project)
        command = [go, "test", "-run", "^$", "-bench", args.bench, "-benchmem"]
        command += ["-count", str(args.count), args.package]
        options = {"capture_output": True, "encoding": "utf-8", "errors": "replace"}
        done = run(command, cwd=root, check=False, **options)
    except (ValueError, OSError) as error:
        print(f"go:bench: {error}", file=sys.stderr)
        return 2
    current, lost = read(done.stdout)
    rows: list[str] = []
    if done.returncode or not current or lost:
        lines = f"{done.stdout}\n{done.stderr}".splitlines()
        bad = [x for x in lines if x.startswith(("--- FAIL", "FAIL", "panic:")) or ".go:" in x]
        head = "go test failed" if done.returncode else "no benchmarks ran"
        if lost:
            bad = [f"no result: {name}" for name in lost] + bad
            if not done.returncode:
                head = f"{len(lost)} benchmarks without a result"
        failed = True
    elif saved is None:
        data = json.dumps({"benchmarks": current}, indent=1, sort_keys=True)
        target.write_text(data + "\n", encoding="utf-8", newline="\n")
        head, bad, failed = f"saved {len(current)} benchmarks", [], False
    else:
        bad, rows, compared = compare(saved, current, args.metric or ["ns/op"], limit)
        head = f"{compared} compared, {len(bad)} over the {limit:g}% limit or missing"
        bad += [f"new: {name}" for name in sorted(set(current) - set(saved))]
        failed = not compared or any(not line.startswith("new: ") for line in bad)
    if report:
        text = "\n".join([head, *bad, *rows, done.stdout, done.stderr])
        report.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(f"bench: {head}")
    for line in bad[:SHOWN]:
        print(f"  {line[:90]}")
    if len(bad) > SHOWN:
        print(f"  ... {len(bad) - SHOWN} more (--report FILE)")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
