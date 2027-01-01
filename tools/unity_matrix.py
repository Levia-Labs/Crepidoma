"""Compile or test a project with several installed editor versions, one after another.

Usage:
    unity_matrix.py --run compile|test [--versions V,V] [--mode edit|play] [--filter NAMES]
                    [--timeout S] [--stall S] [--package-limit-mb N] [--project DIR]
                    [--report FILE]

`--versions` falls back to `[unity] matrix_versions`. Each version works on its own copy of the
project in the per-user cache, so the project's Library and ProjectSettings stay as they are;
a copy keeps its Library for the next time. Every `file:` package is copied too, up to
--package-limit-mb or `[unity] matrix_package_limit_mb` megabytes each, 2048 unless set.
The run itself is unity:validate or unity:test.
A version whose editor is not installed, or whose run could not start, is `not run`.
Exit 0 every version passed, 1 otherwise, 2 usage.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
from collections.abc import Callable
from pathlib import Path

import unity_common as common
import unity_editor
import unity_matrix_copy as copies
import unity_procs
import unity_run
import unity_watch

Runner = Callable[[list[str], common.Host], tuple[int, list[str]]]
# unity_run's exit codes; every other one means the run did not happen.
VERDICTS = {0: "pass", 1: "fail", unity_watch.STALLED: "stalled"}
# Generous for a package of code and assets; a larger one is more likely a wrong path.
PACKAGE_LIMIT_MB = 2048


def run_task(argv: list[str], host: common.Host) -> tuple[int, list[str]]:
    """unity_run in this process, with its receipt as lines."""
    receipt = io.StringIO()
    with contextlib.redirect_stdout(receipt):
        code = unity_run.main(argv, host)
    return code, receipt.getvalue().splitlines()


def one(
    version: str,
    args: argparse.Namespace,
    config: dict,
    project: Path,
    base: Path,
    host: common.Host,
    runner: Runner,
) -> tuple[str, str]:
    """(pass, fail, stalled or `not run`, what to show beside it)."""
    # Never the override: one executable would answer for every version.
    editor, _ = unity_editor.find_editor(version, config, host, override=False)
    if editor is None:
        return "not run", "editor not installed"
    work = common.private(base / version, host)
    copy = work / "project"
    if copy.is_dir() and unity_procs.inspect(copy, host).busy:
        return "not run", "an editor has this copy open"
    limit = args.package_limit_mb
    if limit is None:
        limit = config.get("matrix_package_limit_mb", PACKAGE_LIMIT_MB)
    if not isinstance(limit, int) or limit < 0:
        raise common.UnityError("matrix_package_limit_mb takes a whole number of megabytes")
    try:
        cache = common.cache_root(host) / "crepidoma"
        copies.mirror(project, copy, cache, limit * copies.MEGABYTE)
    except copies.PackageError as error:
        return "not run", str(error)
    except (OSError, ValueError, common.UnityError) as error:
        return "not run", f"copy failed: {error}"
    argv = ["validate"] if args.run == "compile" else ["test", "--mode", args.mode]
    for flag in ("filter", "timeout", "stall"):
        if (value := getattr(args, flag)) is not None:
            argv += [f"--{flag}", str(value)]
    argv += ["--project", str(copy), "--unity-version", version, "--unity", str(editor)]
    argv += ["--log-dir", str(work / "logs")]
    started = host.clock()
    try:
        code, receipt = runner(argv, host)
    except OSError as error:
        return "not run", str(error)
    took = f"{host.clock() - started:.0f}s"
    detail = (receipt[1:2] or receipt[:1] or [""])[0]
    if code == 0:
        return "pass", took
    if code in VERDICTS:
        return VERDICTS[code], f"{took} {detail[:120]}"
    return "not run", f"exit={code} {receipt[0][:120] if receipt else ''}"


def table(args: argparse.Namespace, host: common.Host, runner: Runner) -> int:
    config = common.load_config()
    given = args.versions.split(",") if args.versions else config.get("matrix_versions")
    if not given or not isinstance(given, list):
        raise common.UnityError("pass --versions V,V or set matrix_versions under [unity]")
    versions = list(dict.fromkeys(common.safe_name(str(v).strip()) for v in given))
    project = common.find_project(args.project)
    base = common.private(common.scratch(host, project) / "matrix", host)
    rows = []
    for version in versions:
        print(f"matrix: {version}", file=sys.stderr, flush=True)
        rows.append((version, *one(version, args, config, project, base, host, runner)))
    passed = sum(verdict == "pass" for _, verdict, _ in rows)
    missed = sum(verdict == "not run" for _, verdict, _ in rows)
    head = (
        f"matrix={'ok' if passed == len(rows) else 'fail'} run={args.run} passed={passed} "
        f"failed={len(rows) - passed - missed} not_run={missed}"
    )
    lines = [f"{v} {r}{': ' if r == 'not run' else ' '}{note}" for v, r, note in rows]
    common.emit([head, *lines, f"logs={base}"], args.report)
    return 0 if passed == len(rows) else 1


def main(
    argv: list[str] | None = None, host: common.Host | None = None, runner: Runner = run_task
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", required=True, choices=("compile", "test"))
    parser.add_argument("--versions", help="comma-separated editor versions")
    parser.add_argument("--mode", choices=tuple(unity_run.MODES), default="edit")
    parser.add_argument("--filter", help="--run test: the tests to run")
    parser.add_argument("--timeout", type=int, help="seconds per version")
    parser.add_argument("--stall", type=int, help="seconds without log or processor use")
    parser.add_argument("--package-limit-mb", type=int, help="largest local package copied")
    parser.add_argument("--project")
    parser.add_argument("--report", help="write every line to this file")
    args = parser.parse_args(argv)
    host = host or common.Host()
    return common.entry(lambda: table(args, host, runner))


if __name__ == "__main__":
    sys.exit(main())
