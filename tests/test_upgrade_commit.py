"""Tests for `upgrade_commit`: real Git in temporary repositories, no network."""

import argparse
import json
import subprocess
from pathlib import Path

import bump_pillars
import model_pins
import pytest
import upgrade
import upgrade_commit

SUB = ".crepidoma"
SETTINGS = model_pins.SETTINGS.as_posix()
FILTERS = ".rtk/filters.toml"
PINS = {"model": "new", "effortLevel": "high", "env": {"CLAUDE_CODE_SUBAGENT_MODEL": "sonnet"}}
BRANCH = "chore/crepidoma-v1.1.0"


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True, encoding="utf-8"
    )
    return done.stdout.strip()


def put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def pillar(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A pillar on `main` at v1.0.0 whose submodule also has v1.1.0, plus editor drift."""
    config = {
        "protocol.file.allow": "always",
        "user.name": "t",
        "user.email": "t@example.com",
        "init.defaultBranch": "main",
        "core.hooksPath": ".git/hooks",
    }
    for i, (key, value) in enumerate(config.items()):
        monkeypatch.setenv(f"GIT_CONFIG_KEY_{i}", key)
        monkeypatch.setenv(f"GIT_CONFIG_VALUE_{i}", value)
    monkeypatch.setenv("GIT_CONFIG_COUNT", str(len(config)))
    release, root = tmp_path / "release", tmp_path / "pillar"
    release.mkdir()
    git(release, "init", "-q")
    put(release / "templates" / "settings.json", json.dumps(PINS))
    for tag in ("v1.0.0", "v1.1.0"):
        put(release / "VERSION", tag)
        git(release, "add", "-A")
        git(release, "commit", "-qm", tag)
        git(release, "tag", tag)
    put(root / SETTINGS, '{"model": "old"}\n')
    put(root / "manifest.json", "{}\n")
    git(root, "init", "-q")
    git(root, "submodule", "add", "-q", str(release), SUB)
    git(root / SUB, "checkout", "-q", "v1.0.0")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "pillar")
    put(root / "manifest.json", '{"drift": 1}\n')
    return root


def move(pillar: Path) -> None:
    """What the earlier steps leave behind."""
    git(pillar / SUB, "checkout", "-q", "v1.1.0")
    model_pins.sync(pillar, model_pins.current_pins(PINS), write=True)


def commit(pillar: Path) -> tuple[bool, str]:
    return upgrade_commit.commit(pillar, SUB, bump_pillars.run_command)


def committed(pillar: Path) -> list[str]:
    return git(pillar, "show", "--name-only", "--format=", "HEAD").splitlines()


def test_default_branch_gets_a_new_branch_with_only_the_upgrade(pillar: Path) -> None:
    move(pillar)
    put(pillar / "staged.txt", "another lane\n")
    git(pillar, "add", "staged.txt")
    ok, line = commit(pillar)
    assert ok, line
    assert git(pillar, "branch", "--show-current") == BRANCH
    assert committed(pillar) == [SETTINGS, SUB]
    assert git(pillar, "log", "-1", "--format=%s") == "chore(deps): bump .crepidoma to v1.1.0"
    assert git(pillar, "diff", "--name-only") == "manifest.json"
    assert git(pillar, "diff", "--cached", "--name-only") == "staged.txt"
    assert BRANCH in line and SETTINGS in line


def test_other_branch_is_kept(pillar: Path) -> None:
    git(pillar, "checkout", "-qb", "feat/mine")
    move(pillar)
    assert commit(pillar)[0]
    assert git(pillar, "branch", "--show-current") == "feat/mine"
    assert committed(pillar) == [SETTINGS, SUB]


def test_new_filters_file_is_committed(pillar: Path) -> None:
    move(pillar)
    put(pillar / FILTERS, "x = 1\n")
    ok, line = commit(pillar)
    assert ok, line
    assert set(committed(pillar)) == {SETTINGS, SUB, FILTERS}


def test_nothing_changed_makes_no_branch(pillar: Path) -> None:
    git(pillar / SUB, "checkout", "-q", "v1.1.0")
    move(pillar)
    git(pillar, "commit", "-qm", "already upgraded", "--", SUB, SETTINGS)
    head = git(pillar, "rev-parse", "HEAD")
    assert commit(pillar) == (True, "commit: nothing")
    assert git(pillar, "branch", "--show-current") == "main"
    assert git(pillar, "rev-parse", "HEAD") == head


def test_pins_the_release_did_not_write_are_written(pillar: Path) -> None:
    git(pillar / SUB, "checkout", "-q", "v1.1.0")
    assert commit(pillar)[0]
    data = json.loads(git(pillar, "show", f"HEAD:{SETTINGS}"))
    assert model_pins.current_pins(data) == model_pins.current_pins(PINS)


def test_failing_hook_stops_the_commit(pillar: Path) -> None:
    hook = pillar / ".git" / "hooks" / "pre-commit"
    put(hook, "#!/bin/sh\necho 'lint failed: nope'\nexit 1\n")
    hook.chmod(0o755)
    move(pillar)
    head = git(pillar, "rev-parse", "HEAD")
    ok, line = commit(pillar)
    assert not ok
    assert "nope" in line
    assert git(pillar, "rev-parse", "HEAD") == head


def test_existing_branch_is_reported(pillar: Path) -> None:
    git(pillar, "branch", BRANCH)
    move(pillar)
    ok, line = commit(pillar)
    assert not ok and BRANCH in line
    assert git(pillar, "branch", "--show-current") == "main"


def test_untagged_submodule_is_not_committed(pillar: Path) -> None:
    move(pillar)
    git(pillar / SUB, "commit", "-q", "--allow-empty", "-m", "untagged")
    ok, line = commit(pillar)
    assert not ok and "vX.Y.Z" in line


def test_broken_settings_are_not_committed(pillar: Path) -> None:
    move(pillar)
    put(pillar / SETTINGS, "{")
    ok, line = commit(pillar)
    assert not ok and "not valid JSON" in line


def refusal(pillar: Path, submodule: str = SUB) -> str | None:
    return upgrade_commit.refusal(pillar, submodule, bump_pillars.run_command)


def test_drift_outside_the_upgrade_is_no_refusal(pillar: Path) -> None:
    assert refusal(pillar) is None
    git(pillar / SUB, "checkout", "-q", "v1.1.0")
    assert refusal(pillar) is None


@pytest.mark.parametrize("name", [SETTINGS, FILTERS])
def test_own_edits_in_an_upgrade_file_are_refused(pillar: Path, name: str) -> None:
    put(pillar / name, '{"mine": 1}\n')
    why = refusal(pillar)
    assert why and name in why


def test_detached_head_and_missing_submodule_are_refused(pillar: Path) -> None:
    assert "submodule" in (refusal(pillar, "elsewhere") or "")
    git(pillar, "checkout", "-q", "--detach")
    assert "detached" in (refusal(pillar) or "")


def fake_steps(monkeypatch: pytest.MonkeyPatch, ok: bool = True, code: int = 0) -> list[str]:
    """Replace every step with a recorder, so only the order and the exit code are real."""
    seen: list[str] = []

    def submodule(pillar: Path, *_: object) -> tuple[bool, str]:
        seen.append("submodule")
        if ok:
            move(pillar)
        return ok, "submodule: fake"

    def rest(*_: object) -> int:
        seen.append("rest")
        return code

    monkeypatch.setattr(upgrade, "step_submodule", submodule)
    monkeypatch.setattr(upgrade, "remaining", rest)
    return seen


def test_option_commits_even_while_a_tool_is_missing(
    pillar: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_steps(monkeypatch, code=1)
    assert upgrade.main([str(pillar), "--commit"]) == 1
    assert committed(pillar) == [SETTINGS, SUB]


def test_without_the_option_nothing_is_committed(
    pillar: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_steps(monkeypatch)
    head = git(pillar, "rev-parse", "HEAD")
    assert upgrade.main([str(pillar)]) == 0
    assert git(pillar, "rev-parse", "HEAD") == head


def test_refusal_comes_before_any_step(pillar: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen = fake_steps(monkeypatch)
    put(pillar / SETTINGS, '{"mine": 1}\n')
    assert upgrade.main([str(pillar), "--commit"]) == 1
    assert seen == []


def test_failed_pin_stops_before_the_settings_are_written(
    pillar: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else the next run would refuse the settings this one left behind."""
    seen = fake_steps(monkeypatch, ok=False)
    head = git(pillar, "rev-parse", "HEAD")
    assert upgrade.main([str(pillar), "--commit"]) == 1
    assert seen == ["submodule"]
    assert git(pillar, "rev-parse", "HEAD") == head


def test_failed_commit_can_be_rerun(pillar: Path) -> None:
    hook = pillar / ".git" / "hooks" / "pre-commit"
    put(hook, "#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    move(pillar)
    put(pillar / FILTERS, "x = 1\n")
    assert not commit(pillar)[0]
    assert git(pillar, "diff", "--cached", "--name-only") == ""
    hook.unlink()
    assert refusal(pillar) is None
    assert commit(pillar)[0]
    assert set(committed(pillar)) == {SETTINGS, SUB, FILTERS}


def test_template_without_a_pin_writes_no_empty_one(pillar: Path) -> None:
    put(pillar / SUB / "templates" / "settings.json", '{"model": "new"}')
    before = (pillar / SETTINGS).read_bytes()
    upgrade_commit.sync_pins(pillar, SUB)
    assert (pillar / SETTINGS).read_bytes() == before


def test_master_is_a_default_branch_without_a_remote(pillar: Path) -> None:
    git(pillar, "branch", "-m", "master")
    move(pillar)
    assert commit(pillar)[0]
    assert git(pillar, "branch", "--show-current") == BRANCH


def test_older_release_is_not_given_the_option(
    pillar: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pinned release may predate --commit, so the calling release commits."""
    calls: list[list[str]] = []

    def run(args: list[str], cwd: Path) -> tuple[int, str]:
        calls.append(args)
        return 0, ""

    args = argparse.Namespace(submodule=SUB, no_plugin=False, everywhere=False, commit=True)
    upgrade.hand_over(pillar / "upgrade.py", args, pillar, run)
    assert calls and "--commit" not in calls[0]


def test_never_pushes(pillar: Path) -> None:
    calls: list[list[str]] = []

    def run(args: list[str], cwd: Path) -> tuple[int, str]:
        calls.append(args)
        return bump_pillars.run_command(args, cwd)

    move(pillar)
    assert upgrade_commit.commit(pillar, SUB, run)[0]
    flat = [word for args in calls for word in args]
    assert "push" not in flat and "--no-verify" not in flat and "-A" not in flat
