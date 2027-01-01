"""Names that block wherever they stand: matching, collection from a source, review split."""

import json
import random
import subprocess
from pathlib import Path

import pytest
import scrub_hidden
import scrub_hidden_names as naming
import scrub_hidden_words as words

COM = "com."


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
    root = make(tmp_path / "public repo", {"README.md": "start\n"}, "zorblaxorg/public")
    write(root, ".gitignore", ".scrub-denylist\n")
    commit(root)
    git(root, "checkout", "-qb", "feat")
    git(root, "branch", "-f", "main", "feat")
    write_denylist(root, "PlughXyzzy")
    monkeypatch.chdir(root)
    return root


def run(*args: str) -> int:
    return scrub_hidden.main(["--base", "main", *args])


@pytest.mark.parametrize(
    "line",
    [
        "def test_zorblax_dock_spawns():",
        "a Zorblax Dock-based thing",
        "run --zorblax.dockFlag",
        "myZORBLAXDOCKs",
    ],
)
def test_a_long_name_matches_through_case_and_separators(line: str):
    assert naming.Names({"Zorblax-Dock"}).found(line) == ["Zorblax-Dock"]


def test_a_short_name_matches_whole_word_parts_only():
    names = naming.Names({"Qzx"})
    for line in ("myQzxThing", "a_qzx_b", "QZX.run", "the qzx"):
        assert names.found(line) == ["Qzx"], line
    for line in ("aqzxb", "qzxes", "q z x"):
        assert names.found(line) == [], line


def test_any_spelling_of_a_long_name_is_found():
    rng = random.Random(5)  # noqa: S311
    names = naming.Names({"vexelquest"})
    for _ in range(200):
        spelled = "".join(
            rng.choice(["", "", "-", "_", ".", " "]) + rng.choice([c, c.upper()])
            for c in "vexelquest"
        )
        assert names.found(f"x{rng.choice('ab(')}{spelled}{rng.choice('yz)')}"), spelled


def test_a_denylist_name_blocks_in_text_file_names_and_messages(public: Path, capsys):
    write(public, ".scrub-denylist", "# c\nZorblaxDock\n")
    write(public, "zorblax_dock.txt", "x\n")
    commit(public, "port the zorblax-dock helper")
    assert run() == 1
    out = capsys.readouterr().out
    assert "name commit-message.md:1@" in out
    assert "ZorblaxDock (+1 more)" in out


def test_an_ordinary_word_as_a_name_is_for_review(public: Path, capsys):
    write(public, ".scrub-denylist", "Server\n")
    write(public, "a.txt", "one server here\n")
    assert run() == 0
    assert capsys.readouterr().out == "review-name Server x1 a.txt:1\n"


def source_repo(root: Path) -> Path:
    settings = (
        "  companyName: Quibbly Works\n  productName: Vexel Quest\n"
        "  applicationIdentifier:\n    Standalone: " + COM + "brumlo.snarfle\n"
    )
    files = {
        "app/ProjectSettings/ProjectSettings.asset": settings,
        "app/ProjectSettings/ProjectVersion.txt": "x\n",
        "app/Assets/Code/a.asmdef": json.dumps({"rootNamespace": "Plonker.Core"}),
        "app/Assets/Code/a.cs": "namespace Wibblet.Things;\nnamespace UnityEngine.Extra {}\n",
        "package.json": json.dumps({"name": "my-frobnitz"}),
    }
    return make(root, files, "ownerco/zapdos-repo")


def test_a_source_gives_folder_repo_product_company_ids_and_namespaces(tmp_path: Path):
    game = words.Source(source_repo(tmp_path / "grimble game"))
    found = naming.source_names(game, [])
    assert found >= {
        "grimble game",
        "zapdos-repo",
        "ownerco",
        "Quibbly Works",
        "Vexel Quest",
        "brumlo",
        "snarfle",
        "Plonker",
        "Wibblet",
        "my-frobnitz",
    }
    assert naming.ordinary({"UnityEngine", "Wibblet"}) == {"UnityEngine"}


def test_source_names_block_and_are_never_words_to_accept(public: Path, tmp_path: Path, capsys):
    game = source_repo(tmp_path / "grimble game")
    write(public, "a.txt", "test_vexel_quest_spawns\nWibblet-based\n")
    assert run("--source", str(game)) == 1
    out = capsys.readouterr().out
    assert "name a.txt:1 Vexel Quest" in out
    assert "name a.txt:2 Wibblet" in out
    assert "word " not in out


def test_the_public_repo_s_own_owner_is_no_private_name(public: Path, tmp_path: Path, capsys):
    game = make(tmp_path / "game", {"a.txt": "x\n"}, "ZorblaxOrg/hidden-thing")
    write(public, "a.txt", "by zorblaxorg\n")
    assert run("--source", str(game)) == 0
    write(public, "a.txt", "by HiddenThing\n")
    assert run("--source", str(game)) == 1
