"""Read InspectCode reports (XML or SARIF), tell whether one proves anything, and the baseline.

Usage: imported by csharp_inspect.py; no command line of its own.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path, PureWindowsPath
from typing import NamedTuple
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

import csharp_decls as decls
import csharp_source as cs

LISTED = re.compile(r"""["']([^"'\n]+\.csproj)["']""")  # both .sln and .slnx quote their projects
BASELINE_ROW = re.compile(r"(\d+)\s+(\S+)")


class Finding(NamedTuple):
    rule: str
    path: str  # relative to the solution folder, forward slashes
    line: int
    message: str


class Report(NamedTuple):
    solution: str  # the solution file name an XML report carries
    folder: Path | None  # the solution folder a SARIF report carries
    projects: set[str]  # projects an XML report names: only those with findings
    files: bool  # whether anything in it names a file or project
    findings: list[Finding]


class Bad(Exception):
    """The report proves nothing: exit code 1."""


def listed_projects(solution: Path) -> list[str]:
    """Names of the projects the solution lists that exist."""
    found = []
    for item in LISTED.findall(cs.read(solution)):
        path = solution.parent / PureWindowsPath(item).as_posix()
        if path.is_file():
            found.append(path.stem)
    return found


def _xml(text: str) -> Report:
    root = decls.xml_root(text)
    if root.tag != "Report":
        raise Bad("not an InspectCode XML report")
    projects, findings = set(), []
    for project in root.iter("Project"):
        projects.add(project.get("Name", ""))
        for issue in project.iter("Issue"):
            path = PureWindowsPath(issue.get("File", "")).as_posix()
            line = int(issue.get("Line") or 1)  # InspectCode leaves the first line out
            findings.append(Finding(issue.get("TypeId", "?"), path, line, issue.get("Message", "")))
    solution = (root.findtext("Information/Solution") or "").strip()
    return Report(PureWindowsPath(solution).name, None, projects, bool(projects), findings)


def _sarif(text: str) -> Report:
    runs = json.loads(text)["runs"]
    if not runs or any(run["tool"]["driver"]["name"] != "InspectCode" for run in runs):
        raise Bad("not an InspectCode SARIF report")
    findings, folder, files = [], None, False
    for run in runs:
        if any(call.get("executionSuccessful") is False for call in run.get("invocations", [])):
            raise Bad("the report says the inspection did not succeed")
        uri = run.get("originalUriBaseIds", {}).get("solutionDir", {}).get("uri")
        if uri:
            folder = Path(url2pathname(urlparse(uri).path))
        files = files or bool(run.get("artifacts") or run.get("results"))
        for result in run.get("results", []):
            place = (result.get("locations") or [{}])[0].get("physicalLocation", {})
            path = unquote(place.get("artifactLocation", {}).get("uri", ""))
            line = place.get("region", {}).get("startLine", 0)
            message = " ".join(result.get("message", {}).get("text", "").split())
            findings.append(Finding(result.get("ruleId", "?"), path, line, message))
    return Report("", folder, set(), files, findings)


def read_report(path: Path) -> Report:
    if not path.is_file():
        raise Bad(f"no report at {path.name}")
    text = cs.read(path)
    try:
        return _xml(text) if text.lstrip().startswith("<") else _sarif(text)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        raise Bad(f"{path.name} is not a readable report: {error}") from None


def judge(report: Report, solution: Path, inspected: set[str] | None) -> int:
    """How many projects the report proves inspected; Bad when it is not about this solution.

    `inspected` holds the project names the tool's own log showed, None for a report given as a
    file: a report names only projects with findings, so a clean one proves nothing by itself.
    """
    listed = set(listed_projects(solution))
    if not listed:
        raise Bad(f"{solution.name} lists no project that exists, so nothing is inspected")
    if report.solution and report.solution.casefold() != solution.name.casefold():
        raise Bad(f"the report is of another solution: {report.solution}")
    if report.folder and report.folder.resolve() != solution.parent.resolve():
        raise Bad("the report is of a solution in another folder")
    if not report.solution and not report.folder:
        raise Bad("the report does not say which solution it is of")
    if foreign := sorted(report.projects - listed):
        raise Bad(f"the report is of another solution: {solution.name} lacks {foreign[0]}")
    if inspected is not None:
        proven = inspected & listed
        if not proven:
            raise Bad("InspectCode inspected none of the solution's projects")
        return len(proven)
    if not report.files:
        raise Bad("the report names no project or file, so it does not show anything was inspected")
    return len(report.projects)


def read_baseline(path: Path) -> dict[str, int]:
    found = {}
    for line in cs.read(path).splitlines():
        if not (text := line.strip()) or text.startswith("#"):
            continue
        if not (row := BASELINE_ROW.fullmatch(text)):
            raise cs.UsageError(f"{path.name}: not a `COUNT RULE` line: {text[:60]}")
        found[row[2]] = int(row[1])
    return found


def write_baseline(path: Path, counts: Counter | dict) -> None:
    head = "# InspectCode findings per rule, accepted as they stand. A count may only shrink."
    rows = [f"{counts[rule]} {rule}" for rule in sorted(counts) if counts[rule]]
    cs.write_report(str(path), [head, *rows])
