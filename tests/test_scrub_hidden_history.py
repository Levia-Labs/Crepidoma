"""What a push carries: refs, merges, removed lines, tags, addresses and shallow clones."""

import io
import subprocess
from pathlib import Path

import pytest
import scrub_hidden
import scrub_hidden_diff as diff
import scrub_hidden_refs as refs

ZEROS = "0" * 40
GUID = "9f3c1a7e5b2d4c60" + "8e1f0a9b7c6d5e4f"


def git(root: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    command = ["git", "-C", str(root), *identity, *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def write(root: Path, name: str, text: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8", newline="\n")


def commit(root: Path, message: str = "x") -> None:
    git(root, "add", "-A")
    git(root, "commit", "-qm", message, "--allow-empty")


def make(root: Path, files: dict[str, str], origin: str = "") -> Path:
    root.mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    for name, text in files.items():
        write(root, name, text)
    commit(root)
    if origin:
        git(root, "remote", "add", "origin", f"https://github.com/{origin}.git")
    return root


def write_denylist(root: Path, name: str) -> None:
    """An invented, excluded denylist: without one and without a source nothing is checked."""
    (root / ".git" / "info" / "exclude").write_text(".scrub-denylist\n", encoding="utf-8")
    (root / ".scrub-denylist").write_text(f"{name}\n", encoding="utf-8")


@pytest.fixture
def public(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.delenv("PRE_COMMIT_TO_REF", raising=False)
    root = make(tmp_path / "public repo", {"README.md": "start\n"})
    git(root, "checkout", "-qb", "feat")
    write_denylist(root, "PlughXyzzy")
    monkeypatch.chdir(root)
    return root


def run(*args: str) -> int:
    return scrub_hidden.main(["--base", "main", *args])


def side_branch(root: Path, name: str, files: dict[str, str]) -> None:
    git(root, "checkout", "-qb", name, "main")
    for file, text in files.items():
        write(root, file, text)
    commit(root)
    git(root, "checkout", "-q", "feat")


def test_every_pushed_ref_is_read(public: Path, monkeypatch):
    side_branch(public, "other", {"a.txt": f"{GUID}\n"})
    assert run() == 0
    assert run("--ref", "other") == 1
    sha = git(public, "rev-parse", "other").strip()
    monkeypatch.setenv("PRE_COMMIT_TO_REF", sha)
    assert run() == 1
    monkeypatch.delenv("PRE_COMMIT_TO_REF")
    rows = f"refs/heads/other {sha} refs/heads/other {ZEROS}\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(rows))
    assert run("--pre-push") == 1


def test_pushed_refs_skip_a_deletion():
    rows = f"(delete) {ZEROS} refs/heads/x abc\nrefs/heads/y abc refs/heads/y {ZEROS}\n"
    assert refs.pushed_refs([], {}, rows) == ["HEAD", "abc"]
    assert refs.pushed_refs(["v1"], {"PRE_COMMIT_TO_REF": "def"}, "") == ["HEAD", "v1", "def"]


def test_an_octopus_merge_s_own_change_is_read(public: Path, capsys):
    side_branch(public, "one", {"one.txt": "1\n"})
    side_branch(public, "two", {"two.txt": "2\n"})
    write(public, "own.txt", "x\n")
    commit(public)
    git(public, "merge", "--no-commit", "--no-ff", "one", "two")
    write(public, "one.txt", f"1\n{GUID}\n")
    commit(public, "merge")
    write(public, "one.txt", "1\n")
    commit(public)
    assert run() == 1
    assert "guid one.txt:2@" in capsys.readouterr().out


def test_a_removed_line_counts_only_when_the_base_lacks_it(public: Path):
    git(public, "checkout", "-q", "main")
    write(public, "a.txt", f"{GUID}\n")
    commit(public)
    git(public, "checkout", "-qb", "clean")
    write(public, "a.txt", "gone\n")
    commit(public)
    assert run() == 0
    removed = [diff.Line("a.txt", 1, GUID, "c"), diff.Line("a.txt", 2, "fresh", "c")]
    assert [line.text for line in diff._unpublished(public, "main", removed)] == ["fresh"]
    gone: list[diff.Line] = []
    patch = "diff --git a/x b/x\n--- a/x\n+++ /dev/null\n@@ -3 +0,0 @@\n-old"
    assert diff.read_patch(public, patch, removed=gone) == []
    assert gone == [diff.Line("x", 3, "old")]


def test_an_annotated_tag_message_is_read(public: Path, capsys):
    git(public, "tag", "-a", "v1", "-m", f"app {GUID}")
    assert run() == 0
    assert run("--ref", "v1") == 1
    assert "guid commit-message.md:1@v1" in capsys.readouterr().out


def test_an_unlisted_address_warns_and_does_not_block(public: Path, capsys):
    author = "kim@" + "corp.invalid"
    write(public, "a.txt", "x\n")
    git(public, "add", "a.txt")
    git(public, "-c", f"user.email={author}", "commit", "-qm", "x", f"--author=K <{author}>")
    assert run() == 0
    assert capsys.readouterr().out == ""
    write(public, ".scrub-allowlist", "me@" + "corp.invalid\n")
    assert run() == 0
    line = f"warning: e-mail not in the allowed list: {author} (1 commits)"
    assert line in capsys.readouterr().out.splitlines()


def test_a_shallow_clone_without_the_base_says_what_to_fetch(
    public: Path, tmp_path: Path, monkeypatch, capsys
):
    write(public, "a.txt", "x\n")
    commit(public)
    clone = tmp_path / "shallow clone"
    command = ["git", "clone", "-q", "--depth", "1", "--branch", "feat", public.as_uri()]
    subprocess.run([*command, str(clone)], check=True, capture_output=True)
    monkeypatch.chdir(clone)
    assert scrub_hidden.main([]) == 2
    fetch = "git fetch --unshallow origin +refs/heads/main:refs/remotes/origin/main"
    assert fetch in capsys.readouterr().err


def test_nothing_new_is_said_not_silent(public: Path, capsys):
    assert run() == 0
    assert capsys.readouterr().out == "checked: nothing new since main\n"
