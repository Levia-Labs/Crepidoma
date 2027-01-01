"""Silent passes `scrub_hidden` must not have. Identifier-looking values are built from pieces."""

import json
import subprocess
from pathlib import Path

import pytest
import scrub_hidden
import scrub_hidden_detect as detect
import scrub_hidden_paths as paths
import scrub_hidden_words as words

GUID = "9f3c1a7e5b2d4c60" + "8e1f0a9b7c6d5e4f"
NUMBER = "4821" + "903"
ALLOW = "scrub:" + "allow"
COM = "com."
DRIVE = "Q:"


def git(root: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    command = ["git", "-C", str(root), *identity, *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def write(root: Path, name: str, data: str | bytes) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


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


def found(line: str, file: str = "tools/x.py") -> list[str]:
    return paths.findings(line, file, frozenset())


@pytest.mark.parametrize(
    "line",
    [
        f"root = {DRIVE}/Us" + "ers/kim/{name}",
        f"root = {DRIVE}/" + "{name}/Rocket/Data",
        f"root = {DRIVE}/z/Rocket",
        "root = /ho" + "me/kim/<project>",
        "root = /ho" + "me/{user}/...",
    ],
)
def test_the_fixed_part_of_a_templated_absolute_path_is_judged(line: str):
    assert found(line), line
    assert found(line, "docs/x.md") or "{user}" in line


def test_a_template_with_only_invented_names_passes():
    assert found(f"out {DRIVE}/... file://" + "{host}{path}") == []
    assert found("open /tmp" + "/work/<x>/a", "tests/test_x.py") == []
    assert found(f"open {DRIVE}/work/<x>/a", "tests/test_x.py")
    assert found("drive /mnt/c" + "/... or /c" + "/...") == []
    assert found("drive /mnt/c" + "/Rocket/...")


def test_utf16_binary_empty_and_renamed_files_are_read_or_reported(public: Path, capsys):
    write(public, "wide.txt", f"id {GUID}\n".encode("utf-16"))
    write(public, "blob.bin", b"\x01\x00\x00\x00\xff\x00\x13")
    write(public, f"empty/{NUMBER}.txt", "")
    write(public, COM + "acmeinc.rocket/keep.txt", "")
    commit(public)
    git(public, "mv", "README.md", f"id {NUMBER}0.md")
    commit(public)
    assert run("--top", "20") == 1
    out = capsys.readouterr().out
    assert "guid wide.txt:1@" in out
    assert "unreadable blob.bin" in out
    assert f"number empty/{NUMBER}.txt:0" in out
    assert "revdns " + COM + "acmeinc.rocket/keep.txt:0" in out
    assert f"number id {NUMBER}0.md:0" in out


def test_an_allowed_file_is_counted(public: Path, capsys):
    write(public, "blob.bin", b"\x01\x00\x00\x00\xff\x00\x13")
    write(public, ".scrub-allowlist", f"file:blob.bin # {ALLOW} invented test image\n")
    write(public, "a.txt", f"{GUID} {ALLOW} vendor shader\n")
    assert run() == 0
    assert capsys.readouterr().out == "allowed: 2\n"


def test_removed_staged_and_message_data_is_found(public: Path, capsys):
    write(public, "a.txt", f"{GUID}\n")
    commit(public)
    write(public, "a.txt", "clean\n")
    commit(public, f"drop the id of app {NUMBER}")
    write(public, "staged.txt", f"{NUMBER}1\n")
    git(public, "add", "staged.txt")
    write(public, "staged.txt", "clean\n")
    assert run() == 1
    out = capsys.readouterr().out
    assert "guid a.txt:1@" in out
    assert "number commit-message.md:1@" in out
    assert f"number staged.txt:1 {NUMBER}1" in out


def test_a_later_allow_covers_the_committed_line(public: Path, capsys):
    write(public, "a.txt", f"{GUID}\n")
    commit(public)
    write(public, "a.txt", f"{GUID}  # {ALLOW} vendor shader\n")
    commit(public)
    assert run() == 0
    assert capsys.readouterr().out.startswith("allowed: ")


def test_underscore_and_field_names_are_words():
    assert {"rocketDock", "m_PadSpeed", "PadSpeed"} <= words.words("_rocketDock = m_PadSpeed;")


def test_words_match_whatever_their_case(public: Path, tmp_path: Path, capsys):
    game = make(tmp_path / "game", {"a.cs": "int _zorblaxDock;\n"})
    write(public, "a.txt", "ZorblaxDock\n")
    assert run("--source", str(game)) == 1
    assert "word ZorblaxDock x1 a.txt:1" in capsys.readouterr().out


def test_an_own_embedded_package_is_not_a_vendor(public: Path, tmp_path: Path):
    settings = (
        "  companyName: Acme\n  applicationIdentifier:\n    Standalone: " + COM + "zeta.game\n"
    )
    files = {
        "ProjectSettings/ProjectSettings.asset": settings,
        "Packages/engine/package.json": json.dumps({"name": COM + "zeta.engine"}),
        "Packages/engine/a.cs": "ZorblaxEngine\n",
    }
    game = make(tmp_path / "game", files)
    write(public, "a.txt", "ZorblaxEngine\n")
    assert run("--source", str(game)) == 1


def test_without_any_own_identity_nothing_is_a_vendor(tmp_path: Path):
    manifest = tmp_path / "package.json"
    manifest.write_text(json.dumps({"name": COM + "acmeinc.kit"}), encoding="utf-8")
    assert words.is_other_vendor(manifest, set()) is False


def test_a_word_two_private_sources_share_blocks(public: Path, tmp_path: Path):
    first = make(tmp_path / "one", {"a.py": "load_zorblax_tree = 1\n"}, "acme/one")
    second = make(tmp_path / "two", {"a.py": "load_zorblax_tree = 2\n"}, "other/two")
    write(public, "a.txt", "load_zorblax_tree\n")
    assert run("--source", str(first), str(second)) == 1


def test_a_source_must_be_a_readable_repo_root(public: Path, tmp_path: Path, capsys):
    empty = make(tmp_path / "empty zorblax", {})
    nested = make(tmp_path / "whole zorblax", {"sub/a.txt": "x\n"})
    broken = make(tmp_path / "broken zorblax", {"a.txt": "ZorblaxDock\n"})
    sha = git(broken, "rev-parse", "HEAD:a.txt").strip()
    loose = broken / ".git" / "objects" / sha[:2] / sha[2:]
    loose.chmod(0o600)
    loose.unlink()
    write(public, "a.txt", "ZorblaxDock\n")
    for source in (empty, nested / "sub", broken):
        assert run("--source", str(source)) == 2, source.name
        error = capsys.readouterr().err
        assert "source-1" in error and "zorblax" not in error.lower(), error


def test_no_failure_prints_a_source_path(public: Path, tmp_path: Path, monkeypatch, capsys):
    game = make(tmp_path / "zorblax game", {"a.txt": "x\n"})

    def boom(*_args, **_kwargs):
        raise OSError(f"cannot open {game}")

    monkeypatch.setattr(words.Source, "third_party", boom)
    write(public, "a.txt", "x\n")
    assert run("--source", str(game)) == 2
    assert "zorblax" not in capsys.readouterr().err


def test_kind_exempts_grammar_names_in_astgrep_rulebooks_only(public: Path, tmp_path: Path, capsys):
    game = make(tmp_path / "game", {"a.cs": "zorblax_node\n"})
    write(public, "rules/a.yml", "language: csharp\nrule:\n  kind: zorblax_node\n")
    assert run("--source", str(game)) == 0
    write(public, "settings.yml", "kind: zorblax_node\n")
    assert run("--source", str(game)) == 1
    assert "word zorblax_node x1 settings.yml:1" in capsys.readouterr().out


def test_digits_of_a_short_commit_id_are_not_a_number():
    assert "number" not in [kind for kind, _text in detect.literals("from 30b" + "689" + "24")]


def test_strings_of_nested_calls_are_not_joined():
    assert found('p = Path(os.environ.get("SOME_HOME") or Path.home() / ".cache")') == []


@pytest.mark.parametrize("suffix", ["L", "u", "UL", "n", "m"])
def test_numbers_with_a_suffix_or_a_name_prefix_are_found(suffix: str):
    for line in (f"id = {NUMBER}{suffix};", f"depot{NUMBER}"):
        assert NUMBER in [text for kind, text in detect.literals(line) if kind == "number"], line


def test_quotes_pair_correctly_after_a_short_string():
    line = 'x["id"] = "Zorblax Dock"'
    assert "Zorblax Dock" in [text for _kind, text in detect.literals(line)]
    assert "Assets/Rocket" in found('x = "" + "Assets/Rocket"')


@pytest.mark.parametrize(
    "line",
    [
        'p = os.path.join("Assets", "Rocket")',
        'p = os.path.join(root, "Rocket", "Data")',
        'p = root.joinpath("Rocket", "Data")',
        'p = Path(root, "Rocket") / "Data"',
        'p = Path("Assets/Rocket") / name',
        'p = os.path.join("' + DRIVE + '\\\\", "Rocket")',
        'p = Path("/") / "ho' + 'me" / "kim"',
    ],
)
def test_joined_paths_are_found(line: str):
    assert found(line), line


def test_attribute_access_in_code_is_not_a_host():
    def hosts(line: str, suffix: str) -> list[str]:
        return [text for kind, text in detect.literals(line, suffix) if kind == "host"]

    for line in ("x = args" + ".dev", "if record" + ".info:", "return other" + ".app"):
        assert hosts(line, ".py") == [], line
    named = "buildbox" + ".acmeinc" + ".net"
    for line, suffix in (
        (f'url = "{named}"', ".py"),
        (f"# ask {named}", ".py"),
        (f"see {named} for the logs", ".py"),
        (f"host: {named}", ".yml"),
    ):
        assert hosts(line, suffix) == [named], line


def test_words_of_installed_tools_are_vendor(public: Path, tmp_path: Path, monkeypatch):
    write(tmp_path, "tool docs/git-zorblax.html", "zorblax-tree\n")
    monkeypatch.setattr(words, "tool_folders", lambda: [tmp_path / "tool docs"])
    game = make(tmp_path / "game", {"a.sh": "git zorblax-tree\n"})
    write(public, "a.sh", "git zorblax-tree\n")
    assert run("--source", str(game)) == 0
