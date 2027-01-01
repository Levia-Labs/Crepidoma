"""Which folder is the project, and when the graph index counts as fresh."""

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
import required_tools
import setup_required

ROOT = Path(__file__).resolve().parents[1]


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout


def commit(root: Path, name: str, text: str) -> None:
    (root / name).write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-qm", name)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    path = tmp_path / "game client"
    path.mkdir()
    git(path, "init", "-q")
    return path


def test_without_argument_the_git_top_folder_is_the_project(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "Taskfile.yml").write_text("includes:\n  graph: ./g\n", encoding="utf-8")
    (repo / "a" / "b").mkdir(parents=True)
    monkeypatch.chdir(repo / "a" / "b")
    setup_required.main(["--ci"])
    assert "ok       graphify" in capsys.readouterr().out
    setup_required.main([".", "--ci"])  # a folder given by argument is taken as it is
    assert "graph include missing" in capsys.readouterr().out


@pytest.mark.parametrize("arguments", [[], ["--fix"], ["--ci"]])
def test_without_repository_and_argument_nothing_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arguments: list[str]
) -> None:
    folder = tmp_path / "loose"
    folder.mkdir()
    monkeypatch.chdir(folder)
    assert setup_required.main(arguments) == 2
    assert list(folder.iterdir()) == []


def test_tasks_pass_no_folder_of_their_own() -> None:
    tasks = (ROOT / "taskfiles" / "setup" / "Taskfile.yml").read_text(encoding="utf-8")
    assert 'setup_required.py" {{.CLI_ARGS}}' in tasks
    assert 'setup_required.py" --fix {{.CLI_ARGS}}' in tasks


def test_an_index_newer_than_the_last_head_move_needs_no_git(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit(repo, "app.py", "x = 1\n")
    index = repo / "graphify-out" / "graph.json"
    index.parent.mkdir()
    index.write_text("{}", encoding="utf-8")
    later = time.time() + 5
    os.utime(index, (later, later))
    monkeypatch.setattr(subprocess, "run", lambda *_, **__: pytest.fail("git was started"))
    assert required_tools.index_problem(repo, 5.0) is None


@pytest.mark.skipif(shutil.which("graphify") is None, reason="graphify not installed")
@pytest.mark.parametrize("ignored", [True, False])
def test_one_commit_then_one_update_is_fresh_again(repo: Path, ignored: bool) -> None:
    def update() -> None:
        subprocess.run(
            list(required_tools.GRAPH_COMMAND), cwd=repo, check=True, capture_output=True
        )

    if ignored:
        (repo / ".gitignore").write_text("graphify-out/\n", encoding="utf-8")
    commit(repo, "app.py", "def main():\n    return 1\n")
    update()
    assert required_tools.index_problem(repo, 30.0) is None
    time.sleep(1.1)  # commit times are whole seconds
    # A comment changes no graph topology, the case where graph.json is left untouched.
    commit(repo, "app.py", "def main():\n    return 1  # same graph\n")
    assert "older than" in required_tools.index_problem(repo, 30.0)
    update()
    assert required_tools.index_problem(repo, 30.0) is None
    if not ignored:  # committing the refreshed index itself does not age it
        time.sleep(1.1)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "index")
        assert required_tools.index_problem(repo, 30.0) is None
    assert git(repo, "status", "--porcelain") == ""
