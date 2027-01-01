"""Judged words, allow markers tied to content, and source words that are not committed."""

import json
import subprocess
from pathlib import Path

import pytest
import scrub_hidden
import scrub_hidden_allow as allowing

COM = "com."
DRIVE = "Q:"
ALLOW = "scrub:" + "allow"
GUID = "9f3c1a7e5b2d4c60" + "8e1f0a9b7c6d5e4f"
NUMBER = "4821" + "903"
WHY = ("--reason", "generic helper name")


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
    root = make(tmp_path / "public repo", {".gitignore": ".scrub-reviewed\n.scrub-denylist\n"})
    git(root, "checkout", "-qb", "feat")
    write_denylist(root, "PlughXyzzy")
    monkeypatch.chdir(root)
    return root


def run(*args: str) -> int:
    return scrub_hidden.main(["--base", "main", *args])


def test_a_shared_word_blocks_until_it_is_accepted(public: Path, tmp_path: Path, capsys):
    game = make(tmp_path / "game", {"a.py": "find_zorblax = 1\n"})
    write(public, "a.py", "find_zorblax()\nrun(find_zorblax)\n")
    assert run("--source", str(game)) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "word find_zorblax x2 a.py:1"
    assert out[1].startswith("words: 1 unjudged (1 not shown;")
    assert scrub_hidden.main(["--accept", "find_zorblax", *WHY]) == 0
    listing = (public / ".scrub-reviewed").read_text(encoding="utf-8")
    assert listing == "find_zorblax generic helper name\n"
    capsys.readouterr()
    assert run("--source", str(game)) == 0
    assert capsys.readouterr().out == "accepted: 2\n"


@pytest.mark.parametrize(
    "word",
    [
        GUID,
        NUMBER,
        "ops@" + "corp.invalid",
        DRIVE + "/Rocket",
        COM + "acmeinc.rocket",
        "ZorblaxDockTool",
    ],
)
def test_names_ids_addresses_and_paths_cannot_be_accepted(public: Path, word: str, capsys):
    write(public, ".scrub-denylist", "ZorblaxDock\n")
    assert scrub_hidden.main(["--accept", "fine_word", word, *WHY]) == 1
    assert "refused: " in capsys.readouterr().out
    assert not (public / ".scrub-reviewed").exists()


def test_a_judgement_needs_a_reason_and_an_ignored_file(public: Path, capsys):
    assert scrub_hidden.main(["--accept", "fine_word"]) == 2
    write(public, ".gitignore", "x\n")
    assert scrub_hidden.main(["--accept", "fine_word", *WHY]) == 2
    assert ".gitignore" in capsys.readouterr().err


def test_a_name_stays_a_finding_even_when_listed_as_reviewed(public: Path):
    write(public, ".scrub-denylist", "ZorblaxDock\n")
    write(public, ".scrub-reviewed", "ZorblaxDock typed by hand\nbare_word\n")
    write(public, "a.txt", "ZorblaxDock\n")
    assert run() == 1
    assert allowing.reviewed(public) == {"zorblaxdock"}


def test_an_unstaged_allow_does_not_cover_the_staged_line(public: Path, capsys):
    write(public, "a.txt", f"{GUID}\n")
    git(public, "add", "a.txt")
    write(public, "a.txt", f"{GUID}  # {ALLOW} vendor shader\n")
    assert run() == 1
    assert "guid a.txt:1 " in capsys.readouterr().out


def test_an_allow_does_not_cover_a_committed_line_it_only_extends(public: Path):
    write(public, "a.txt", f"id = {NUMBER}\n")
    commit(public)
    write(public, "a.txt", f"id = {NUMBER}0  # {ALLOW} invented\n")
    commit(public)
    assert run() == 1


def test_the_allowlist_covers_one_literal_in_one_file(public: Path, capsys):
    write(public, "data.json", json.dumps({"id": GUID}) + "\n")
    entry = f"file:data.json literal:{GUID} # {ALLOW} invented fixture\n"
    write(public, ".scrub-allowlist", entry)
    assert run() == 0
    write(public, "other.json", json.dumps({"id": GUID}) + "\n")
    capsys.readouterr()
    assert run() == 1
    out = capsys.readouterr().out
    assert "guid other.json:1" in out and "data.json" not in out


def test_uncommitted_source_files_give_words(public: Path, tmp_path: Path):
    game = make(tmp_path / "game", {"a.py": "x = 1\n"})
    write(public, "a.py", "load_zorblax_tree\n")
    assert run("--source", str(game)) == 0
    write(game, "new.py", "load_zorblax_tree = 2\n")
    assert run("--source", str(game)) == 1
    (game / "new.py").unlink()
    write(game, "a.py", "load_zorblax_tree = 3\n")
    assert run("--source", str(game)) == 1


def test_an_embedded_package_is_private_until_its_vendor_is_known(public: Path, tmp_path: Path):
    settings = "  companyName: Brumlo\n"
    files = {
        "ProjectSettings/ProjectSettings.asset": settings,
        "ProjectSettings/ProjectVersion.txt": "x\n",
        "Packages/kit/package.json": json.dumps({"name": COM + "quibbly.kit"}),
        "Packages/kit/a.cs": "ZorblaxEngine\n",
    }
    game = make(tmp_path / "game", files)
    write(public, "a.txt", "ZorblaxEngine\n")
    assert run("--source", str(game)) == 1
    assert run("--source", str(game), "--vendor", "quibbly") == 0
    write(public, "crepidoma.toml", '[scrub]\nvendors = ["quibbly"]\n')
    assert run("--source", str(game)) == 0
