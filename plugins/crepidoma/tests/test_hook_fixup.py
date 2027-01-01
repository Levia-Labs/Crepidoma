"""Pushes through the installed pre-push hook, in SHA-1 and SHA-256 repositories."""

from __future__ import annotations

from pathlib import Path

import hook_fixup
import pytest
from hook_repo import branches, checked, commit, git, hook_path, install, isolate, make

pytestmark = pytest.mark.slow
LEGACY = """#!/bin/sh
{ echo "args $*"; cat; } >>"$(git rev-parse --git-common-dir)/legacy.log"
exit ${LEGACY_EXIT:-0}
"""


@pytest.fixture(autouse=True)
def _env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    isolate(tmp_path, monkeypatch)


@pytest.mark.parametrize("fmt", ["sha256", "sha1"])
def test_deleting_a_remote_branch_runs_no_check(tmp_path: Path, fmt: str) -> None:
    work = make(tmp_path, fmt)
    install(work)
    done = git(work, "push", "origin", "--delete", "feature", check=False)
    assert done.returncode == 0, done.stderr[-600:]
    assert branches(work) == {"main"} and checked(work) == []


@pytest.mark.parametrize("fmt", ["sha256", "sha1"])
def test_mixed_push_still_checks_the_update(tmp_path: Path, fmt: str) -> None:
    work = make(tmp_path, fmt)
    install(work)
    commit(work, "bad.txt", "BAD")
    refused = git(work, "push", "origin", ":feature", "main", check=False)
    assert refused.returncode != 0 and "Failed" in refused.stdout + refused.stderr
    assert branches(work) == {"main", "feature"} and checked(work) == ["bad.txt"]
    commit(work, "bad.txt", "fine")
    git(work, "push", "origin", ":feature", "main")
    assert branches(work) == {"main"} and checked(work) == ["bad.txt"]


def test_installing_again_gives_the_same_hook(tmp_path: Path) -> None:
    work = make(tmp_path)
    first = install(work)
    assert hook_fixup.main(["--root", str(work)]) == 0
    assert hook_path(work).read_bytes() == first
    assert install(work) == first
    assert first.count(hook_fixup.BEGIN.encode()) == 1


def test_an_older_block_is_replaced_not_stacked(tmp_path: Path) -> None:
    work = make(tmp_path)
    first = install(work)
    hook = hook_path(work)
    hook.write_bytes(first.replace(b"crepidoma_deleted=", b"crepidoma_deleted=old", 1))
    assert hook_fixup.main(["--root", str(work)]) == 0
    assert hook.read_bytes() == first


@pytest.mark.parametrize("fmt", ["sha256", "sha1"])
def test_legacy_hook_sees_every_line_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fmt: str
) -> None:
    work = make(tmp_path, fmt)
    hook_path(work).write_bytes(LEGACY.encode())
    hook_path(work).chmod(0o755)
    install(work)
    log = work / ".git" / "legacy.log"
    old = git(work, "rev-parse", "main").stdout.strip()
    zero = "0" * len(old)

    git(work, "push", "origin", "--delete", "feature")
    url = str(tmp_path / "remote.git")
    gone = f"(delete) {zero} refs/heads/feature {old}"
    assert log.read_text(encoding="utf-8").splitlines() == [f"args origin {url}", gone]
    assert checked(work) == []

    log.unlink()
    git(work, "push", "origin", "main:feature")
    assert log.read_text(encoding="utf-8").count("args ") == 1
    log.unlink()
    commit(work, "new.txt")
    git(work, "push", "origin", ":feature", "main")
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3 and gone in lines and checked(work) == ["new.txt"]

    monkeypatch.setenv("LEGACY_EXIT", "1")
    git(work, "branch", "-f", "other", "main")
    refused = git(work, "push", "origin", "other", check=False)
    assert refused.returncode != 0
    monkeypatch.setenv("LEGACY_EXIT", "0")
    git(work, "push", "origin", "other")
    monkeypatch.setenv("LEGACY_EXIT", "1")
    assert git(work, "push", "origin", ":other", check=False).returncode != 0
    assert branches(work) == {"main", "other"}


def test_linked_worktree_and_submodule(tmp_path: Path) -> None:
    work = make(tmp_path)
    linked = tmp_path / "linked tree"
    git(work, "worktree", "add", "-q", "-b", "side", str(linked))
    install(linked)
    git(linked, "push", "origin", "--delete", "feature")
    assert branches(work) == {"main"}

    outer = tmp_path / "outer"
    git(tmp_path, "init", "-q", "--object-format=sha256", str(outer))
    git(outer, "submodule", "add", "-q", str(tmp_path / "remote.git"), "sub dir")
    sub = outer / "sub dir"
    git(sub, "push", "-q", "origin", "main:gone")
    install(sub)
    assert hook_path(sub).is_relative_to((outer / ".git" / "modules").resolve())
    git(sub, "push", "origin", "--delete", "gone")
    assert "gone" not in branches(sub)


def test_hooks_path_and_foreign_hooks_are_left_alone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = make(tmp_path)
    assert hook_fixup.main(["--root", str(work)]) == 0
    assert not hook_path(work).exists()
    hook_path(work).write_bytes(b"#!/bin/sh\nexit 0\n")
    assert hook_fixup.main(["--root", str(work)]) == 0
    assert hook_path(work).read_bytes() == b"#!/bin/sh\nexit 0\n"
    first = install(work)
    git(work, "config", "core.hooksPath", str(tmp_path / "own hooks"))
    hook_path(work).write_bytes(first.replace(hook_fixup.BEGIN.encode(), b"# x"))
    capsys.readouterr()
    assert hook_fixup.main(["--root", str(work)]) == 0
    assert "core.hooksPath" in capsys.readouterr().out
    assert hook_fixup.BEGIN.encode() not in hook_path(work).read_bytes()


def test_an_unknown_template_fails_loudly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = make(tmp_path)
    changed = install(work).replace(hook_fixup.BEGIN.encode(), b"# x")
    changed = changed.replace(b"ARGS+=(--hook-dir", b"ARGS+=(--dir")
    hook_path(work).write_bytes(changed)
    assert hook_fixup.main(["--root", str(work)]) == 1
    assert "pre-push hook" in capsys.readouterr().out
    assert hook_path(work).read_bytes() == changed


@pytest.mark.parametrize(
    "path",
    [
        "Taskfile.yml",
        "taskfiles/lint/Taskfile.yml",
        "taskfiles/setup/Taskfile.yml",
        "tools/upgrade.py",
    ],
)
def test_every_install_path_runs_the_fixup(path: str) -> None:
    root = Path(__file__).resolve().parents[3]
    assert "hook_fixup.py" in (root / path).read_text(encoding="utf-8")
