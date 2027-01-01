"""Whether an editor is open on a project, and waiting until it is free. Nothing is ever killed.

Usage:
    unity_procs.py status [--project DIR]
    unity_procs.py wait [--project DIR] [--seconds N] [--interval N]

An editor is open when a Unity process names the project or the project lock is held. `wait`
needs a limit: --seconds or `[unity] wait`. Exit 0 free, 3 open or still open after the wait.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import unity_common as common
import unity_layout as layout

# The process name and executable paths below are Unity's own.
# Editor executables on macOS and Linux; the Hub's own binary is "Unity Hub" and does not match.
Table = dict[int, tuple[int, float, float | None]]
POSIX_EDITOR = re.compile(r"/(?:Editor|MacOS)/Unity(?=\s+-|\s*$)")
WMI_FILTER = "Name='Unity.exe'"


@dataclass(frozen=True)
class State:
    busy: bool
    pid: int | None
    lock: str


def parse_windows(text: str) -> list[tuple[int, str]]:
    """(pid, command line) from PowerShell's CSV or from `wmic /format:csv`."""
    body = text.strip()
    found: list[tuple[int, str]] = []
    if body.startswith('"'):
        for row in csv.DictReader(io.StringIO(body)):
            pid = (row.get("ProcessId") or "").strip()
            if pid.isdigit():
                found.append((int(pid), (row.get("CommandLine") or "").strip()))
        return found
    for line in body.replace("\r", "\n").split("\n"):
        head, comma, pid = line.rpartition(",")
        if comma and pid.strip().isdigit():
            # Node,CommandLine,ProcessId: the command line itself may hold commas.
            found.append((int(pid), head.partition(",")[2].strip()))
    return found


def parse_ps(text: str) -> list[tuple[int, str]]:
    """(pid, command line) of the editors in `ps -axo pid=,command=` output."""
    found = []
    for line in text.splitlines():
        pid, _, command = line.strip().partition(" ")
        if pid.isdigit() and POSIX_EDITOR.search(command):
            found.append((int(pid), command.strip()))
    return found


def editors(host: common.Host) -> list[tuple[int, str]] | None:
    """Running editor processes; None when the system would not say."""
    if host.platform != "win32":
        code, output = host.run(["ps", "-axo", "pid=,command="])
        return parse_ps(output) if code == 0 else None
    wmic = ["wmic", "process", "where", WMI_FILTER, "get", "ProcessId,CommandLine", "/format:csv"]
    code, output = host.run(wmic)
    found = parse_windows(output) if code == 0 else []
    if found:
        return found
    script = (
        f'Get-CimInstance Win32_Process -Filter "{WMI_FILTER}" '
        "| Select ProcessId,CommandLine | ConvertTo-Csv -NoTypeInformation"
    )
    code, output = host.run(["powershell", "-NoProfile", "-Command", script])
    return parse_windows(output) if code == 0 else None


def cpu_seconds(text: str) -> float | None:
    """`ps` processor time, [[days-]hours:]minutes:seconds, as seconds."""
    days, dash, clock = text.rpartition("-")
    try:
        total = 0.0
        for part in clock.split(":"):
            total = total * 60 + float(part)
        return total + (int(days) * 86400 if dash else 0)
    except ValueError:
        return None


def parse_table(text: str, windows: bool) -> Table:
    """{pid: (parent pid, processor seconds, start)} of PowerShell's CSV or of `ps` output.

    The start only compares within one listing, larger meaning later; None when unreadable.
    """
    found = {}
    if windows:
        for row in csv.DictReader(io.StringIO(text.strip())):
            try:
                # Win32_Process counts both times in units of 100 nanoseconds.
                ticks = int(row["KernelModeTime"] or 0) + int(row["UserModeTime"] or 0)
                pid, parent = int(row["ProcessId"]), int(row["ParentProcessId"])
            except (KeyError, TypeError, ValueError):
                continue
            born = (row.get("Started") or "").strip()
            found[pid] = (parent, ticks / 10_000_000, int(born) if born.isdigit() else None)
        return found
    for line in text.splitlines():
        fields = line.split()
        if len(fields) == 4 and fields[0].isdigit() and fields[1].isdigit():
            age, seconds = cpu_seconds(fields[2]), cpu_seconds(fields[3])
            if seconds is not None:
                start = None if age is None else -age
                found[int(fields[0])] = (int(fields[1]), seconds, start)
    return found


def process_table(host: common.Host) -> Table | None:
    """Every process with its parent and times; None when the system would not say."""
    windows = host.platform == "win32"
    if windows:
        script = (
            "Get-CimInstance Win32_Process | Select ProcessId,ParentProcessId,KernelModeTime,"
            "UserModeTime,@{n='Started';e={if($_.CreationDate){$_.CreationDate.ToFileTimeUtc()}}}"
            " | ConvertTo-Csv -NoTypeInformation"
        )
        command = ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]
    else:
        # `etime`, the age of a process, is the one start measure POSIX gives every `ps`.
        command = ["ps", "-axo", "pid=,ppid=,etime=,time="]
    code, output = host.run(command, timeout=60)
    return parse_table(output, windows) or None if code == 0 else None


def descendants(table: Table, root: int) -> list[int]:
    """The pids below root, nearest first.

    A parent id outlives its process and the number is given out again, so a child counts only
    when it started after the process now holding that number. Without both starts it does not.
    """
    children: dict[int, list[int]] = {}
    for pid, (parent, _, _) in table.items():
        children.setdefault(parent, []).append(pid)
    found, queue = {root: None}, [root]
    for parent in queue:
        since = table[parent][2] if parent in table else None
        for child in children.get(parent, []):
            born = table[child][2]
            if child not in found and None not in (since, born) and born >= since:
                found[child] = None
                queue.append(child)
    return list(found)[1:]


def holds_project(command: str, root: str | Path) -> bool:
    """Whether a command line names root, whatever the case and slashes, on a path boundary."""
    want = str(root).replace("\\", "/").lower().rstrip("/")
    have = command.replace("\\", "/").lower()
    return re.search(re.escape(want) + r"(?![\w.-])", have) is not None


def lock_state(lock: Path, host: common.Host) -> str:
    """`none` without a lock file, `held` while an editor keeps it, else `stale`."""
    if not lock.is_file():
        return "none"
    try:
        with host.opener(lock, "r+b") as handle:
            # Windows refuses the open itself; elsewhere only a lock request shows a holder.
            if host.platform != "win32" and sys.platform != "win32":
                import fcntl

                try:
                    fcntl.lockf(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    return "held"
        return "stale"
    except PermissionError:
        return "held"


def inspect(project: Path, host: common.Host) -> State:
    root = project.resolve()
    lock = lock_state(root / layout.LOCK_FILE, host)
    listing = editors(host)
    pid = next((p for p, command in listing or [] if holds_project(command, root)), None)
    # With no process list, a lock file is the only evidence left: treat the project as open.
    unknown = listing is None and lock != "none"
    return State(pid is not None or lock == "held" or unknown, pid, lock)


def wait_free(
    probe: Callable[[], State], seconds: float, interval: float, host: common.Host
) -> tuple[State, float]:
    """Poll until the project is free or `seconds` pass; returns the last state and the time."""
    start = host.clock()
    announced = False
    while True:
        state = probe()
        elapsed = host.clock() - start
        if not state.busy or elapsed >= seconds:
            return state, elapsed
        if not announced:
            print(f"waiting for editor pid={state.pid or 'unknown'}", file=sys.stderr, flush=True)
            announced = True
        host.sleep(min(interval, seconds - elapsed))


def main(argv: list[str] | None = None, host: common.Host | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("status", "wait"))
    parser.add_argument("--project")
    parser.add_argument("--seconds", type=int, help="longest wait, else [unity] wait")
    parser.add_argument("--interval", type=float, default=5, help="seconds between checks")
    args = parser.parse_args(argv)
    host = host or common.Host()

    def body() -> int:
        config = common.load_config()
        project = common.find_project(args.project)
        if args.command == "status":
            state = inspect(project, host)
            pid = f" pid={state.pid}" if state.pid else ""
            left = " (left alone)" if state.lock == "stale" else ""
            print(f"editor={'open' if state.busy else 'free'}{pid} lock={state.lock}{left}")
            return 3 if state.busy else 0
        limit = common.seconds(args.seconds, config, "wait")
        if limit is None:
            raise common.UnityError("wait needs --seconds or [unity] wait")
        state, elapsed = wait_free(
            lambda: inspect(project, host), limit, max(1.0, args.interval), host
        )
        if not state.busy:
            print(f"project free after {elapsed:.0f}s")
            return 0
        print(f"project still held after {elapsed:.0f}s pid={state.pid or 'unknown'}")
        return 3

    return common.entry(body)


if __name__ == "__main__":
    sys.exit(main())
