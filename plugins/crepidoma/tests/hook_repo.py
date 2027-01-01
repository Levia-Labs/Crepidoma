"""Throwaway repo with a bare remote and a really installed pre-push hook, for the hook tests."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import hook_fixup
import pytest

CHECK = """import pathlib, sys
with open(pathlib.Path(__file__).parent.parent / "checks.log", "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
sys.exit(any("BAD" in pathlib.Path(n).read_text(encoding="utf-8") for n in sys.argv[1:]))
"""


def isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the user's git config and pre-commit cache out of the run."""
    (tmp_path / "gitconfig").write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("PRE_COMMIT_HOME", str(tmp_path / "cache"))


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    assert not check or done.returncode == 0, done.stdout + done.stderr
    return done


def commit(repo: Path, name: str, text: str = "ok") -> None:
    (repo / name).write_text(text, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "commit", "-qm", name, "--allow-empty")


def install(repo: Path) -> bytes:
    """What every install path does; returns the hook it leaves."""
    command = [sys.executable, "-m", "pre_commit", "install", "--hook-type", "pre-push"]
    subprocess.run(command, cwd=repo, check=True, capture_output=True)
    assert hook_fixup.main(["--root", str(repo)]) == 0
    return hook_path(repo).read_bytes()


def hook_path(repo: Path) -> Path:
    common = git(repo, "rev-parse", "--git-common-dir").stdout.strip()
    return (repo / common / "hooks" / "pre-push").resolve()


def make(tmp_path: Path, fmt: str = "sha256") -> Path:
    """`work tree/` pushed to `remote.git` with branches main and feature."""
    work, remote = tmp_path / "work tree", tmp_path / "remote.git"
    done = git(tmp_path, "init", "-q", f"--object-format={fmt}", str(work), check=False)
    if done.returncode:
        pytest.skip(f"this git cannot create {fmt} repositories: {done.stderr.strip()[:80]}")
    git(tmp_path, "init", "-q", "--bare", "-b", "main", f"--object-format={fmt}", str(remote))
    for key, value in (("user.name", "t"), ("user.email", "t@example.com")):
        git(work, "config", key, value)
    python = Path(sys.executable).as_posix()
    config = (
        "repos:\n- repo: local\n  hooks:\n  - id: check\n    name: check\n"
        f"    entry: '\"{python}\" check.py'\n    language: system\n    stages: [pre-push]\n"
    )
    (work / ".pre-commit-config.yaml").write_text(config, encoding="utf-8")
    (work / "check.py").write_text(CHECK, encoding="utf-8")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "base")
    git(work, "branch", "-M", "main")
    git(work, "remote", "add", "origin", str(remote))
    git(work, "push", "-q", "origin", "main", "main:feature")
    return work


def branches(repo: Path) -> set[str]:
    out = git(repo, "ls-remote", "--heads", "origin").stdout
    return {line.split("refs/heads/")[1] for line in out.splitlines()}


def checked(repo: Path) -> list[str]:
    """One entry per run of the check since the last call."""
    log = repo.parent / "checks.log"
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    log.unlink(missing_ok=True)
    return lines
