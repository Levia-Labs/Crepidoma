"""Run JetBrains InspectCode and hold its findings per rule against a baseline that only shrinks.

Usage: csharp_inspect.py [SOLUTION] [--project DIR] [--baseline FILE [--update-baseline]]
       [--input REPORT] [--include DIR ...] [--inspectcode PATH] [--arg=FLAG ...] [--report FILE]
InspectCode is found, never downloaded. Exit 1 when a rule grew or the report proves nothing.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import csharp_build
import csharp_decls as decls
import csharp_inspect_report as reports
import csharp_source as cs

ENV = "INSPECTCODE"  # a path to InspectCode or to the `jb` dotnet tool
TOOL_PACKAGE = "jetbrains.resharper.globaltools"  # JetBrains' dotnet tool, command `jb`
PROGRESS = re.compile(r"^\s*Inspecting (.+)\.csproj\s*$", re.M)


def find_tool(root: Path, given: str | None, dotnet: str | None) -> list[str]:
    """The command: --inspectcode, INSPECTCODE, PATH, ~/.dotnet/tools, the tool manifest."""
    for label, name in (("--inspectcode", given), (ENV, os.environ.get(ENV))):
        if name:
            if not Path(name).is_file():
                raise cs.UsageError(f"{label}: no such file: {name}")
            return _command(name)
    found = shutil.which("inspectcode") or shutil.which("jb")
    if not found:
        found = shutil.which(
            "jb",
            path=str(Path.home() / ".dotnet" / "tools"),  # scrub:allow dotnet tools folder
        )
    if found:
        return _command(found)
    for folder in (root, *root.parents):
        for name in cs.layout.MANIFESTS:
            if TOOL_PACKAGE in str(cs.layout.read_asmdef(folder / name).get("tools", "")).lower():
                return [cs.layout.find_dotnet(dotnet), "jb", "inspectcode"]
    raise cs.UsageError(f"InspectCode not found: pass --inspectcode PATH, set {ENV}, or add `jb`")


def _command(path: str) -> list[str]:
    return [path, "inspectcode"] if Path(path).stem.lower() == "jb" else [path]


def execute(command: list[str], root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        command, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def solution_of(root: Path, config: dict, given: str | None) -> Path:
    targets = csharp_build.build_targets(root, config, given)
    if len(targets) != 1 or not targets[0].lower().endswith((".sln", ".slnx")):
        raise cs.UsageError("InspectCode takes one solution: name it or set [csharp] solution")
    return root / targets[0]


def run_tool(root: Path, solution: Path, args) -> tuple[reports.Report, set[str]]:
    command = find_tool(root, args.inspectcode, args.dotnet)
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / "inspect.xml"
        tail = [str(solution), f"--output={output}", "--format=Xml", *args.arg]
        done = execute([*command, *tail], root)
        if done.returncode:
            said = (done.stderr or done.stdout).strip().splitlines()
            raise reports.Bad(
                f"InspectCode failed with exit {done.returncode}: "
                + " | ".join(line.strip()[:160] for line in said[-3:])
            )
        return reports.read_report(output), set(PROGRESS.findall(done.stdout))


def within(root: Path, solution: Path, findings: list, include: list[str]) -> list:
    """Findings with project-relative paths, under the included folders when any are named."""
    folders = [cs.inside(root, name) for name in include]
    placed = []
    for item in findings:
        full = (solution.parent / item.path).resolve()
        path = full.relative_to(root).as_posix() if full.is_relative_to(root) else item.path
        if not folders or any(f == "." or path.startswith(f"{f}/") for f in folders):
            placed.append(item._replace(path=path))
    return sorted(placed)


def compare(counts: Counter, allowed: dict[str, int]) -> tuple[list[str], list[str]]:
    """(rules that grew, rules the baseline can now lower)."""
    grew = [rule for rule in sorted(counts) if counts[rule] > allowed.get(rule, 0)]
    shrunk = [rule for rule in sorted(allowed) if counts[rule] < allowed[rule]]
    return grew, shrunk


def run(argv: list[str] | None) -> int:
    parser = cs.project_parser("csharp:inspect", __doc__, roots=False)
    parser.add_argument("solution", nargs="?", help="a .sln or .slnx; [csharp] solution")
    parser.add_argument("--baseline", help="[csharp] inspect_baseline, in the project")
    parser.add_argument("--update-baseline", action="store_true", help="lower it, or create it")
    parser.add_argument("--input", help="judge this report instead of running InspectCode")
    parser.add_argument("--include", action="append", help="[csharp] inspect_include folders")
    parser.add_argument("--inspectcode", help=f"InspectCode or jb; else {ENV}, else found")
    parser.add_argument("--dotnet", help="the dotnet host, for a manifest-pinned tool")
    parser.add_argument("--arg", action="append", default=[], help="passed to InspectCode")
    parser.add_argument("--report", help="write every finding to this file")
    args = parser.parse_args(argv)
    with decls.own_git(args.project):
        root, config = cs.open_project(args)
        solution = solution_of(root, config, args.solution)
    name = args.baseline or config["inspect_baseline"]
    if not name:
        raise cs.UsageError("no baseline: pass --baseline FILE or set [csharp] inspect_baseline")
    baseline = root / name
    if not baseline.is_file() and not args.update_baseline:
        raise cs.UsageError(f"no baseline file {name}; create it with --update-baseline")
    allowed = reports.read_baseline(baseline) if baseline.is_file() else None
    try:
        if args.input:
            report, inspected = reports.read_report(Path(args.input)), None
        else:
            report, inspected = run_tool(root, solution, args)
        projects = reports.judge(report, solution, inspected)
    except reports.Bad as reason:
        print(f"csharp:inspect: failed, {reason}")
        return 1
    found = within(root, solution, report.findings, args.include or config["inspect_include"])
    counts = Counter(item.rule for item in found)
    grew, shrunk = compare(counts, allowed if allowed is not None else dict(counts))
    summary = (
        f"csharp:inspect: {len(found)} findings of {len(counts)} rules, "
        + (f"{projects} projects; " if projects else "SARIF names no project; ")
        + f"{len(grew)} rules grew, {len(shrunk)} can shrink"
    )
    rows = [f"grew: {rule} {counts[rule]} > {(allowed or {}).get(rule, 0)}" for rule in grew]
    rows += [f"{i.path}:{i.line}: {i.rule} {i.message}" for i in found if i.rule in grew]
    if report.folder and len([*report.folder.glob("*.sln*")]) > 1:
        summary += "; not judged: SARIF does not say which solution of the folder it is of"
    if args.update_baseline and not grew:
        reports.write_baseline(baseline, counts)
        summary += "; baseline " + ("created" if allowed is None else "written")
    if args.report:
        every = [f"{i.path}:{i.line}: {i.rule} {i.message}" for i in found]
        cs.write_report(args.report, [summary, *rows[: len(grew)], *every])
    print("\n".join(cs.bound([summary, *rows])))
    return 1 if grew else 0


def main(argv: list[str] | None = None) -> int:
    return cs.run_main(run, argv)


if __name__ == "__main__":
    sys.exit(main())
