"""Verdict of a finished test run, read from the NUnit results XML Unity writes.

Usage:
    unity_report.py [RESULTS.xml] [--expect N] [--assemblies] [--slowest N] [--causes]
                    [--frame TEXT] [--failed-filter] [--log-dir DIR] [--report FILE]

Without RESULTS the results of the last test run are read, every mode of it, from `--log-dir`,
`[unity] log_dir` or the project's cache folder. Nothing older is ever reported. Exit 1 on a
failed or inconclusive test, on a run that did not finish, ran nothing or passed nothing, and on
fewer tests than --expect: a test assembly that fails to compile is absent from a run, not failed.
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET  # parses only the editor's own result files
from pathlib import Path

import unity_common as common
import unity_layout as layout

BAD = {"Failed": "FAIL", "Error": "FAIL", "Inconclusive": "INCONCLUSIVE"}
LAST_RUN = "last-run.json"


def number(text: str | None) -> float:
    # Unity writes durations in the machine's culture, which may use a decimal comma.
    try:
        return float((text or "0").replace(",", "."))
    except ValueError:
        return 0.0


def log_folder(argument: str | None, config: dict, project: Path, host: common.Host) -> Path:
    return common.folder(
        argument, config.get("log_dir"), project, lambda: common.scratch(host, project) / "logs"
    )


def has_doctype(data: bytes) -> bool:
    # Without its nulls, UTF-16 and UTF-32 spell the declaration in the same bytes as UTF-8.
    return b"<!DOCTYPE" in data.replace(b"\x00", b"")


def load(path: Path) -> ET.Element:
    """The root of a finished run; UnityError (exit 1) when there is none."""
    if not path.is_file():
        raise common.UnityError(
            f"tests=fail results=missing: no results at {path.as_posix()}: the run did not finish",
            1,
        )
    data = path.read_bytes()
    # Standard library only, so no defusedxml: the editor never writes a DOCTYPE, refuse any.
    if has_doctype(data):
        raise common.UnityError(f"{path.name}: unreadable results (DOCTYPE refused)", 1)
    try:
        root = ET.fromstring(data)  # noqa: S314
    except ET.ParseError as error:
        raise common.UnityError(f"{path.name}: unreadable results ({error})", 1) from None
    if root.tag != "test-run" or root.get("result") is None:
        reason = "no run result in the file"
    elif int(root.get("total") or 0) == 0:
        reason = "no test ran: the filter matched nothing or an assembly did not compile"
    else:
        return root
    raise common.UnityError(f"{path.name}: incomplete results ({reason})", 1)


def headline(message: str) -> str:
    """The first line, and the "But was" line beside it: "Expected: 3" alone says nothing."""
    lines = [line.strip() for line in message.strip().splitlines()]
    if not lines:
        return ""
    actual = next((line for line in lines[1:] if line.startswith("But was")), "")
    return f"{lines[0]} | {actual}" if actual else lines[0]


def message_of(case: ET.Element) -> str:
    return (
        case.findtext("failure/message")  # scrub:allow NUnit XML elements
        or case.findtext("reason/message")  # scrub:allow NUnit XML elements
        or ""
    )


def bad_cases(root: ET.Element) -> list[ET.Element]:
    return [case for case in root.iter("test-case") if case.get("result") in BAD]


def failed(root: ET.Element) -> bool:
    counts = int(root.get("failed") or 0) + int(root.get("inconclusive") or 0)
    # A OneTimeTearDown failure can leave every case passed and only the run marked Failed.
    run_failed = (root.get("result") or "").startswith("Failed")
    # With everything skipped nothing was checked.
    return bool(counts or bad_cases(root)) or run_failed or not int(root.get("passed") or 0)


def verdict_line(root: ET.Element, ok: bool) -> str:
    counts = " ".join(
        f"{key}={root.get(key) or 0}"
        for key in ("total", "passed", "failed", "inconclusive", "skipped")
    )
    return f"tests={'ok' if ok else 'fail'} {counts} duration={number(root.get('duration')):.1f}s"


def failure_lines(root: ET.Element) -> list[str]:
    if not bad_cases(root) and not int(root.get("passed") or 0):
        return ["nothing passed: every test was skipped"]
    return [
        f"{BAD[case.get('result')]} {case.get('fullname') or case.get('name')}: "
        f"{headline(message_of(case))[:160]}"
        for case in bad_cases(root)
    ]


def fixtures(root: ET.Element) -> list[ET.Element]:
    return [s for s in root.iter("test-suite") if s.get("type") == "TestFixture"]


def failed_filter(root: ET.Element) -> str:
    """The failing fixtures in the form -testFilter takes."""
    names = {
        suite.get("fullname") or suite.get("name") or ""
        for suite in fixtures(root)
        if any(case.get("result") in BAD for case in suite.iter("test-case"))
    }
    return ";".join(sorted(names - {""}))


def causes(root: ET.Element, marker: str) -> list[str]:
    """Failures grouped by fixture and message, then by the first project frame they throw from."""
    groups: dict[tuple[str, str], int] = {}
    frames: dict[str, int] = {}
    for suite in fixtures(root):
        fixture = suite.get("fullname") or suite.get("name") or "?"
        for case in suite.iter("test-case"):
            if case.get("result") not in BAD:
                continue
            key = (fixture, headline(message_of(case)))
            groups[key] = groups.get(key, 0) + 1
            trace = (
                case.findtext("failure/stack-trace") or ""  # scrub:allow NUnit XML elements
            ).splitlines()
            frame = next((line.strip() for line in trace if marker in line), "(no project frame)")
            frames[frame] = frames.get(frame, 0) + 1
    lines = [
        f"{count:>4}  {fixture}: {message[:160]}"
        for (fixture, message), count in sorted(groups.items(), key=lambda item: -item[1])
    ]
    lines.append("by throwing frame:")
    ordered = sorted(frames.items(), key=lambda item: -item[1])
    return lines + [f"{count:>4}  {frame[-180:]}" for frame, count in ordered]


def slowest(root: ET.Element, top: int) -> list[str]:
    ordered = sorted(fixtures(root), key=lambda s: number(s.get("duration")), reverse=True)
    return [
        f"{number(s.get('duration')):.1f}s {s.get('testcasecount')} tests {s.get('fullname')}"
        for s in ordered[:top]
    ]


def assemblies(root: ET.Element) -> list[str]:
    return [
        f"{s.get('testcasecount')} tests {s.get('name')}"
        for s in root.iter("test-suite")
        if s.get("type") == "Assembly"
    ]


def start_run(folder: Path, modes: list[str]) -> None:
    """Record the run that is starting and remove what older runs left for its modes."""
    folder.mkdir(parents=True, exist_ok=True)
    for mode in modes:
        (folder / f"{mode}-results.xml").unlink(missing_ok=True)
    (folder / LAST_RUN).write_text(json.dumps({"modes": modes}), encoding="utf-8")


def last_run(folder: Path) -> dict[str, Path]:
    """{mode: results file} of the last run."""
    try:
        modes = json.loads((folder / LAST_RUN).read_text(encoding="utf-8"))["modes"]
    except (OSError, ValueError, KeyError):
        raise common.UnityError(
            f"tests=none no results: no run recorded in {folder.as_posix()}", 1
        ) from None
    if not modes:
        raise common.UnityError("tests=none the last run ran no test", 1)
    return {mode: folder / f"{mode}-results.xml" for mode in modes}


def parser() -> argparse.ArgumentParser:
    out = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    out.add_argument("results", nargs="?")
    out.add_argument("--project")
    out.add_argument("--log-dir", help="folder searched for the newest results")
    out.add_argument("--expect", type=int, help="fail when fewer tests ran")
    out.add_argument("--assemblies", action="store_true")
    out.add_argument("--slowest", type=int, default=0)
    out.add_argument("--causes", action="store_true", help="group failures by cause")
    out.add_argument(
        "--frame", default=f"{layout.ASSETS}/", help="text marking a project stack frame"
    )
    out.add_argument("--failed-filter", action="store_true", help="print failing fixtures only")
    out.add_argument("--report", help="write every line to this file")
    return out


def gather(paths: dict[str, Path]) -> tuple[dict[str, ET.Element], list[str]]:
    """The finished runs, and a line for each mode of a two-mode run that did not finish."""
    roots, broken = {}, []
    for mode, path in paths.items():
        try:
            roots[mode] = load(path)
        except common.UnityError as error:
            if len(paths) == 1:
                raise
            reason = "results=missing" if not path.is_file() else str(error)
            broken.append(f"{mode}: tests=fail {reason}")
    return roots, broken


def report(args: argparse.Namespace, host: common.Host) -> int:
    # A named results file needs no project at all.
    if args.results:
        paths = {"run": Path(args.results)}
    else:
        project = common.find_project(args.project)
        paths = last_run(log_folder(args.log_dir, common.load_config(), project, host))
    roots, broken = gather(paths)
    if args.failed_filter:
        print(";".join(filter(None, map(failed_filter, roots.values()))))
        return 1 if broken else 0
    total = sum(int(root.get("total") or 0) for root in roots.values())
    short = args.expect is not None and total < args.expect
    ok = not broken and not short and not any(failed(root) for root in roots.values())
    several = len(paths) > 1
    lines = [f"tests={'ok' if ok else 'fail'} modes={','.join(paths)}"] if several else []
    lines += broken
    if short:
        lines.append(f"fewer than {args.expect} tests ran: did a test assembly fail to compile?")
    for mode, root in roots.items():
        verdict = verdict_line(root, not failed(root) and not short)
        lines.append(f"{mode}: {verdict}" if several else verdict)
        # The verdict of a single run stays the first line.
        if short and not several:
            lines.insert(0, lines.pop())
        lines += causes(root, args.frame) if args.causes else failure_lines(root)
        lines += slowest(root, args.slowest)
        lines += assemblies(root) if args.assemblies else []
    common.emit(lines, args.report)
    return 0 if ok else 1


def main(argv: list[str] | None = None, host: common.Host | None = None) -> int:
    args = parser().parse_args(argv)
    return common.entry(lambda: report(args, host or common.Host()))


if __name__ == "__main__":
    sys.exit(main())
