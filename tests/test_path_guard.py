"""The guard reads the repository of the working folder, whatever a hook exports."""

import subprocess
from pathlib import Path

import path_guard
import pytest


def test_inherited_git_variables_do_not_move_the_guard(tmp_path: Path, monkeypatch) -> None:
    mine, other = tmp_path / "mine", tmp_path / "other"
    for repo in (mine, other):
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.chdir(mine)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    assert path_guard.toplevel() == mine.resolve()
    assert path_guard.checked(Path("a.txt")) == (mine / "a.txt").resolve()
    with pytest.raises(ValueError, match="outside the repository"):
        path_guard.checked(other / "a.txt")
