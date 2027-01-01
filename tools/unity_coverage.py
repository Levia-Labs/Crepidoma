"""Hold per-assembly coverage of the Code Coverage package's report against a rising baseline.

Usage:
    unity_coverage.py [RESULTS] [--baseline FILE] [--tolerance P] [--assembly PATTERN]...
                      [--update-baseline] [--project DIR] [--report FILE]

RESULTS is an XML file or a folder: its OpenCover results are merged; without any, its one
summary XML is read. RESULTS, --baseline, --tolerance and --assembly fall back to `[unity]`
coverage_results, coverage_baseline, coverage_tolerance and coverage_assemblies. A pattern with a
leading `!` excludes. The tolerance is in percentage points, 0 unless given. --update-baseline
only raises floors, and
writes nothing when the run fails. Exit 0 held, 1 under the floor or nothing to judge, 2 usage.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import xml.etree.ElementTree as ET
from fnmatch import fnmatchcase
from pathlib import Path

import path_guard
import unity_common as common
import unity_report

# Root elements of the two formats: OpenCover results and ReportGenerator's XML summary.
OPENCOVER = "CoverageSession"
SUMMARY = "CoverageReport"

Counts = dict[str, tuple[int, int]]


def xml_root(path: Path) -> ET.Element:
    data = path.read_bytes()
    # Standard library only, so no defusedxml: the package never writes a DOCTYPE, refuse any.
    if unity_report.has_doctype(data):
        raise common.UnityError(f"{path.name}: unreadable report (DOCTYPE refused)", 1)
    try:
        return ET.fromstring(data)  # noqa: S314
    except ET.ParseError as error:
        raise common.UnityError(f"{path.name}: unreadable report ({error})", 1) from None


def merge_points(root: ET.Element, points: dict[str, dict[tuple, bool]]) -> None:
    """Add one OpenCover file: a point is covered when any of the files visited it."""
    for module in root.iter("Module"):
        name = module.findtext("ModuleName")
        if not name or module.get("skippedDueTo"):
            continue
        # The ids of files differ between result files, their paths do not.
        files = {entry.get("uid"): entry.get("fullPath") for entry in module.iter("File")}
        seen = points.setdefault(name, {})
        for method in module.iter("Method"):
            if method.get("skippedDueTo"):
                continue
            reference = method.find("FileRef")
            of_method = reference.get("uid") if reference is not None else None
            signature = method.findtext("Name")
            for point in method.iter("SequencePoint"):
                source = files.get(point.get("fileid") or of_method)
                key = (source, signature, point.get("sl"), point.get("offset"))
                seen[key] = seen.get(key, False) or int(point.get("vc") or 0) > 0


def summary_counts(root: ET.Element) -> Counts:
    return {
        node.get("name", ""): (
            int(node.get("coveredlines") or 0),
            int(node.get("coverablelines") or 0),
        )
        for node in root.findall("./Coverage/Assembly")  # scrub:allow XML elements
    }


def read(results: Path) -> tuple[str, Counts]:
    """(metric, {assembly: (covered, coverable)})."""
    files = [results] if results.is_file() else sorted(results.rglob("*.xml"))
    points: dict[str, dict[tuple, bool]] = {}
    summaries: list[tuple[Path, ET.Element]] = []
    for path in files:
        root = xml_root(path)
        if root.tag == OPENCOVER:
            merge_points(root, points)
        elif root.tag == SUMMARY:
            summaries.append((path, root))
    if points:
        return "points", {name: (sum(seen.values()), len(seen)) for name, seen in points.items()}
    if len(summaries) > 1:
        names = ", ".join(path.as_posix() for path, _ in summaries[:4])
        raise common.UnityError(f"{len(summaries)} summaries, pass one of them: {names}")
    if summaries:
        return "lines", summary_counts(summaries[0][1])
    raise common.UnityError(f"coverage=fail results=missing: no report at {results}", 1)


def percent(covered: int, coverable: int) -> float:
    return 100 * covered / coverable if coverable else 0.0


def floored(value: float) -> float:
    # Cut to two places: a floor equal to the measurement must hold on the next run.
    return math.floor(value * 100) / 100


def wanted(name: str, patterns: list[str]) -> bool:
    include = [p for p in patterns if not p.startswith("!")]
    if any(fnmatchcase(name, p[1:]) for p in patterns if p.startswith("!")):
        return False
    return not include or any(fnmatchcase(name, p) for p in include)


def raised(floors: dict[str, float], counts: Counts) -> dict[str, float]:
    """New floors: never below the old ones, whatever was measured."""
    new = dict(floors)
    for name, count in counts.items():
        new[name] = max(new.get(name, 0.0), floored(percent(*count)))
    return new


def load_baseline(path: Path, metric: str) -> dict[str, float]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        written = data["metric"]
        floors = {str(name): float(value) for name, value in data["assemblies"].items()}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise common.UnityError(f"unreadable baseline: {path}") from None
    if written != metric:
        raise common.UnityError(
            f"the baseline counts {written}, this report {metric}: they cannot be compared"
        )
    return floors


def judge(counts: Counts, floors: dict[str, float], tolerance: float) -> tuple[list[str], int]:
    """One line per assembly, failures first, and the number of failures."""
    bad, new, good = [], [], []
    for name in sorted(counts.keys() | floors.keys()):
        if name not in counts:
            bad.append(f"{name} missing from the report, floor {floors[name]:.2f}%")
            continue
        value = percent(*counts[name])
        shown = f"{name} {floored(value):.2f}%"
        if name not in floors:
            new.append(f"{shown} new" if floors else shown)
        elif value < floors[name] - tolerance:
            bad.append(f"{shown} floor {floors[name]:.2f}% BELOW")
        else:
            good.append(f"{shown} floor {floors[name]:.2f}%")
    return bad + new + good, len(bad)


def located(given: str | None, config: dict, key: str, project: str | None) -> Path | None:
    """An argument, from the working directory, else the config path, from the project."""
    if given:
        return Path(given).resolve()
    if configured := config.get(key):
        return (common.find_project(project) / str(configured)).resolve()
    return None


def check(args: argparse.Namespace) -> int:
    config = common.load_config()
    results = located(args.results, config, "coverage_results", args.project)
    if results is None:
        raise common.UnityError("pass RESULTS or set coverage_results under [unity]")
    baseline = located(args.baseline, config, "coverage_baseline", args.project)
    if args.update_baseline and baseline is None:
        raise common.UnityError("pass --baseline or set coverage_baseline under [unity]")
    tolerance = config.get("coverage_tolerance", 0) if args.tolerance is None else args.tolerance
    if not isinstance(tolerance, (int, float)) or not 0 <= tolerance <= 100:
        raise common.UnityError("coverage_tolerance and --tolerance take points from 0 to 100")
    patterns = args.assembly or config.get("coverage_assemblies", [])
    if not isinstance(patterns, list):
        raise common.UnityError("coverage_assemblies under [unity] takes a list of patterns")

    metric, found = read(results)
    counts = {n: c for n, c in found.items() if c[1] and wanted(n, patterns)}
    if not counts:
        names = ", ".join(sorted(found)[:6]) or "none"
        raise common.UnityError(f"coverage=fail no assembly matched; report holds: {names}", 1)
    floors: dict[str, float] = {}
    if baseline and baseline.is_file():
        held = load_baseline(baseline, metric)
        floors = {n: v for n, v in held.items() if wanted(n, patterns)}
    elif baseline and not args.update_baseline:
        raise common.UnityError(f"no baseline at {baseline}: write it with --update-baseline", 1)
    rows, failures = judge(counts, floors, tolerance)
    write = args.update_baseline and not failures
    if write:
        try:
            path_guard.checked(baseline)
        except ValueError as error:
            raise common.UnityError(str(error)) from None
        kept = load_baseline(baseline, metric) if baseline.is_file() else {}
        data = {"metric": metric, "assemblies": raised(kept, counts)}
        baseline.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(data, indent=2, sort_keys=True) + "\n"
        baseline.write_text(text, encoding="utf-8", newline="\n")
    total = percent(sum(c[0] for c in counts.values()), sum(c[1] for c in counts.values()))
    if args.update_baseline:
        state = "written" if write else "unchanged"
    else:
        state = "held" if floors else "none"
    head = (
        f"coverage={'fail' if failures else 'ok'} assemblies={len(counts)} "
        f"total={floored(total):.2f}% metric={metric} "
        f"baseline={state}"
    )
    common.emit([head, *rows], args.report)
    return 1 if failures else 0


def main(argv: list[str] | None = None, host: common.Host | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("results", nargs="?", help="report file or folder")
    parser.add_argument("--baseline", help="floor file, written by --update-baseline")
    parser.add_argument("--tolerance", type=float, help="points a run may fall below a floor")
    parser.add_argument("--assembly", action="append", help="fnmatch pattern; !PATTERN excludes")
    parser.add_argument("--update-baseline", action="store_true", help="raise the floors")
    parser.add_argument("--project")
    parser.add_argument("--report", help="write every line to this file")
    args = parser.parse_args(argv)
    return common.entry(lambda: check(args))


if __name__ == "__main__":
    sys.exit(main())
