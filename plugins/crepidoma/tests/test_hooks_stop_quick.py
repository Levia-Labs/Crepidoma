"""Stop skips a tree that already passed, runs the quick gate and falls back to the full one."""

import subprocess

import hooks
import hooks_green
import hooks_stop
import pytest
from hooks_patch import patch_shared

REAL_FINGERPRINT = hooks_green.tree_fingerprint  # the root conftest stubs the module attribute


@pytest.fixture
def dirty(monkeypatch, tmp_path):
    marker = tmp_path / "dirty"
    marker.touch()
    gate = hooks.Gate(marker, "", (".py",), ("validate:quick",), (), ())
    monkeypatch.setattr(hooks_stop, "GATES", (gate,))
    monkeypatch.setattr(hooks_stop, "GRAPH_LOCK", tmp_path / "graph.lock")
    monkeypatch.setattr(hooks_green, "GREEN", tmp_path / "green-tree")
    patch_shared(monkeypatch, "opted_in", lambda: True)
    patch_shared(monkeypatch, "usage_reading", dict)
    return marker


def fake_run(monkeypatch, results):
    """results maps a task name to (returncode, stderr); every call is recorded."""
    ran = []

    def run(*command):
        ran.append(command[-1])
        code, stderr = results.get(command[-1], (0, ""))
        return subprocess.CompletedProcess(command, code, "", stderr)

    monkeypatch.setattr(hooks_stop, "run", run)
    return ran


def fingerprint(monkeypatch, value):
    monkeypatch.setattr(hooks_green, "tree_fingerprint", lambda: value)


def test_a_tree_that_already_passed_skips_the_tasks_and_clears_the_marker(monkeypatch, dirty):
    fingerprint(monkeypatch, "abc")
    hooks_green.GREEN.write_text("abc", encoding="utf-8")
    ran = fake_run(monkeypatch, {})
    assert hooks.stop({}) == 0
    assert ran == []
    assert not dirty.exists()


def test_a_changed_tree_runs_the_tasks_and_records_it_after_a_pass(monkeypatch, dirty):
    fingerprint(monkeypatch, "new")
    hooks_green.GREEN.write_text("old", encoding="utf-8")
    ran = fake_run(monkeypatch, {})
    hooks.stop({})
    assert ran == ["validate:quick"]
    assert hooks_green.GREEN.read_text(encoding="utf-8") == "new"
    assert not dirty.exists()


def test_a_failing_gate_records_nothing(monkeypatch, dirty, capsys):
    fingerprint(monkeypatch, "new")
    fake_run(monkeypatch, {"validate:quick": (1, "lint failed")})
    hooks.stop({})
    assert '"block"' in capsys.readouterr().out
    assert not hooks_green.GREEN.exists()
    assert dirty.exists()


def test_a_tree_outside_git_always_runs_and_records_nothing(monkeypatch, dirty):
    fingerprint(monkeypatch, None)
    ran = fake_run(monkeypatch, {})
    hooks.stop({})
    assert ran == ["validate:quick"]
    assert not hooks_green.GREEN.exists()


def test_a_project_without_the_quick_task_runs_the_full_gate_in_the_same_stop(monkeypatch, dirty):
    fingerprint(monkeypatch, "new")
    missing = 'task: Task "validate:quick" does not exist'
    ran = fake_run(monkeypatch, {"validate:quick": (200, missing)})
    hooks.stop({})
    assert ran == ["validate:quick", "validate"]
    assert hooks_green.GREEN.read_text(encoding="utf-8") == "new"
    assert not dirty.exists()


def test_a_passing_custom_task_set_does_not_record_the_tree_green(monkeypatch, dirty):
    fingerprint(monkeypatch, "new")
    ran = fake_run(monkeypatch, {})
    hooks.stop({}, tasks=("lint",))
    assert ran == ["lint"]
    assert not hooks_green.GREEN.exists()
    assert not dirty.exists()


def test_a_quick_failure_mentioning_a_missing_file_does_not_fall_back(monkeypatch, dirty, capsys):
    fingerprint(monkeypatch, "new")
    ran = fake_run(monkeypatch, {"validate:quick": (1, "ERROR: file or directory does not exist")})
    hooks.stop({})
    assert ran == ["validate:quick"]
    assert "task validate:quick failed" in capsys.readouterr().out


def test_a_failing_fallback_blocks_naming_the_full_gate(monkeypatch, dirty, capsys):
    fingerprint(monkeypatch, "new")
    missing = 'task: Task "validate:quick" does not exist'
    fake_run(monkeypatch, {"validate:quick": (200, missing), "validate": (1, "tests failed")})
    hooks.stop({})
    assert "task validate failed" in capsys.readouterr().out
    assert not hooks_green.GREEN.exists()


def test_the_default_gate_runs_the_quick_task_first():
    assert hooks_stop.GATES[0].tasks == ("validate:quick",)
    assert hooks_stop.FALLBACK == {"validate:quick": "validate"}


@pytest.fixture
def git_calls(monkeypatch, tmp_path):
    """Replace git: records (args, GIT_INDEX_FILE) and answers like a repository would."""
    calls = []
    state = tmp_path / "state"
    monkeypatch.setattr(hooks_green, "STATE", state)
    monkeypatch.setattr(hooks_green, "ROOT", tmp_path)
    monkeypatch.setattr(hooks_green.shutil, "which", lambda name: name)

    def run(command, **kwargs):
        args = tuple(command[1:])
        calls.append((args, kwargs["env"].get("GIT_INDEX_FILE")))
        answers = {"rev-parse": "true", "write-tree": "f00dfeed"}
        return subprocess.CompletedProcess(command, 0, answers.get(args[0], "") + "\n", "")

    monkeypatch.setattr(hooks_green.subprocess, "run", run)
    return calls, state


def test_the_fingerprint_is_the_tree_of_a_temporary_index_in_the_state_dir(git_calls):
    calls, state = git_calls
    assert REAL_FINGERPRINT() == "f00dfeed"
    verbs = [args[0] for args, _ in calls]
    assert verbs == ["rev-parse", "read-tree", "add", "write-tree"]
    assert ("add", "-A") in [args for args, _ in calls]
    assert {index for _, index in calls} == {str(state / hooks_green.INDEX_NAME)}
    assert not (state / hooks_green.INDEX_NAME).exists()


def test_the_state_dir_is_never_inside_the_hashed_tree(tmp_path):
    # The state dir is `.git` (git never tracks it) or a directory under the user's cache.
    import hooks_common

    root = tmp_path / "proj"
    (root / ".git").mkdir(parents=True)
    assert hooks_common.state_dir(root) == root / ".git"
    assert hooks_common.state_dir(tmp_path / "plain") not in (tmp_path / "plain").parents


def test_outside_git_there_is_no_fingerprint(monkeypatch, git_calls):
    monkeypatch.setattr(
        hooks_green.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 128, "", "not a repo"),
    )
    assert REAL_FINGERPRINT() is None


def test_a_missing_git_gives_no_fingerprint(monkeypatch, git_calls):
    monkeypatch.setattr(hooks_green.shutil, "which", lambda name: None)
    assert REAL_FINGERPRINT() is None


def test_the_green_subcommand_records_the_current_fingerprint(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(hooks_green, "GREEN", tmp_path / "green-tree")
    fingerprint(monkeypatch, "cafe")
    assert hooks.main(["green"]) == 0
    assert hooks_green.GREEN.read_text(encoding="utf-8") == "cafe"


def test_the_green_subcommand_outside_git_records_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(hooks_green, "GREEN", tmp_path / "green-tree")
    fingerprint(monkeypatch, None)
    assert hooks.main(["green"]) == 0
    assert not hooks_green.GREEN.exists()
