"""Stop never waits: a busy editor defers the gate, the graph refreshes detached."""

import json
import os
import subprocess
import time

import hooks
import hooks_stop
import pytest
from hooks_patch import patch_shared

# Taken at import: the autouse `spawned` fixture replaces hooks_stop.spawn in every test.
REAL_SPAWN = hooks_stop.spawn

BUSY_LINE = "Project X is already open in a running Editor (PID 4242). Close it and run it again."


@pytest.fixture
def dirty(monkeypatch, tmp_path):
    marker = tmp_path / "dirty"
    marker.touch()
    gate = hooks.Gate(marker, "", (".py",), ("check",), (), ())
    monkeypatch.setattr(hooks_stop, "GATES", (gate,))
    monkeypatch.setattr(hooks_stop, "GRAPH_LOCK", tmp_path / "graph.lock")
    patch_shared(monkeypatch, "opted_in", lambda: True)
    patch_shared(monkeypatch, "usage_reading", dict)
    return marker


def gate_result(monkeypatch, returncode, stderr=""):
    ran = []

    def run(*command):
        ran.append(command)
        return subprocess.CompletedProcess(command, returncode, "", stderr)

    monkeypatch.setattr(hooks_stop, "run", run)
    return ran


def test_a_busy_editor_defers_the_gate_and_keeps_the_marker(monkeypatch, dirty, capsys):
    gate_result(monkeypatch, 6, f"{BUSY_LINE}\nEditor run failed with exit code 6\ntask: Failed")
    assert hooks.stop({}) == 0
    result = json.loads(capsys.readouterr().out)
    assert "decision" not in result
    assert "Deferred task check" in result["systemMessage"]
    assert dirty.exists()


def test_a_busy_line_quoted_earlier_in_a_real_failure_still_blocks(monkeypatch, dirty, capsys):
    gate_result(monkeypatch, 1, f"{BUSY_LINE}\nerror CS0103: x\nCompile errors\ntask: Failed")
    hooks.stop({})
    assert json.loads(capsys.readouterr().out)["decision"] == "block"


def test_gates_run_without_waiting_on_a_busy_editor(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(kwargs["env"])
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(hooks_stop.shutil, "which", lambda name: name)
    monkeypatch.setattr(hooks_stop.subprocess, "run", fake_run)
    hooks_stop.run("task", "validate")
    assert seen["UNITY_WAIT"] == "0"
    assert seen.get("PATH") == os.environ.get("PATH")


@pytest.mark.skipif(os.name != "nt", reason="console flags exist only on Windows")
def test_the_background_job_gets_a_hidden_console_not_none(monkeypatch):
    # A detached job has no console, so every console program it starts (the venv
    # launcher, graphify) opens a visible window; a hidden console is shared instead.
    seen = {}

    def fake_popen(command, **kwargs):
        seen["flags"] = kwargs["creationflags"]

    monkeypatch.setattr(hooks_stop.shutil, "which", lambda name: name)
    monkeypatch.setattr(hooks_stop.subprocess, "Popen", fake_popen)
    assert REAL_SPAWN("graphify", "update", ".")
    assert seen["flags"] & subprocess.CREATE_NO_WINDOW
    assert not seen["flags"] & subprocess.DETACHED_PROCESS


def test_passing_gates_start_the_graph_refresh_without_waiting(monkeypatch, dirty, spawned):
    ran = gate_result(monkeypatch, 0)
    assert hooks.stop({}) == 0
    assert ran == [("task", "check")]
    assert spawned[-1][-1] == "refresh-graph"


def test_a_running_refresh_is_not_started_twice(monkeypatch, dirty, spawned):
    gate_result(monkeypatch, 0)
    hooks_stop.GRAPH_LOCK.write_text("1", encoding="utf-8")
    hooks.stop({})
    assert spawned == []


def test_a_lock_left_by_a_dead_refresh_goes_stale(dirty):
    hooks_stop.GRAPH_LOCK.write_text("1", encoding="utf-8")
    later = time.time() + hooks_stop.GRAPH_LOCK_STALE_SECONDS + 1
    assert hooks_stop.graph_locked()
    assert not hooks_stop.graph_locked(now=later)


def test_the_refresh_runs_the_graph_update_under_the_lock_and_frees_it(monkeypatch, dirty):
    held = []
    monkeypatch.setattr(
        hooks_stop,
        "run",
        lambda *command: (
            held.append((command, hooks_stop.GRAPH_LOCK.exists()))
            or subprocess.CompletedProcess(command, 0, "", "")
        ),
    )
    assert hooks_stop.refresh_graph() == 0
    assert held == [(hooks_stop.GRAPH_COMMAND, True)]
    assert not hooks_stop.GRAPH_LOCK.exists()
