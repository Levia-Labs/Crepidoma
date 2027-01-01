"""Run a package.json script with the package manager the lockfile shows; one bounded result.

Usage: web_run.py test|types|build [--project DIR] [--manager npm|pnpm|yarn|bun]
       [--script NAME] [--timeout 600] [--report FILE] [-- SCRIPT_ARGS]
`[web]` in crepidoma.toml may set manager, test_script, types_script and build_script.
The project is found by package.json (`--project`, `[roots] node`, else the only one).
Exit codes: 0 ok, 1 the script failed or ran no tests, 2 usage.
"""

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from project_root import find_root, repo_top
from web_common import emit, load_json, setting

# Lockfile names fixed by each package manager.
LOCKFILES = {
    "package-lock.json": "npm",
    "npm-shrinkwrap.json": "npm",
    "pnpm-lock.yaml": "pnpm",
    "yarn.lock": "yarn",
    "bun.lock": "bun",
    "bun.lockb": "bun",
}
MANAGERS = tuple(dict.fromkeys(LOCKFILES.values()))
# Script names tried in order; `test` and `build` are npm's own lifecycle names.
SCRIPTS = {"test": ("test",), "types": ("typecheck", "type-check"), "build": ("build",)}
ERRORS = re.compile(
    r"(?i)\berror\b|\bfail(ed)?\b|[\u2717\u2718\u00d7\u2716]|\bTS\d{4}\b|\bExpected\b|\bReceived\b"
)
# What common runners print when they exit 0 having run nothing.
NO_TESTS = re.compile(
    r"(?im)no test files found|no tests found|no specs found"
    r"|^\s*0 passing\b"  # Mocha
    r"|^\s*0 specs, 0 failures"  # Jasmine
    r"|^\s*(?:\S{1,2}\s+)?tests\s+(?:0|no tests)\s*$"  # node:test, TAP, Vitest
    r"|^\s*tests:?\s+(?:\d+ (?:skipped|todo)[\s,|]*)+(?:\d+ total|\(\d+\))"  # all skipped
    r"|^tests:\s+0 total"  # Jest
    r"|\bexecuted 0 of \d+|^total: 0 success"  # Karma
    r"|\bran 0 tests\b"  # Bun, unittest
    r"|^1\.\.0\b"  # TAP plan
)
PASSED = re.compile(r"(?im)^.*(?:\d+ passed|^\W*pass \d+).*$")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
LINE = 150


def package(folder: Path) -> dict:
    path = folder / "package.json"
    if not path.is_file():
        return {}
    try:
        data = load_json(path.read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    return data


def find_manager(root: Path, top: Path) -> str:
    """From the nearest lockfile at or above the project, else the packageManager field."""
    for folder in (root, *root.parents):
        found = sorted({tool for name, tool in LOCKFILES.items() if (folder / name).is_file()})
        declared = str(package(folder).get("packageManager", "")).split("@")[0]
        if declared in MANAGERS and (declared in found or not found):
            return declared
        if len(found) == 1:
            return found[0]
        if found:
            raise ValueError(f"lockfiles of {' and '.join(found)} in {folder}; pass --manager")
        if folder == top:
            break
    raise ValueError("no lockfile found; pass --manager NAME or set manager under [web]")


def find_script(root: Path, kind: str, given: str | None) -> str:
    scripts = package(root).get("scripts") or {}
    wanted = setting(given, "web", f"{kind}_script")
    name = str(wanted) if wanted else next((n for n in SCRIPTS[kind] if n in scripts), None)
    if name not in scripts or not re.fullmatch(r"\w[\w:.-]*", str(name)):
        have = ", ".join(sorted(scripts)) or "none"
        raise ValueError(
            f"no {kind} script {name or ''}in {root / 'package.json'} (scripts: {have}); "
            f"pass --script NAME or set {kind}_script under [web]"
        )
    return str(name)


def check_args(executable: str, args: list[str]) -> None:
    """A Windows batch shim hands its arguments to cmd.exe, which would run metacharacters."""
    shim = executable.lower().endswith((".cmd", ".bat"))
    if shim and (bad := next((a for a in args if set(a) & set('&|<>^%!"\r\n')), None)):
        raise ValueError(f"argument not safe for a batch shim: {bad!r}")


def stop(process: subprocess.Popen) -> None:
    """End the script and everything it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    else:
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def execute(command: list[str], cwd: Path, timeout: int) -> tuple[int, str]:
    env = {"CI": "1", "NO_COLOR": "1", **os.environ}  # CI stops watch modes
    with tempfile.TemporaryFile() as sink:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=sink,
            stderr=subprocess.STDOUT,
            start_new_session=os.name != "nt",
        )
        note = ""
        try:
            code = process.wait(timeout)
        except subprocess.TimeoutExpired:
            stop(process)
            code, note = 1, f"\ntimed out after {timeout}s"
        except KeyboardInterrupt:
            stop(process)
            raise
        sink.seek(0)
        return code, ANSI.sub("", sink.read().decode("utf-8", "replace")) + note


def fitting(lines: list[str], room: int, count: int) -> list[str]:
    """The leading lines that fit in `room` bytes."""
    picked = []
    for line in lines[:count]:
        room -= len(line.encode()) + 1
        if room < 0:
            break
        picked.append(line)
    return picked


def summary(output: str) -> list[str]:
    """The first distinct error lines, then the end of the log."""
    lines = [
        line.rstrip().encode()[:LINE].decode("utf-8", "ignore")
        for line in output.splitlines()
        if line.strip()
    ]
    errors = fitting([line for line in dict.fromkeys(lines) if ERRORS.search(line)], 500, 10)
    rest = [line for line in reversed(lines) if line not in errors]
    tail = fitting(rest, 880 - sum(len(line.encode()) + 1 for line in errors), 6)
    return [*errors, *reversed(tail)]


def main(argv: list[str] | None = None) -> int:
    words = list(sys.argv[1:] if argv is None else argv)
    cut = words.index("--") if "--" in words else len(words)
    words, extra = words[:cut], words[cut + 1 :]
    parser = argparse.ArgumentParser(prog="web_run", description=__doc__.splitlines()[0])
    parser.add_argument("kind", choices=SCRIPTS)
    parser.add_argument("--project")
    parser.add_argument("--manager", choices=MANAGERS)
    parser.add_argument("--script")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--report")
    args = parser.parse_args(words)
    try:
        if args.timeout < 1:
            raise ValueError("--timeout is at least 1")
        root = find_root("node", Path.cwd(), args.project)
        manager = setting(args.manager, "web", "manager") or find_manager(root, repo_top(root))
        if manager not in MANAGERS:
            raise ValueError(f"manager under [web] is one of {', '.join(MANAGERS)}")
        script = find_script(root, args.kind, args.script)
        executable = shutil.which(str(manager))
        if executable is None:
            raise ValueError(f"{manager} is not on PATH; install it or pass --manager")
        check_args(executable, extra)
    except (OSError, ValueError) as error:
        print(f"web:{args.kind}: {error}", file=sys.stderr)
        return 2
    separator = ["--"] if manager == "npm" and extra else []
    started = time.monotonic()
    code, output = execute([executable, "run", script, *separator, *extra], root, args.timeout)
    took = f"{time.monotonic() - started:.0f}s"
    if args.report:
        Path(args.report).write_text(output, encoding="utf-8", newline="\n")
    what = f"{manager} run {script}"
    if code:
        emit([f"fail {what}: exit {code} ({took}), full log with --report FILE", *summary(output)])
        return 1
    if args.kind == "test" and NO_TESTS.search(output):
        emit([f"fail {what}: ran no tests ({took})", *summary(output)])
        return 1
    counted = PASSED.findall(output)[-1:] if args.kind == "test" else []
    emit([f"ok {what} ({took})", *(line.strip()[:LINE] for line in counted)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
