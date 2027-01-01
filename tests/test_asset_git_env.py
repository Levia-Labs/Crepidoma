"""What a git hook exports must not redirect the asset tools to another repository or index."""

import os
import subprocess
import sys
from pathlib import Path

import asset_common as ac
import asset_meta
import asset_move
import asset_ref
import pytest

G = "a" * 32
TOOL = Path(asset_meta.__file__).as_posix()


def git(root, *args, ok=True):
    base = ["git", "-c", "user.name=t", "-c", "user.email=t"]
    done = subprocess.run([*base, *args], cwd=root, check=ok, capture_output=True, text=True)
    return done


def write(root, *names):
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        body = f"guid: {os.urandom(16).hex()}\n" if name.endswith(".meta") else name
        path.write_text(body, encoding="utf-8", newline="\n")


def repository(folder):
    folder.mkdir()
    git(folder, "init", "-q")
    write(folder, "ProjectSettings/ProjectVersion.txt", "Assets/a.mat", "Assets/a.mat.meta")
    (folder / "Assets/a.mat.meta").write_text(f"guid: {G}\n", encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "base")
    return folder


@pytest.fixture(params=("", " Gra é"))
def repos(request, tmp_path, monkeypatch):
    project = repository(tmp_path / f"project{request.param}")
    other = repository(tmp_path / "other")
    monkeypatch.chdir(project)
    return project, other


def point_at(monkeypatch, other, names):
    places = {
        "GIT_DIR": ".git",
        "GIT_COMMON_DIR": ".git",
        "GIT_INDEX_FILE": ".git/index",
        "GIT_OBJECT_DIRECTORY": ".git/objects",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES": ".git/objects",
        "GIT_WORK_TREE": "",
        "GIT_PREFIX": "Assets/",
    }
    for name in names:
        value = places[name] if name == "GIT_PREFIX" else str(other / places[name])
        monkeypatch.setenv(name, value)


EXPORTED = [
    ("GIT_DIR", "GIT_INDEX_FILE"),
    ("GIT_INDEX_FILE",),
    ("GIT_DIR", "GIT_WORK_TREE", "GIT_PREFIX"),
    tuple(ac.INHERITED_GIT),
]


@pytest.mark.parametrize("names", EXPORTED)
def test_a_move_writes_only_into_the_project_it_was_given(repos, monkeypatch, names):
    project, other = repos
    before = (other / ".git/index").read_bytes()
    with monkeypatch.context() as hooked:
        point_at(hooked, other, names)
        assert asset_move.main(["--to", "Assets/C", "Assets/a.mat", "--apply"]) == 0
    assert (other / ".git/index").read_bytes() == before
    assert "Assets/C/a.mat.meta" in git(project, "ls-files").stdout
    assert git(project, "fsck").returncode == 0


@pytest.mark.parametrize("names", EXPORTED)
def test_lookups_and_reports_read_the_project_it_was_given(repos, monkeypatch, capsys, names):
    project, other = repos
    write(project, "Assets/lonely.png")
    git(project, "add", "-A")
    point_at(monkeypatch, other, names)
    assert asset_ref.main(["guid", G]) == 0
    assert "Assets/a.mat" in capsys.readouterr().out
    assert asset_meta.main(["--staged", "--report", "out.txt"]) == 1
    assert "missing Assets/lonely.png" in capsys.readouterr().out
    assert (project / "out.txt").is_file()


def test_the_environment_of_a_git_call_has_none_of_them(monkeypatch):
    for name in ac.INHERITED_GIT:
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "0")
    env = ac.git_env()
    assert not {name.upper() for name in env} & set(ac.INHERITED_GIT)
    assert env["GIT_CONFIG_COUNT"] == "0"


@pytest.fixture(params=["checkout", "linked worktree"])
def hooked(request, tmp_path):
    """A project whose pre-commit hook is the staged gate, as a consumer would set it up."""
    project = repository(tmp_path / "project")
    hook = project / ".git/hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    python = Path(sys.executable).as_posix()
    hook.write_text(
        f'#!/bin/sh\nexec "{python}" "{TOOL}" --staged\n', encoding="utf-8", newline="\n"
    )
    hook.chmod(0o755)
    if request.param == "checkout":
        return project
    git(project, "worktree", "add", "-q", "-b", "side", str(tmp_path / "side tree"))
    return tmp_path / "side tree"


def test_the_commit_hook_judges_the_index_of_a_commit_of_paths(hooked):
    write(hooked, "Assets/b.png", "Assets/b.png.meta", "Assets/unrelated.png")
    git(hooked, "add", "-A")
    # unrelated.png has no .meta, but it is no part of this commit.
    done = git(hooked, "commit", "-qm", "b", "--", "Assets/b.png", "Assets/b.png.meta", ok=False)
    assert done.returncode == 0, done.stdout + done.stderr
    write(hooked, "Assets/c.png", "Assets/c.png.meta")
    git(hooked, "add", "--", "Assets/c.png", "Assets/c.png.meta")
    # The .meta is staged, but this commit leaves it behind.
    done = git(hooked, "commit", "-qm", "c", "--", "Assets/c.png", ok=False)
    assert done.returncode != 0
    assert "missing Assets/c.png" in done.stdout + done.stderr


def test_discovery_reads_the_repository_it_is_started_in(tmp_path, monkeypatch):
    top = tmp_path / "mono"
    top.mkdir()
    git(top, "init", "-q")
    write(top, "game client/ProjectSettings/ProjectVersion.txt")
    other = repository(tmp_path / "other")
    monkeypatch.chdir(top)
    point_at(monkeypatch, other, ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"))
    assert ac.project_root() == (top / "game client").resolve()


def test_the_index_of_another_repository_is_never_the_commit_index(repos, monkeypatch):
    project, other = repos
    point_at(monkeypatch, other, ("GIT_INDEX_FILE",))
    with ac.commit_index(project):
        assert "GIT_INDEX_FILE" not in ac.git_env()
    monkeypatch.setenv("GIT_INDEX_FILE", str(project / ".git/next-index-1.lock"))
    with ac.commit_index(project):
        assert Path(ac.git_env()["GIT_INDEX_FILE"]).name == "next-index-1.lock"
    assert "GIT_INDEX_FILE" not in ac.git_env()
