"""Gaps a review found: pushed names and tags, removed tokens and lax placeholders."""

import io
import subprocess
from pathlib import Path

import pytest
import scrub_hidden
import scrub_hidden_detect as detect
import scrub_hidden_paths as paths

NAME = "PlughXyzzy"
LOWER = NAME.lower()
TOKEN = "gh" + "p_" + "a1B2c3D4e5" * 4
S = "/"


def git(root: Path, *args: str, user: str = "t") -> str:
    identity = ["-c", f"user.name={user}", "-c", "user.email=t@example.com"]
    command = ["git", "-C", str(root), *identity, *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def commit(root: Path, **files: str) -> None:
    for name, text in files.items():
        (root / f"{name}.txt").write_text(text, encoding="utf-8", newline="\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "x", "--allow-empty")


@pytest.fixture
def public(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "public repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    commit(root, readme="start\n")
    git(root, "checkout", "-qb", "feat")
    (root / ".git" / "info" / "exclude").write_text(".scrub-denylist\n", encoding="utf-8")
    (root / ".scrub-denylist").write_text(f"{NAME}\n", encoding="utf-8")
    monkeypatch.chdir(root)
    return root


def run(*args: str) -> int:
    return scrub_hidden.main(["--base", "main", *args])


@pytest.mark.parametrize(
    ("tag", "message", "user", "place"),
    [
        ("v1", f"for {NAME}", "t", "name commit-message.md:1"),
        (f"v1-{LOWER}", "ok", "t", "name ref-name:1"),
        ("v1", "ok", NAME, "name tagger:1"),
    ],
)
def test_a_named_tag_is_checked_alone(public: Path, capsys, tag, message, user, place):
    git(public, "tag", "-a", tag, "-m", message, "main", user=user)
    assert run() == 0
    assert run("--tag", tag) == 1
    assert place in capsys.readouterr().out


def test_a_named_tag_message_is_read_without_a_base(public: Path):
    git(public, "tag", "-a", "v1", "-m", f"for {NAME}", "main")
    assert scrub_hidden.main(["--all"]) == 0
    assert scrub_hidden.main(["--all", "--tag", "v1"]) == 1


def test_a_clean_tag_passes_and_an_unknown_one_is_an_error(public: Path):
    git(public, "tag", "-a", "v1", "-m", "release", "main")
    assert run("--tag", "v1") == 0
    assert run("--tag", "v2") == 2


def test_the_checked_out_branch_name_is_read(public: Path, capsys):
    git(public, "checkout", "-qb", f"feat-{LOWER}")
    assert run() == 1
    assert "name ref-name:1" in capsys.readouterr().out


@pytest.mark.parametrize("variable", ["PRE_COMMIT_LOCAL_BRANCH", "PRE_COMMIT_REMOTE_BRANCH"])
def test_the_branch_names_of_a_push_are_read(public: Path, monkeypatch, variable: str):
    monkeypatch.setenv(variable, f"refs/heads/{LOWER}")
    assert run() == 1


def test_the_names_git_hands_a_pre_push_hook_are_read(public: Path, monkeypatch):
    sha = git(public, "rev-parse", "main").strip()
    row = f"refs/heads/feat {sha} refs/heads/{LOWER} {'0' * 40}\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(row))
    assert run("--pre-push") == 1


def test_a_name_the_remote_lacks_is_read(public: Path, tmp_path: Path, monkeypatch):
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(public, "push", "-q", str(remote), "main")
    git(public, "branch", f"wip-{LOWER}", "main")  # its commit is there, its name is not
    monkeypatch.setenv("PRE_COMMIT_REMOTE_URL", str(remote))
    assert run() == 1
    git(public, "push", "-q", str(remote), f"wip-{LOWER}")
    assert run() == 0


def test_a_token_removed_by_a_later_commit_is_still_found(public: Path, capsys):
    commit(public, a=f"key = {TOKEN}\n")
    commit(public, a="key = none\n")
    assert run() == 1
    out = capsys.readouterr().out
    assert "token a.txt:1@" in out and TOKEN not in out


@pytest.mark.parametrize(
    "token",
    ["xox" + "b-" + "1a" * 8, "AI" + "za" + "aB3" * 12, "np" + "m_" + "aB3" * 12],
)
def test_a_well_known_token_form_blocks_in_a_commit_message(public: Path, token: str):
    git(public, "commit", "-qm", f"use {token}", "--allow-empty")
    assert run() == 1


def found(line: str, path: str = "tests/a.py") -> list[str]:
    return paths.findings(line, path, frozenset())


@pytest.mark.parametrize(
    "path",
    [
        f"{S}opt{S}example.secretco{S}data",
        f"{S}srv{S}secretco{S}data",
        f"{S}tmp{S}secretco{S}data",
        f"{S}temp{S}secretco{S}data",
        f"{S}srv{S}demo.secretco{S}data",
    ],
)
def test_a_private_segment_after_a_generic_start_is_found(path: str):
    assert found(f'x = "{path}"') == [path]


@pytest.mark.parametrize(
    "path",
    [
        f"{S}opt{S}example{S}data",
        f"{S}srv{S}repo{S}x.md",
        f"{S}tmp{S}a{S}b",
        f"{S}temp{S}demo{S}b",
        f"{S}tmp{S}",
    ],
)
def test_a_placeholder_segment_still_passes(path: str):
    assert found(f'x = "{path}"') == []


def test_only_exact_example_hosts_pass():
    for private in ("secretco.host", "build.secretco.host"):
        assert detect.is_identifier("host", private)
    for example in ("host", "localhost", "x.example", "api.example.com"):
        assert not detect.is_identifier("host", example)


def test_a_repo_key_exempts_only_its_own_value():
    line = '{"repo": "owner/name", "cwd": "Secretco/Game/Main.cs"}'
    assert found(line, "tools/a.py") == ["Secretco/Game/Main.cs"]


def test_a_repository_without_a_commit_can_be_read(tmp_path: Path, monkeypatch):
    git(tmp_path, "init", "-q")
    (tmp_path / "a.txt").write_text("x\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert scrub_hidden.main(["--all", "--no-denylist"]) == 0
