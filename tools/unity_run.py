"""Run the Unity editor in batch mode and print a short receipt.

Usage:
    unity_run.py validate
    unity_run.py test [--mode edit|play|player] [--filter NAMES] [--platform P] [--backend B]
    unity_run.py execute --method Namespace.Class.Method [--gui] [--no-quit] [--tag TEXT]
                 [-- editor arguments]
    every command: [--project DIR] [--unity-version V] [--unity PATH] [--timeout S] [--wait S]
                   [--stall S] [--log FILE] [--log-dir DIR] [--graphics] [--report FILE]

`validate` opens the project, lets it compile and fails on compiler errors. A run has no time
limit unless --timeout or `[unity] timeout` sets one. An editor already open on the project is
never touched: the run exits 3, after waiting --wait or `[unity] wait` seconds when set.
With --stall or `[unity] stall`, a batch run without log growth and processor time for that
long is ended; a --gui run is never watched.
Exit 0 clean, 1 errors, failed tests or timeout, 2 usage, 3 the project stayed open,
4 stalled.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import path_guard
import unity_common as common
import unity_editor
import unity_platforms as platforms
import unity_procs
import unity_report
import unity_watch

MODES = {"edit": "EditMode", "play": "PlayMode"}
# The lines below are the editor's own messages.
COMPILER_ERROR = re.compile(r"error CS\d{4}")
FATAL_MARKERS = (
    "Scripts have compiler errors",
    "Aborting batchmode due to failure",
    "No valid Unity Editor license",
    "Multiple Unity instances cannot open the same project",
)
POLL_SECONDS = 5
# A .NET exception with its message, up to the next inner one.
EXCEPTION = re.compile(r"(?:\w+\.)*\w*Exception\b(?::.*?)?(?= --->|$)")


@dataclass
class Context:
    args: argparse.Namespace
    host: common.Host
    config: dict
    project: Path
    editor: Path


def context(args: argparse.Namespace, host: common.Host) -> Context:
    """Find the editor and check the project is free."""
    config = common.load_config()
    project = common.find_project(args.project)
    version = unity_editor.version_of(args.unity_version, project)
    editor = unity_editor.require(version, config, host, args.unity)
    limit = common.seconds(args.wait, config, "wait") or 0
    state, _ = unity_procs.wait_free(
        lambda: unity_procs.inspect(project, host), limit, POLL_SECONDS, host
    )
    if state.busy:
        raise common.UnityError(
            f"editor=open pid={state.pid or 'unknown'}: close it or set --wait", 3
        )
    return Context(args, host, config, project, editor)


def record_run(args: argparse.Namespace, host: common.Host, modes: list[str]) -> None:
    """Note which modes are about to run, before anything can refuse the run."""
    config = common.load_config()
    project = common.find_project(args.project)
    folder = unity_report.log_folder(args.log_dir, config, project, host)
    unity_report.start_run(folder, modes)


def chosen_log(given: str) -> Path:
    # The log is removed before the run, so a name from the command line must stay in the repo.
    try:
        return path_guard.checked(Path(given))
    except ValueError as error:
        raise common.UnityError(str(error)) from None


def outputs(ctx: Context, name: str) -> tuple[Path, Path]:
    """(log, results) for one run, with old results removed so they are never read back."""
    folder = unity_report.log_folder(ctx.args.log_dir, ctx.config, ctx.project, ctx.host)
    log = chosen_log(ctx.args.log) if ctx.args.log else folder / f"{name}.log"
    results = folder / f"{name}-results.xml"
    log.parent.mkdir(parents=True, exist_ok=True)
    folder.mkdir(parents=True, exist_ok=True)
    log.unlink(missing_ok=True)
    results.unlink(missing_ok=True)
    return log, results


def run_editor(ctx: Context, log: Path, extra: list[str], gui: bool = False) -> tuple[int, str]:
    """(exit code, note about a timeout) of one editor run."""
    command = [str(ctx.editor)]
    if not gui:
        command.append("-batchmode")
        if not ctx.args.graphics:
            command.append("-nographics")
    command += ["-projectPath", str(ctx.project), "-logFile", str(log), *extra]
    timeout = common.seconds(ctx.args.timeout, ctx.config, "timeout")
    stall = None if gui else common.seconds(ctx.args.stall, ctx.config, "stall")
    if stall or timeout is not None:
        code = unity_watch.launch(ctx.host, command, log, stall, timeout)
    else:
        code = ctx.host.launch(command, timeout)
    return code, f" timed out after {timeout}s" if code == common.TIMED_OUT else ""


def compiler_errors(log: Path, markers: tuple[str, ...] = FATAL_MARKERS) -> list[str]:
    if not log.is_file():
        return ["log file missing"]
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    return list(
        dict.fromkeys(
            line.strip()
            for line in lines
            if COMPILER_ERROR.search(line) or any(marker in line for marker in markers)
        )
    )


def thrown(lines: list[str]) -> list[str]:
    """The exception and first stack line around the log's "threw exception" line."""
    marks = [i for i, line in enumerate(lines) if "threw exception" in line]
    if not marks:
        return []
    at = next((i for i in marks if "executeMethod" in lines[i]), marks[0])
    # Editors differ in whether the exception is logged after that line or before it.
    for block, pick in ((lines[at : at + 40], 0), (lines[max(0, at - 40) : at], -1)):
        found = [
            (number, match[0].strip())
            for number, line in enumerate(block)
            if not line.lstrip().startswith("at ")
            for match in EXCEPTION.finditer(line)
        ]
        if found:
            # The innermost exception is the one the method threw.
            inner = [(n, text) for n, text in found if f"---> {text}" in block[n]]
            number, message = inner[-1] if inner else found[pick]
            after = (line.strip() for line in block[number + 1 :])
            frame = next((line for line in after if line.startswith("at ")), None)
            return [message, frame] if frame else [message]
    return [lines[at].strip()]


def log_receipt(
    ctx: Context, label: str, code: int, late: str, log: Path, tagged=(), why=()
) -> int:
    errors = compiler_errors(log)
    ok = code == 0 and not errors and not why
    head = f"{label}={'ok' if ok else 'fail'} exit={code} errors={len(errors)}{late} log={log}"
    common.emit([head, *why, *errors, *tagged], ctx.args.report)
    return 0 if ok else 1


def validate(ctx: Context) -> int:
    log, _ = outputs(ctx, "validate")
    code, late = run_editor(ctx, log, ["-quit"])
    return log_receipt(ctx, "compile", code, late, log)


def execute(ctx: Context) -> int:
    args = ctx.args
    log, _ = outputs(ctx, "execute")
    extra = [] if args.gui or args.no_quit else ["-quit"]
    extra += ["-executeMethod", args.method, *args.extra]
    code, late = run_editor(ctx, log, extra, gui=args.gui)
    tags = [*ctx.config.get("execute_tags", []), *args.tag]
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines() if log.is_file() else []
    tagged = dict.fromkeys(ln.strip() for ln in lines if any(tag in ln for tag in tags))
    return log_receipt(ctx, "execute", code, late, log, tuple(tagged), thrown(lines))


def run_tests(ctx: Context, mode: str, test_filter: str | None) -> int:
    """One test run through the editor's own -runTests, and its verdict."""
    args = ctx.args
    log, results = outputs(ctx, mode)
    player = mode == "player"
    if player:
        target = args.platform or platforms.host_platform(ctx.host.platform)
        settings = platforms.write_settings(log, args.backend, args.player_timeout)
        extra = platforms.command(target, results, settings)
    else:
        extra = ["-runTests", "-testPlatform", MODES[mode], "-testResults", str(results)]
    if test_filter:
        extra += ["-testFilter", test_filter]
    code, late = run_editor(ctx, log, extra)
    built = platforms.build_line(log) if player else None
    extras = [built] if built else []
    try:
        root = unity_report.load(results)
    except common.UnityError as error:
        markers = FATAL_MARKERS + (platforms.FATAL_MARKERS if player else ())
        reason = "results=missing" if not results.is_file() else str(error)
        head = f"tests=fail exit={code} {reason}{late} log={log}"
        common.emit([head, *compiler_errors(log, markers), *extras], args.report)
        return 1
    ok = code == 0 and not unity_report.failed(root)
    head = f"{unity_report.verdict_line(root, ok)} exit={code}{late}"
    common.emit([head, *unity_report.failure_lines(root), *extras, f"log={log}"], args.report)
    return 0 if ok else 1


def add_run_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project")
    parser.add_argument("--unity-version", help="instead of the project's version file")
    parser.add_argument("--unity", help="editor executable, instead of the discovered one")
    parser.add_argument("--timeout", type=int, help="seconds before the run is stopped")
    parser.add_argument("--wait", type=int, help="seconds to wait for an open editor")
    parser.add_argument("--stall", type=int, help="seconds without log or processor use")
    parser.add_argument("--log")
    parser.add_argument("--log-dir", help="folder for logs and results")
    parser.add_argument("--graphics", action="store_true", help="omit -nographics")
    parser.add_argument("--report", help="write every line to this file")


def parser() -> argparse.ArgumentParser:
    out = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = out.add_subparsers(dest="command", required=True)
    add_run_options(commands.add_parser("validate"))
    tests = commands.add_parser("test")
    add_run_options(tests)
    tests.add_argument("--mode", choices=(*MODES, "player"), default="edit")
    tests.add_argument("--filter", help="semicolon-separated full names or a regex")
    tests.add_argument("--platform", help="player mode: test platform; default the host's")
    tests.add_argument("--backend", choices=platforms.BACKENDS, help="player mode")
    tests.add_argument("--player-timeout", type=int, help="player heartbeat timeout in seconds")
    method = commands.add_parser("execute")
    add_run_options(method)
    method.add_argument("--method", required=True)
    method.add_argument("--gui", action="store_true", help="keep the window; the method must exit")
    method.add_argument("--no-quit", action="store_true", help="for async methods that exit")
    method.add_argument("--tag", action="append", default=[], help="print log lines holding TEXT")
    return out


def main(argv: list[str] | None = None, host: common.Host | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cut = argv.index("--") if "--" in argv else len(argv)
    args = parser().parse_args(argv[:cut])
    args.extra = argv[cut + 1 :]
    host = host or common.Host()

    def body() -> int:
        if args.command == "test":
            record_run(args, host, [args.mode])
            given = (args.backend, args.platform, args.player_timeout)
            if args.mode != "player" and any(value is not None for value in given):
                needs = "--backend, --platform and --player-timeout need --mode player"
                raise common.UnityError(needs)
        if args.command == "execute" and args.gui and args.stall:
            raise common.UnityError("--stall watches batch runs; a --gui run is interactive")
        ctx = context(args, host)
        if args.command == "validate":
            return validate(ctx)
        if args.command == "execute":
            return execute(ctx)
        return run_tests(ctx, args.mode, args.filter)

    return common.entry(body)


if __name__ == "__main__":
    sys.exit(main())
