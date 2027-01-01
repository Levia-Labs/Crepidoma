"""End-to-end tests for `scrub_hidden` on invented repos; one folder name has a space."""

import subprocess
from pathlib import Path

import pytest
import scrub_hidden
import scrub_hidden_diff as diff
import scrub_hidden_report as report_module

GUID = "9f3c1a7e5b2d4c60" + "8e1f0a9b7c6d5e4f"
NUMBER = "4821" + "903"
ALLOW = "scrub:" + "allow"


def git(root: Path, *args: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "-C", str(root), *identity, *args], check=True, capture_output=True)


def write(root: Path, name: str, text: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8", newline="\n")


def commit(root: Path) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-qm", "x")


def write_denylist(root: Path, name: str) -> None:
    """An invented, excluded denylist: without one and without a source nothing is checked."""
    (root / ".git" / "info" / "exclude").write_text(".scrub-denylist\n", encoding="utf-8")
    (root / ".scrub-denylist").write_text(f"{name}\n", encoding="utf-8")


@pytest.fixture
def public(tmp_path: Path, monkeypatch) -> Path:
    """A repo with one commit on `main` and a branch checked out."""
    monkeypatch.delenv("PRE_COMMIT_TO_REF", raising=False)
    root = tmp_path / "public repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    write(root, "docs/old.md", f"old id {NUMBER}0 and SharedName.Core\n")
    commit(root)
    git(root, "checkout", "-qb", "feat")
    write_denylist(root, "PlughXyzzy")
    monkeypatch.chdir(root)
    return root


def run(*args: str) -> int:
    return scrub_hidden.main(["--base", "main", *args])


def test_clean_branch_is_silent(public: Path, capsys):
    write(public, "docs/new.md", "nothing here, guid 0123456789abcdef0123456789abcdef\n")
    assert run() == 0
    assert capsys.readouterr().out == ""


def test_committed_uncommitted_and_untracked_lines_are_scanned(public: Path, capsys):
    write(public, "committed.txt", f"{GUID}\n")
    commit(public)
    write(public, "docs/old.md", f"old id {NUMBER}0 and SharedName.Core\nnew {NUMBER}\n")
    write(public, "web app/untracked.txt", "see com." + "acmeinc.rocket\n")
    assert run() == 1
    out = capsys.readouterr().out.splitlines()
    assert any(row.startswith("guid committed.txt:1@") and GUID in row for row in out)
    assert f"number docs/old.md:2 {NUMBER}" in out
    assert "revdns web app/untracked.txt:1 com." + "acmeinc.rocket" in out
    assert out[-1] == "findings: 3 in 3 literals"


def test_all_reads_old_lines_too_and_needs_no_base(public: Path, capsys):
    assert scrub_hidden.main(["--all"]) == 1
    assert f"number docs/old.md:1 {NUMBER}0" in capsys.readouterr().out


def test_allow_needs_a_reason(public: Path, capsys):
    write(public, "a.txt", f"{GUID} # {ALLOW} vendor shader\n{NUMBER} <!-- {ALLOW} -->\n")
    assert run() == 1
    out = capsys.readouterr().out
    assert NUMBER in out and GUID not in out


def test_lockfile_sizes_pass_and_new_file_names_are_scanned(public: Path, capsys):
    write(public, "uv.lock", f"size = {NUMBER}\n")
    write(public, f"{NUMBER}.txt", "x\n")
    assert run() == 1
    assert capsys.readouterr().out.splitlines()[-1] == "findings: 1 in 1 literals"


@pytest.mark.parametrize("name", ["Taskfile.yml", "web app/ci steps/Taskfile.yml"])
def test_hardcoded_layout_is_found_in_any_repo_layout(public: Path, capsys, name: str):
    write(public, name, "  - cp Assets/Rocket out\n")
    assert run() == 1
    assert f"path {name}:1 Assets/Rocket" in capsys.readouterr().out


def test_source_literals_missing_from_base_are_ranked_by_rarity(
    public: Path, tmp_path: Path, capsys
):
    sources = []
    for name, files in (("first game", 3), ("second", 1)):
        root = tmp_path / name
        root.mkdir()
        git(root, "init", "-q")
        for index in range(files):
            write(root, f"client/src/{index}.cs", "SharedName.Core CommonThing\n")
        write(root, "client/src/rare.cs", "RocketBay.Dock\n" if name == "second" else "x\n")
        commit(root)
        sources.append(str(root))
    write(public, "a.txt", "SharedName.Core\nCommonThing.Run\n`CommonThing` RocketBay.Dock\n")
    report = tmp_path / "out" / "report.txt"
    assert run("--source", *sources, "--report", str(report)) == 1
    out = capsys.readouterr().out
    assert out.splitlines() == [
        "word RocketBay x1 a.txt:3",
        "word CommonThing x2 a.txt:2",
        "words: 2 unjudged (1 not shown; --report FILE for all); accept: " + report_module.ACCEPT,
    ]
    rows = report.read_text(encoding="utf-8").splitlines()
    assert [row.split()[1] for row in rows] == ["a.txt:3", "a.txt:2", "a.txt:3"]
    assert "first game" not in out


def test_summary_stops_at_top(public: Path, capsys):
    write(public, "a.txt", "".join(f"{4821 * 1000 + i * 7 + 3}\n" for i in range(30)))
    assert run("--top", "5") == 1
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 6
    assert out[-1] == "findings: 30 in 30 literals (25 not shown; --report FILE for all)"


def test_usage_errors_exit_2_without_naming_the_source(public: Path, tmp_path: Path, capsys):
    assert scrub_hidden.main(["--base", "no-such-ref"]) == 2
    write(public, "a.txt", "RocketBay.Dock\n")
    assert run("--source", str(tmp_path / "missing game")) == 2
    error = capsys.readouterr().err
    assert "source-1" in error and "missing game" not in error


def test_read_patch_keeps_content_that_looks_like_a_header():
    text = "\n".join(
        [
            "diff --git a/x b/x",
            "--- a/x",
            "+++ b/x",
            "@@ -1 +1,2 @@",
            "-old",
            "+++ b/not a header",
            "+two",
        ]
    )
    lines = diff.read_patch(Path(), text)
    assert [line[:3] for line in lines] == [("x", 1, "++ b/not a header"), ("x", 2, "two")]
