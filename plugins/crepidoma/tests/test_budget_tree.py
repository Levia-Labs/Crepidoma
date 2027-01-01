"""A timed out claude leaves nothing of what it started behind, and nothing else is touched."""

import os
import subprocess
import sys
import time
from pathlib import Path

import budget_claude
import budget_tree
import pytest

SLEEPER = "import os, sys, time\nopen(sys.argv[1], 'w').write(str(os.getpid()))\ntime.sleep(60)\n"


def alive(pid: int) -> bool:
    if sys.platform == "win32":
        return budget_tree.running(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    stat = Path(f"/proc/{pid}/stat")
    return (
        not stat.exists() or stat.read_text(encoding="utf-8").rpartition(")")[2].split()[0] != "Z"
    )


def launcher(tmp_path: Path, pid_file: Path) -> Path:
    """A `claude` that is a script starting a child which never ends: as the npm shim does."""
    sleeper = tmp_path / "sleeper.py"
    sleeper.write_text(SLEEPER, encoding="utf-8")
    run = f'"{sys.executable}" "{sleeper}" "{pid_file}"'
    if sys.platform == "win32":
        script = tmp_path / "claude.cmd"
        script.write_text(f"@echo off\n{run}\n", encoding="utf-8")
    else:
        script = tmp_path / "claude"
        script.write_text(f"#!/bin/sh\n{run}\n", encoding="utf-8")
        script.chmod(0o755)
    return script


def test_timeout_ends_the_whole_tree_and_nothing_else(monkeypatch, tmp_path):
    monkeypatch.delenv(budget_claude.GUARD, raising=False)
    bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    pid_file = tmp_path / "pid"
    script = launcher(tmp_path, pid_file)
    try:
        started = time.monotonic()
        text, reason = budget_claude.ask(5, which=lambda name: str(script))
        assert text is None and "did not answer" in reason
        assert time.monotonic() - started < 20
        child = int(pid_file.read_text(encoding="utf-8"))
        for _ in range(50):
            if not alive(child):
                break
            time.sleep(0.1)
        assert not alive(child)
        assert bystander.poll() is None
    finally:
        bystander.kill()
        bystander.wait()


def test_a_finished_run_returns_its_output(tmp_path):
    with (tmp_path / "out").open("w+b") as out:
        done = budget_tree.run([sys.executable, "-c", "print('done')"], timeout=30, stdout=out)
        out.seek(0)
        assert done.returncode == 0 and out.read().strip() == b"done"


@pytest.mark.parametrize(
    ("table", "born", "expected"),
    [
        # Child and grandchild; an unrelated process; one older than the reused parent id.
        ([(2, 1), (3, 2), (9, 8), (4, 1)], {1: 10, 2: 11, 3: 12, 4: 5, 9: 20}, {1, 2, 3}),
        # A start time that cannot be read is left alone, with everything under it.
        ([(2, 1), (3, 2)], {1: 10, 3: 12}, {1}),
        ([(1, 2), (2, 1)], {1: 10, 2: 10}, {1, 2}),
    ],
)
def test_tree_is_by_parent_and_start_time(table, born, expected):
    assert budget_tree.descendants(1, table, born.get) == expected
