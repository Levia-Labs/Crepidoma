"""Run the editor under a limit: a timeout, or a stall watchdog that sees neither log growth
nor processor time.

Usage:
    imported by unity_run.py; it has no command line of its own.

The limit comes from --stall or `[unity] stall`. A stalled or overdue run ends the process tree
this tool started, and nothing else.
"""

from __future__ import annotations

import contextlib
import subprocess
import sys
from collections import deque
from pathlib import Path

import unity_common as common
import unity_procs

STALLED = 4
POLL_SECONDS = 5
# The tree is busy when it used this share of the limit as processor time: an editor waiting on a
# dialog or a dead lock uses less, an import or a compile uses whole cores.
BUSY_SHARE = 0.02
LAST_LINES = 5
TAIL_BYTES = 8192


def size_of(log: Path) -> int:
    return log.stat().st_size if log.is_file() else -1


def last_lines(log: Path) -> list[str]:
    if not log.is_file():
        return ["no log was written"]
    with log.open("rb") as handle:
        handle.seek(max(0, log.stat().st_size - TAIL_BYTES))
        text = handle.read().decode("utf-8", errors="replace")
    lines = (line.strip() for line in text.splitlines())
    return list(deque((f"last: {line[:150]}" for line in lines if line), LAST_LINES))


def end(host: common.Host, proc) -> None:
    """End the started process and its children; a finished process is left alone.

    Each pid is ended by itself: a tree kill by the system would trust a reused parent id.
    """
    if proc.poll() is not None:
        return
    # Listed before the parent dies, which may hand its children to another parent.
    table = unity_procs.process_table(host)
    if table is None:
        print("watchdog: no process list, so only the editor itself is ended", file=sys.stderr)
    children = unity_procs.descendants(table or {}, proc.pid)
    proc.kill()
    for pid in children:
        with contextlib.suppress(OSError):
            host.kill(pid)
    proc.wait(timeout=30)


def watch(host: common.Host, proc, log: Path, stall: int | None, timeout: int | None) -> int:
    """The process's exit code, STALLED or TIMED_OUT."""
    poll = POLL_SECONDS if stall is None else max(1.0, min(POLL_SECONDS, stall / 10))
    started = moved = host.clock()
    size = size_of(log)
    used: dict[int, float] = {}
    spent = 0.0
    warned = False
    while True:
        left = poll if timeout is None else started + timeout - host.clock()
        try:
            return proc.wait(timeout=max(0.1, min(poll, left)))
        except subprocess.TimeoutExpired:
            pass
        now = host.clock()
        if timeout is not None and now - started >= timeout:
            return common.TIMED_OUT
        if stall is None:
            continue
        table = unity_procs.process_table(host) or {}
        # Without the editor's own start its children cannot be told, so nothing is judged.
        known = proc.pid in table and table[proc.pid][2] is not None
        tree = [proc.pid, *unity_procs.descendants(table, proc.pid)] if known else []
        times = {pid: table[pid][1] for pid in tree}
        spent += sum(max(0.0, value - used.get(pid, 0.0)) for pid, value in times.items())
        used.update(times)
        grown = size_of(log)
        if not times and not warned:
            print("watchdog: no process times, so a stall cannot be told", file=sys.stderr)
            warned = True
        if grown != size or not times or spent >= stall * BUSY_SHARE:
            size, spent, moved = grown, 0.0, now
        elif now - moved >= stall:
            return STALLED


def launch(
    host: common.Host, command: list[str], log: Path, stall: int | None, timeout: int | None
) -> int:
    """The editor's exit code; UnityError (exit STALLED) with the last log lines when it stalled."""
    proc = host.spawn(command)
    try:
        code = watch(host, proc, log, stall, timeout)
    finally:
        end(host, proc)
    if code == STALLED:
        head = (
            f"stalled after={stall}s pid={proc.pid}: no log growth and no processor time; "
            f"ended the editor this run started, log={log}"
        )
        raise common.UnityError("\n".join([head, *last_lines(log)]), STALLED)
    return code
