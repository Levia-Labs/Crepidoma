"""Gaps a review reproduced: names, pushed refs, the denylist, submodules and short listings."""

import json
import os
import random
import subprocess
from pathlib import Path

import denylist
import pytest
import scrub_hidden
import scrub_hidden_names as naming
import scrub_hidden_paths as paths
import scrub_hidden_report as reporting
import scrub_hidden_words as words

COM = "com."


def git(root: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    command = ["git", "-C", str(root), "-c", "protocol.file.allow=always", *identity, *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def write(root: Path, name: str, text: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8", newline="\n")


def commit(root: Path, message: str = "x") -> None:
    git(root, "add", "-A")
    git(root, "commit", "-qm", message, "--allow-empty")


def make(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    for name, text in files.items():
        write(root, name, text)
    commit(root)
    return root


@pytest.fixture
def bare(tmp_path: Path, monkeypatch) -> Path:
    """A public repo without a denylist, on a branch."""
    for variable in ("TO_REF", "REMOTE_NAME", "REMOTE_URL"):
        monkeypatch.delenv(f"PRE_COMMIT_{variable}", raising=False)
    root = make(tmp_path / "public repo", {".gitignore": ".scrub-denylist\n"})
    git(root, "checkout", "-qb", "feat")
    monkeypatch.chdir(root)
    return root


@pytest.fixture
def public(bare: Path) -> Path:
    write(bare, ".scrub-denylist", "PlughXyzzy\n")
    return bare


def run(*args: str) -> int:
    return scrub_hidden.main(["--base", "main", *args])


def game(root: Path, extra: dict[str, str]) -> Path:
    settings = "  productName: Zorblax\n"
    source = make(root, {"ProjectSettings/ProjectSettings.asset": settings, ".gitignore": "dep*\n"})
    for name, text in extra.items():
        write(source, name, text)
    return source


@pytest.mark.parametrize("file", ["node_modules/.package-lock.json", "node_modules/dep/index.js"])
def test_a_vendor_folder_never_downgrades_a_sources_own_name(
    public: Path, tmp_path: Path, file: str, capsys
):
    source = game(tmp_path / "grimble", {file: json.dumps({"name": "Zorblax"})})
    write(public, "a.txt", "the Zorblax thing\n")
    assert run("--source", str(source)) == 1
    assert "name a.txt:1 Zorblax" in capsys.readouterr().out


def test_only_a_single_dictionary_word_is_ordinary():
    assert naming.ordinary({"System", "test", "Zorblax"}) == {"System", "test"}
    rng = random.Random(3)  # noqa: S311
    for _ in range(20):
        pair = rng.choice(["System", "test", "data"]), rng.choice(["Server", "file", "path"])
        name = rng.choice(["-", "_", " ", "."]).join(pair)
        assert naming.ordinary({name}) == set(), name


@pytest.mark.parametrize(
    "file",
    [
        ".package-lock.json",
        ".vite/deps.js",
        "dep-1.0.dist-info/direct_url.json",
        "__editable___dep_finder.py",
    ],
)
def test_metadata_about_the_source_is_not_vendor(tmp_path: Path, file: str):
    write(tmp_path / "vendor", file, '{"x": "quxle_flumwort"}\n')
    assert words.vendor_words([tmp_path / "vendor"], {"quxle_flumwort"}) == set()


def test_a_workspace_link_is_not_vendor(tmp_path: Path):
    write(tmp_path / "own", "index.js", "quxle_flumwort\n")
    (tmp_path / "vendor").mkdir()
    link = tmp_path / "vendor" / "linked"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(tmp_path / "own"), str(link))
    else:
        link.symlink_to(tmp_path / "own", target_is_directory=True)
    assert words.vendor_words([tmp_path / "vendor"], {"quxle_flumwort"}) == set()


def pushing(root: Path, tmp_path: Path, monkeypatch, url: str = "") -> None:
    """A remote with `main`, then the environment of a push that names `feat` only."""
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(root, "remote", "add", "origin", str(remote))
    git(root, "push", "-q", "origin", "main")
    monkeypatch.setenv("PRE_COMMIT_REMOTE_NAME", "origin")
    monkeypatch.setenv("PRE_COMMIT_REMOTE_URL", url or str(remote))
    monkeypatch.setenv("PRE_COMMIT_TO_REF", git(root, "rev-parse", "feat").strip())


@pytest.mark.parametrize("tagged", [False, True])
def test_every_ref_the_remote_lacks_is_read(
    public: Path, tmp_path: Path, monkeypatch, tagged, capsys
):
    pushing(public, tmp_path, monkeypatch)
    if tagged:
        git(public, "tag", "-a", "v1", "-m", "for PlughXyzzy", "main")
    else:
        git(public, "checkout", "-qb", "second")
        commit(public, "for PlughXyzzy")
        git(public, "checkout", "-q", "feat")
    assert run() == 1
    assert "PlughXyzzy" in capsys.readouterr().out


def test_a_remote_that_cannot_be_listed_names_the_command(
    public: Path, tmp_path: Path, monkeypatch, capsys
):
    pushing(public, tmp_path, monkeypatch, url=str(tmp_path / "gone.git"))
    assert run() == 2
    assert "task scrub:hidden -- --ref" in capsys.readouterr().err


@pytest.mark.parametrize("content", [None, "# only a comment\n"])
def test_a_given_denylist_must_hold_names(public: Path, tmp_path: Path, content, capsys):
    given = tmp_path / "given"
    if content:
        given.write_text(content, encoding="utf-8")
    assert run("--denylist", str(given)) == 2
    assert "denylist" in capsys.readouterr().err


def test_without_a_denylist_or_source_nothing_was_checked(bare: Path, capsys):
    assert run() == 2
    assert "nothing was checked" in capsys.readouterr().err


def test_a_source_without_a_denylist_is_said(bare: Path, tmp_path: Path, capsys):
    assert run("--source", str(game(tmp_path / "grimble", {}))) == 0
    assert "no denylist:" in capsys.readouterr().out


def test_the_ci_option_is_printed(bare: Path, capsys):
    assert run("--no-denylist") == 0
    assert "--no-denylist" in capsys.readouterr().out


def test_a_linked_worktree_uses_the_main_worktrees_denylist(
    public: Path, tmp_path: Path, monkeypatch, capsys
):
    other = tmp_path / "linked tree"
    git(public, "worktree", "add", "-q", "-b", "side", str(other))
    write(other, "a.txt", "PlughXyzzy\n")
    monkeypatch.chdir(other)
    assert run() == 1
    assert "PlughXyzzy" in capsys.readouterr().out


def with_submodule(tmp_path: Path) -> Path:
    library = make(tmp_path / "library", {"a.cs": "// vexel_snarfle_index\n"})
    source = make(tmp_path / "grimble", {"README.md": "x\n"})
    git(source, "submodule", "add", "-q", str(library), "nested lib")
    commit(source)
    return source


def test_a_sources_submodules_are_read(public: Path, tmp_path: Path, capsys):
    source = with_submodule(tmp_path)
    write(public, "a.txt", "vexel_snarfle_index\n")
    assert run("--source", str(source)) == 1
    assert "word vexel_snarfle_index" in capsys.readouterr().out


def test_a_submodule_not_checked_out_is_named(public: Path, tmp_path: Path, capsys):
    source = with_submodule(tmp_path)
    git(source, "submodule", "deinit", "-f", "nested lib")
    assert run("--source", str(source)) == 1
    out = capsys.readouterr().out
    assert "submodule not checked out" in out
    assert "source-1/nested lib" in out


def test_the_shrink_guard_compares_names_not_counts(tmp_path: Path, monkeypatch, capsys):
    out = tmp_path / "list"
    out.write_text(f"# x\nkept\nlostone\n{denylist.HAND}\n", encoding="utf-8")
    monkeypatch.setattr(denylist, "collect", lambda *_a, **_k: ["kept", "fresh"])
    assert denylist.main([str(tmp_path), "--out", str(out)]) == 1
    err = capsys.readouterr().err
    assert "line 3" in err
    assert "lostone" not in err


@pytest.mark.parametrize("count", [1, 2, 4, 8, 16])
def test_any_number_of_backslash_escapes(count: int):
    slash = "\\" * count
    drive = "Q" + ":" + slash + "Zorblax" + slash + "Dock"
    assert paths.findings(f'x = "{drive}"', "tool.py", frozenset()) == [drive]
    relative = "Assets" + slash + "Zorblax" + slash + "Dock"
    assert paths.findings(f'x = "{relative}"', "tool.py", frozenset())
    if count > 1:
        share = slash + "zorblax" + slash + "dock"
        assert paths.absolute_paths(f'x = "{share}"')


@pytest.mark.parametrize(
    "text", ["multipart/form-data", "macOS/Linux", "iOS/Android", "application/json"]
)
def test_mime_types_and_word_pairs_are_not_paths(text: str):
    assert paths.findings(f'x = "{text}"', "tool.py", frozenset()) == []


def finding(kind: str, text: str, line: int) -> reporting.Finding:
    return reporting.Finding(kind, "a.txt", line, text)


@pytest.mark.parametrize(
    "render", [reporting.summary, reporting.word_lines, reporting.name_review_lines]
)
def test_a_shortened_list_says_what_it_hides(render):
    found = [finding("word", f"literal{n // 2}", n) for n in range(10)]
    shown = render(found, 2)
    assert any("8 not shown" in row and "--report FILE" in row for row in shown)
    assert not any("not shown" in row for row in render(found[::2], 5))


def test_repeats_of_one_literal_count_as_hidden():
    found = [finding("number", "000000", n) for n in range(3)]
    assert "(2 not shown; --report FILE for all)" in reporting.summary(found, 5)[-1]
