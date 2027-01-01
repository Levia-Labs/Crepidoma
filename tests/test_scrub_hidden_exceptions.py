"""The narrow classes `scrub:hidden` passes, and the real values of the same form it keeps."""

import subprocess
from pathlib import Path

import pytest
import scrub_hidden
import scrub_hidden_detect as detect
import scrub_hidden_names as naming
import scrub_hidden_paths as paths

TERM = "lorem ipsum"
NAME = "lorem-ipsum"
DRIVE = "Q:"
COM = "com."
GUID = "9f3c1a7e5b2d4c60" + "8e1f0a9b7c6d5e4f"
OTHER = "1b7d9e3a5c8f2b46" + "a0d2c4e6f8a1b3c5"


def git(root: Path, *args: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "-C", str(root), *identity, *args], check=True, capture_output=True)


def repo(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True)
    git(root, "init", "-q")
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "x")
    return root


def scan(root: Path, monkeypatch, *args: str) -> int:
    monkeypatch.chdir(root)
    return scrub_hidden.main(["--all", "--no-denylist", *args])


@pytest.mark.parametrize("line", [f"rebuild the {TERM}.", "Lorem ipsum, then plan."])
def test_a_tool_term_in_plain_prose_is_no_name(line: str, monkeypatch):
    monkeypatch.setattr(naming, "PROSE", naming.prose((TERM,)))
    assert naming.Names({NAME}).found(line) == []


@pytest.mark.parametrize(
    "line",
    [
        NAME,
        "lorem_ipsum",
        "loremipsum",
        "Lorem Ipsum",
        "LOREM IPSUM",
        "x/" + TERM,
        TERM + "/x",
        TERM + ".cs",
        "my-" + TERM,
        f"rebuild the {TERM}, see {NAME}",
    ],
)
def test_the_same_words_spelled_as_a_name_are_found(line: str, monkeypatch):
    monkeypatch.setattr(naming, "PROSE", naming.prose((TERM,)))
    assert naming.Names({NAME}).found(line) == [NAME]


def test_a_file_name_is_never_prose(monkeypatch):
    monkeypatch.setattr(naming, "PROSE", naming.prose((TERM,)))
    assert naming.Names({NAME}).found(f"docs {TERM}", prose_text=False) == [NAME]


def test_the_repo_s_own_package_id_passes_and_another_one_does_not():
    own = frozenset(["tool", "owner"])
    assert not detect.is_identifier("revdns", COM + "tool.editor", own=own)
    assert detect.is_identifier("revdns", COM + "otherco.tool", own=own)
    assert detect.is_identifier("revdns", COM + "toolbox.editor", own=own)


def test_unity_s_test_folders_are_tests():
    assert not paths.reaches_consumers("pkg/Tests/Editor/A.cs")
    assert not paths.reaches_consumers("Tests/Runtime/A.cs")
    assert paths.reaches_consumers("Assets/Tests.cs")
    assert paths.reaches_consumers("Assets/Tests/Data/A.cs")
    private = DRIVE + "/Secretco/Game"
    assert paths.findings(f'"{private}"', "pkg/Tests/Editor/A.cs", frozenset()) == [private]


def meta(guid: str) -> str:
    return f"fileFormatVersion: 2\nguid: {guid}\n"


def test_the_id_of_an_own_meta_file_passes(tmp_path: Path, monkeypatch):
    root = repo(tmp_path / "own", {"pkg/A.cs": "x\n", "pkg/A.cs.meta": meta(GUID)})
    assert scan(root, monkeypatch) == 0


@pytest.mark.parametrize(
    "files",
    [
        {"pkg/A.cs.meta": meta(GUID)},  # no asset beside it
        {"pkg/A.cs": "x\n", "pkg/A.cs.meta": meta(GUID) + f"  icon: {{guid: {OTHER}}}\n"},
        {"pkg/A.cs": f"// guid: {GUID}\n"},
        {"pkg/A.asset": f"guid: {GUID}\n"},
    ],
)
def test_every_other_guid_is_found(files: dict, tmp_path: Path, monkeypatch, capsys):
    assert scan(repo(tmp_path / "own", files), monkeypatch) == 1
    assert "guid pkg/A." in capsys.readouterr().out


def test_an_own_meta_id_that_a_source_holds_is_found(tmp_path: Path, monkeypatch, capsys):
    root = repo(tmp_path / "own", {"pkg/A.cs": "x\n", "pkg/A.cs.meta": meta(GUID)})
    held = repo(tmp_path / "held", {"Assets/B.cs.meta": meta(GUID)})
    assert scan(root, monkeypatch, "--source", str(held)) == 1
    assert f"guid pkg/A.cs.meta:2 {GUID}" in capsys.readouterr().out


def test_a_plain_word_a_source_is_named_after_is_for_review_only():
    plain = {"backend", "Backend", "superpowers"}
    real = {"backend-of-otherco", "superpowers_secretco", "otherco"}
    assert naming.ordinary(plain | real) == plain
