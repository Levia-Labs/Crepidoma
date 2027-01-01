"""Tests for the blocking and review split of `scrub_hidden`, on invented repos."""

import json
import random
import subprocess
from pathlib import Path

import pytest
import scrub_hidden
import scrub_hidden_words as words

MARK = "invented-marker"
COM = "com."


def git(root: Path, *args: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "-C", str(root), *identity, *args], check=True, capture_output=True)


def make(root: Path, files: dict[str, str], origin: str = "") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "x")
    if origin:
        git(root, "remote", "add", "origin", f"https://github.com/{origin}.git")
    return root


def package(name: str) -> str:
    return json.dumps({"name": name})


def write_denylist(root: Path, name: str) -> None:
    """An invented, excluded denylist: without one and without a source nothing is checked."""
    (root / ".git" / "info" / "exclude").write_text(".scrub-denylist\n", encoding="utf-8")
    (root / ".scrub-denylist").write_text(f"{name}\n", encoding="utf-8")


@pytest.fixture
def public(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.delenv("PRE_COMMIT_TO_REF", raising=False)
    root = make(tmp_path / "public repo", {"README.md": "BaseKnownName\n"})
    git(root, "checkout", "-qb", "feat")
    write_denylist(root, "PlughXyzzy")
    monkeypatch.chdir(root)
    return root


def check(root: Path, line: str, *sources: Path) -> int:
    (root / "a.txt").write_text(line + "\n", encoding="utf-8")
    report = str(root.parent / "report.txt")
    return scrub_hidden.main(["--base", "main", "--report", report, "--source", *map(str, sources)])


def test_a_marker_only_one_source_uses_blocks(public: Path, tmp_path: Path, capsys):
    game = make(tmp_path / "game", {"code/a.cs": f"// {MARK}: kept on purpose\n"})
    assert check(public, f'DEFAULT = "{MARK}:"', game) == 1
    assert f"word {MARK} x1 a.txt:1" in capsys.readouterr().out


def test_unquoted_marker_comment_blocks(public: Path, tmp_path: Path, capsys):
    game = make(tmp_path / "game", {"a.cs": "// hotspot: measured\n"})
    assert check(public, "// hotspot: explain it", game) == 1
    assert "word hotspot x1 a.txt:1" in capsys.readouterr().out


def test_base_stdlib_and_vendor_words_are_only_reviewed(public: Path, tmp_path: Path, capsys):
    files = {
        "client/Rocket.cs": "BaseKnownName TOMLDecodeError SharedVendorApi ForeignPackApi\n",
        "client/package.json": package("app.example.thing"),
        "ProjectSettings/ProjectSettings.asset": "  companyName: Acme Rockets\n",
        "ProjectSettings/ProjectVersion.txt": "x\n",
        "Packages/com.other.tool/package.json": package(COM + "google.tool"),
        "Packages/com.other.tool/a.cs": "ForeignPackApi\n",
        ".gitignore": "Library/\n",
    }
    game = make(tmp_path / "game", files)
    cache = game / "Library" / "PackageCache" / (COM + "vendor.lib@1")
    cache.mkdir(parents=True)
    (cache / "package.json").write_text(package(COM + "vendor.lib"), encoding="utf-8")
    (cache / "Api.cs").write_text("SharedVendorApi\n", encoding="utf-8")
    line = '"BaseKnownName" "TOMLDecodeError" "SharedVendorApi" "ForeignPackApi"'
    assert check(public, line, game) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [f"review: 3 (report: {(tmp_path / 'report.txt').as_posix()})"]


def test_our_own_installed_package_is_not_a_vendor(public: Path, tmp_path: Path, capsys):
    files = {
        "a.cs": "OwnKitName\n",
        "ProjectSettings/ProjectSettings.asset": "  companyName: Acme Rockets\n",
        "ProjectSettings/ProjectVersion.txt": "x\n",
        ".gitignore": "Library/\n",
    }
    game = make(tmp_path / "game", files)
    cache = game / "Library" / "PackageCache" / (COM + "acmerockets.kit@1")
    cache.mkdir(parents=True)
    (cache / "package.json").write_text(package(COM + "acmerockets.kit"), encoding="utf-8")
    (cache / "Kit.cs").write_text("OwnKitName\n", encoding="utf-8")
    assert check(public, "new OwnKitName()", game) == 1
    assert "word OwnKitName x1 a.txt:1" in capsys.readouterr().out


def test_env_names_of_a_source_block(public: Path, tmp_path: Path, capsys):
    game = make(tmp_path / "game", {"notes.md": "set ACME_DEPLOY_KEY\n"})
    assert check(public, 'os.environ["ACME_DEPLOY_KEY"]', game) == 1
    assert "env ACME_DEPLOY_KEY x1 a.txt:1" in capsys.readouterr().out


def test_review_goes_to_a_temporary_file_and_skips_regex(
    public: Path, tmp_path: Path, capsys, monkeypatch
):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    game = make(tmp_path / "game", {"a.md": "plain words ^Camera\\.main$ ...__\n"})
    (public / "a.txt").write_text('"plain words" "^Camera\\.main$" "...__"\n', encoding="utf-8")
    assert scrub_hidden.main(["--base", "main", "--source", str(game)]) == 0
    line = capsys.readouterr().out.strip()
    assert line.startswith("review: 1 (report: ")
    report = Path(line.removeprefix("review: 1 (report: ").removesuffix(")"))
    assert report.parent == tmp_path
    assert report.read_text(encoding="utf-8") == "review string a.txt:1 plain words source-1=1\n"


def test_a_hyphenated_word_in_prose_is_a_word_like_any_other(public: Path, tmp_path: Path):
    game = make(tmp_path / "game", {"a.cs": "copy-on-read\n"})
    assert check(public, "we do a copy-on-read here", game) == 1
    assert check(public, 'mode = "copy-on-read"', game) == 1


def test_compound_words_and_markers_are_found():
    line = f"x = fooBar.snake_case + kebab-case --no-color  # {MARK}: Camera TOMLError"
    assert words.words(line) == {"fooBar", "snake_case", "kebab-case", MARK, "TOMLError"}


def test_any_joined_word_is_extracted_whole():
    rng = random.Random(3)  # noqa: S311
    parts = ["alpha", "beta", "gamma", "delta"]
    for _ in range(100):
        word = rng.choice("_-").join(rng.sample(parts, rng.randint(2, 3)))
        assert word in words.words(
            f"{rng.choice(['', '(', '. '])}{word}{rng.choice(['', ')', ':'])}"
        )


def test_vendor_needs_a_reverse_domain_name_of_someone_else(tmp_path: Path):
    manifest = tmp_path / "package.json"
    for name, other in ((COM + "vendor.lib", True), (COM + "acme.kit", False), ("site", False)):
        manifest.write_text(package(name), encoding="utf-8")
        assert words.is_other_vendor(manifest, {"acme"}) is other, name
    assert words.is_other_vendor(tmp_path / "absent.json", {"acme"}) is False
