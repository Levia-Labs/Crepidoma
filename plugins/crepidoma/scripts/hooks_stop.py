"""Quality gates: PostToolUse marks a gate dirty, Stop runs the dirty gates' tasks.

Usage (the detached graph refresh Stop starts; not a hook event):
  python hooks_stop.py refresh-graph
"""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import hooks_green
import rtk_route
from hooks_budget import CEILING, span, usage_reading
from hooks_common import ROOT, STATE, Gate, opted_in, tool_input

WATCHED_SUFFIXES = (
    ".yml",
    ".yaml",
    ".py",
    ".md",
    ".sh",
    ".toml",
    ".html",
    ".js",
    ".css",
    ".ts",
    ".tsx",
)
SKIP = ("graphify-out/", ".claude/skills/")
GATES = (Gate(STATE / "claude-dirty", "", WATCHED_SUFFIXES, ("validate:quick",), (), SKIP),)
# A project without the quick task falls back to its full gate in the same Stop run.
FALLBACK = {"validate:quick": "validate"}

PROGRESS = rtk_route.NOISE
TAIL_LINES = 40
HINT_LINES = 10
# Only the last lines of a failed run decide whether the gate could not run at all: a real
# failure can quote a skip phrase earlier, in a test's captured output.
SKIP_TAIL = 3


# Reasons a gate could not run. None is a lint failure, and blocking on one walls the agent
# in behind something no edit can fix.
DID_NOT_RUN = (
    "not on PATH",
    "command not found",
    "precondition not met",
    "executable file not found",
    "Failed to spawn",
    "No module named pytest",
    "No module named 'hypothesis'",
    "does not exist",  # task: Task "validate" does not exist
    "No Taskfile found",
)
# A gate that found its tool held by another run (the Unity CLI refusing a second editor on one
# project). The turn ends at once and the marker stays: waiting walls the turn in for minutes.
BUSY = ("already open in a running Editor",)
# A turn-end gate never queues behind a busy editor; pillars' editor wrappers read UNITY_WAIT.
GATE_ENV = {"UNITY_WAIT": "0"}

# A graph refresh re-extracts every code file, minutes on a large repo: it runs detached and the
# turn never waits for it. The lock keeps two refreshes from writing the graph at once; a refresh
# that died leaves it behind, so an older lock no longer counts.
GRAPH_COMMAND = ("graphify", "update", ".", "--force")
GRAPH_LOCK = STATE / "graph-refresh.lock"
GRAPH_LOCK_STALE_SECONDS = 3600


def relative(path: str) -> str:
    text = path.replace("\\", "/")
    root = ROOT.as_posix().lower()
    index = text.lower().find(root)
    if index >= 0:
        text = text[index + len(root) :]
    return text.lstrip("/")


def in_scope(path: str, gate: Gate | None = None) -> bool:
    gate = gate or GATES[0]
    text = relative(path)
    if not text.endswith(gate.suffixes) or gate.watched not in text:
        return False
    return not any(skip in text for skip in gate.skip)


def post_tool_use(event: dict) -> int:
    path = str(tool_input(event).get("file_path") or "")
    if not path or not opted_in():
        return 0
    for gate in GATES:
        if in_scope(path, gate):
            gate.marker.parent.mkdir(parents=True, exist_ok=True)
            gate.marker.touch()
    return 0


def run(*command: str) -> subprocess.CompletedProcess:
    command = rtk_route.wrap(command, ROOT)  # rtk filters project gates; which() needs no shell
    executable = shutil.which(command[0])
    missing = subprocess.CompletedProcess(
        command, 127, "", f"{command[0]}: executable file not found"
    )
    if executable is None:
        return missing
    try:
        return subprocess.run(
            [executable, *command[1:]],
            cwd=ROOT,
            env={**os.environ, **GATE_ENV},
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            check=False,
        )
    except FileNotFoundError:
        return missing


def tail_text(output: str) -> str:
    tail = [line for line in output.splitlines() if line.strip()][-SKIP_TAIL:]
    # A pytest FAILED/ERROR/"E   " line quotes the assertion: a real failure, never a skip.
    return "\n".join(
        line for line in tail if not line.lstrip().startswith(("FAILED", "ERROR", "E "))
    )


def skip_reason(output: str) -> str | None:
    text = tail_text(output)
    return next((reason for reason in DID_NOT_RUN if reason in text), None)


def busy_reason(output: str) -> str | None:
    text = tail_text(output)
    return next((reason for reason in BUSY if reason in text), None)


def spawn(*command: str) -> bool:
    """Start a command detached from the hook, output discarded; False when it is not installed."""
    executable = shutil.which(command[0])
    if executable is None:
        return False
    windows = os.name == "nt"
    # A hidden console, not DETACHED_PROCESS: with no console at all, every console program
    # the job starts (venv launcher, graphify) opened its own visible window.
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if windows else 0
    subprocess.Popen(
        [executable, *command[1:]],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        start_new_session=not windows,
    )
    return True


def graph_locked(now: float | None = None) -> bool:
    try:
        age = (time.time() if now is None else now) - GRAPH_LOCK.stat().st_mtime
    except OSError:
        return False
    return age < GRAPH_LOCK_STALE_SECONDS


def refresh_graph_detached() -> bool:
    """Start the graph refresh in the background unless one is running; True when one started."""
    if graph_locked():
        return False
    return spawn(sys.executable, str(Path(__file__).resolve()), "refresh-graph")


def refresh_graph() -> int:
    """The detached refresh itself: AST-only, no API cost; a missing binary is not an error."""
    if graph_locked():
        return 0
    GRAPH_LOCK.parent.mkdir(parents=True, exist_ok=True)
    GRAPH_LOCK.write_text(str(os.getpid()), encoding="utf-8")
    try:
        with contextlib.suppress(OSError):
            run(*GRAPH_COMMAND)
    finally:
        GRAPH_LOCK.unlink(missing_ok=True)
    return 0


def failure(task: str, result: subprocess.CompletedProcess, hints: tuple[str, ...] = ()) -> str:
    lines = [
        line
        for line in (result.stdout + result.stderr).strip().splitlines()
        if line.strip() and not PROGRESS.match(line)
    ]
    findings = [line for line in lines if any(hint in line for hint in hints)][:HINT_LINES]
    return f"task {task} failed. Fix it before ending the turn:\n" + "\n".join(
        findings or lines[-TAIL_LINES:]
    )


def run_task(task: str) -> tuple[str, subprocess.CompletedProcess]:
    """Run a task; one the project does not define runs its fallback instead."""
    result = run("task", task)
    fallback = FALLBACK.get(task)
    # Matched on the task name: a pytest or pre-commit "does not exist" is a real failure.
    missing = f'Task "{task}" does not exist' in tail_text(result.stdout + result.stderr)
    if result.returncode and fallback and missing:
        return fallback, run("task", fallback)
    return task, result


def stop(event: dict, tasks: tuple[str, ...] = ()) -> int:
    # A blocked stop re-enters this hook once the agent replies. Without this the pair loops.
    if event.get("stop_hook_active") or not opted_in():
        return 0
    # A pillar with its own compile gate switches this one off via .claude/settings.json env.
    if os.environ.get("CREPIDOMA_STOP_GATE") == "off":
        return 0
    dirty = [gate._replace(tasks=tasks or gate.tasks) for gate in GATES if gate.marker.exists()]
    if not dirty:
        return 0

    fingerprint = hooks_green.tree_fingerprint()
    for gate in dirty:
        if hooks_green.is_green(fingerprint):  # this tree already passed: nothing to rerun
            gate.marker.unlink(missing_ok=True)
            continue
        for planned in gate.tasks:
            task, result = run_task(planned)
            if result.returncode == 0:
                continue
            busy = busy_reason(result.stdout + result.stderr)
            if busy is not None:
                message = (
                    f"Deferred task {task} - its tool is busy ({busy}). The marker stays set, so "
                    "validation happens on the next turn."
                )
                print(json.dumps({"systemMessage": message}))
                return 0
            reason = skip_reason(result.stdout + result.stderr)
            if reason is not None:
                message = (
                    f"Skipped task {task} - it could not run ({reason}). Install the "
                    "project's tools. The marker stays set, so validation happens on the "
                    "next turn that can run it."
                )
                print(json.dumps({"systemMessage": message}))
                return 0
            print(json.dumps({"decision": "block", "reason": failure(task, result, gate.hints)}))
            return 0
        gate.marker.unlink(missing_ok=True)
        # A custom task set may check less than the default gate, so only the default marks green.
        if not tasks:
            hooks_green.record(fingerprint)

    with contextlib.suppress(OSError):
        refresh_graph_detached()

    # Said rather than blocking: the ceiling stops new work, never a finishing turn.
    reading = usage_reading()
    if reading.get("over_ceiling"):
        print(
            f"Usage is at the {CEILING:g}% ceiling. Resume in "
            f"{span(reading.get('wait_seconds', 0))} with `task claude:resume`.",
            file=sys.stderr,
        )
    return 0


# The detached child refresh_graph_detached starts; never a hook event, so it takes no payload.
if __name__ == "__main__" and sys.argv[1:] == ["refresh-graph"]:
    sys.exit(refresh_graph())
