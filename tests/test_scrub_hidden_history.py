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


def foreign(tmp_path: Path) -> Path:
    """Another repository, holding what no check of `public` may report."""
    return make(tmp_path / "foreign", {"leak.txt": f"{GUID}\n"})


def test_an_outer_git_dir_does_not_choose_the_repository(
    public: Path, tmp_path: Path, monkeypatch, capsys
):
    linked = tmp_path / "linked tree"
    git(public, "worktree", "add", "-q", "-b", "side", str(linked), "main")
    write(linked, "own.txt", f"{GUID}\n")
    outers = (public, foreign(tmp_path))
    monkeypatch.chdir(linked)
    for outer in outers:
        monkeypatch.setenv("GIT_DIR", str(outer / ".git"))
        monkeypatch.setenv("GIT_WORK_TREE", str(outer))
        monkeypatch.setenv("GIT_INDEX_FILE", str(outer / ".git" / "index"))
        assert run() == 1
        out = capsys.readouterr().out
        assert "guid own.txt:1" in out and "leak.txt" not in out


def test_the_index_a_commit_of_chosen_paths_stages_into_is_read(public: Path, monkeypatch, capsys):
    own = public / ".git" / "next-index.lock"
    own.write_bytes((public / ".git" / "index").read_bytes())
    monkeypatch.setenv("GIT_INDEX_FILE", str(own))
    write(public, "a.txt", f"{GUID}\n")
    git(public, "add", "a.txt")
    write(public, "a.txt", "gone\n")
    assert run() == 1
    assert "guid a.txt:1" in capsys.readouterr().out


def test_a_path_in_the_tree_of_the_branch_being_read_is_not_private(public: Path, capsys):
    mention = 'a = "ops/dev"\nb = "ops/rocket"\n'
    side_branch(public, "other", {"ops/dev/run.py": "x\n", "tools/x.py": mention})
    assert run("--ref", "other") == 1
    out = capsys.readouterr().out
    assert "ops/rocket" in out and "ops/dev" not in out


def test_a_path_of_an_earlier_tree_or_a_later_commit_passes(public: Path, capsys):
    write(public, "ops/old/run.py", "x\n")
    write(public, "tools/x.py", 'a = "ops/old"\nb = "ops/new"\n')
    commit(public)
    git(public, "rm", "-rq", "ops/old", "tools/x.py")
    write(public, "ops/new/run.py", "x\n")
    commit(public)
    assert run() == 0, capsys.readouterr().out


def test_a_path_only_another_branch_has_is_still_found(public: Path, capsys):
    side_branch(public, "other", {"ops/dev/run.py": "x\n"})
    write(public, "tools/x.py", 'a = "ops/dev"\n')
    commit(public)
    assert run("--ref", "other") == 1
    assert "path tools/x.py:1" in capsys.readouterr().out


def test_a_finding_of_another_branch_names_it_first(public: Path, capsys):
    side_branch(public, "other", {"a.txt": f"{GUID}\n"})
    assert run("--ref", "other") == 1
    first = capsys.readouterr().out.splitlines()[0]
    assert first == "not the checked-out branch: branch other (1 finding)"
    assert run("--ref", git(public, "rev-parse", "other").strip()) == 1
    assert "branch other" in capsys.readouterr().out.splitlines()[0]
    write(public, "b.txt", f"{GUID[::-1]}\n")
    assert run() == 1
    assert "checked-out" not in capsys.readouterr().out


def test_a_line_the_checkout_also_has_is_not_another_branch_s(public: Path, monkeypatch, capsys):
    for branch, date in (("feat", "2001-01-01T00:00:00Z"), ("other", "2002-01-01T00:00:00Z")):
        monkeypatch.setenv("GIT_COMMITTER_DATE", date)
        if branch == "other":
            git(public, "checkout", "-qb", "other", "main")
        write(public, "a.txt", f"{GUID}\n")
        commit(public)
    git(public, "checkout", "-q", "feat")
    assert run("--ref", "other") == 1
    assert "checked-out" not in capsys.readouterr().out


def test_a_finding_of_a_tag_names_the_tag_in_full(public: Path, capsys):
    git(public, "tag", "-a", "release-candidate", "-m", f"app {GUID}")
    assert run("--ref", "release-candidate") == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "not the checked-out branch: tag release-candidate (1 finding)"
    assert "commit-message.md:1@release-candidate" in out[1]
