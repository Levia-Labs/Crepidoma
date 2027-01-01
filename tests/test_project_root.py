"""Project discovery works for any folder layout and refuses to guess."""

import subprocess
from pathlib import Path

import pytest
from project_root import MARKERS, RootError, config_table, find_root


def make_repo(top: Path) -> Path:
    top.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(top)], check=True)
    return top


def add_project(folder: Path, kind: str = "unity") -> Path:
    marker = folder / MARKERS[kind][0].replace("*", "Game")
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("x", encoding="utf-8")
    return folder


@pytest.mark.parametrize("kind", sorted(MARKERS))
@pytest.mark.parametrize("where", [".", "client", "deep/er/My Gäme"])
def test_finds_the_only_project_in_any_layout(tmp_path: Path, kind: str, where: str) -> None:
    top = make_repo(tmp_path / "a repo")
    root = add_project(top / where, kind)
    assert find_root(kind, top) == root.resolve()


def test_a_subfolder_of_the_project_finds_it(tmp_path: Path) -> None:
    top = make_repo(tmp_path)
    add_project(top / "one")
    inner = add_project(top / "two") / "Some" / "Folder"
    inner.mkdir(parents=True)
    assert find_root("unity", inner) == (top / "two").resolve()


def test_several_projects_need_a_choice(tmp_path: Path) -> None:
    top = make_repo(tmp_path)
    add_project(top / "one")
    add_project(top / "two")
    with pytest.raises(RootError, match=r"2 unity projects \(one, two\); pass --project"):
        find_root("unity", top)
    assert find_root("unity", top, "two") == (top / "two").resolve()
    (top / "crepidoma.toml").write_text('[roots]\nunity = "one"\n', encoding="utf-8")
    assert find_root("unity", top) == (top / "one").resolve()
    assert find_root("unity", top, "two") == (top / "two").resolve()


def test_ignored_folders_do_not_count(tmp_path: Path) -> None:
    top = make_repo(tmp_path)
    (top / ".gitignore").write_text("cache/\n", encoding="utf-8")
    add_project(top / "cache")
    root = add_project(top / "game")
    assert find_root("unity", top) == root.resolve()


def test_missing_project_names_the_argument_and_key(tmp_path: Path) -> None:
    top = make_repo(tmp_path)
    with pytest.raises(RootError, match=r"--root DIR or set go under \[roots\]"):
        find_root("go", top, flag="--root")
    with pytest.raises(RootError, match=r"--project: no go\.mod under nowhere"):
        find_root("go", top, "nowhere")


def test_config_table_is_optional_and_checked(tmp_path: Path) -> None:
    top = make_repo(tmp_path)
    assert config_table(top, "unity") == {}
    (top / "crepidoma.toml").write_text("unity = 1\n", encoding="utf-8")
    with pytest.raises(RootError, match="must be a table"):
        config_table(top, "unity")
    (top / "crepidoma.toml").write_text("[unity\n", encoding="utf-8")
    with pytest.raises(RootError, match="not valid UTF-8 TOML"):
        config_table(top, "unity")


def test_config_accepts_a_byte_order_mark_and_reports_other_encodings(tmp_path: Path) -> None:
    top = make_repo(tmp_path)
    (top / "crepidoma.toml").write_bytes(b"\xef\xbb\xbf[unity]\nwait = 1\n")
    assert config_table(top, "unity") == {"wait": 1}
    (top / "crepidoma.toml").write_bytes(b'[unity]\nname = "\xe9"\n')
    with pytest.raises(RootError, match="not valid UTF-8 TOML"):
        config_table(top, "unity")


def test_a_project_file_counts_only_without_a_solution(tmp_path: Path) -> None:
    top = make_repo(tmp_path)
    (top / "lib").mkdir()
    (top / "lib" / "Lib.csproj").write_text("x", encoding="utf-8")
    assert find_root("dotnet", top) == (top / "lib").resolve()
    add_project(top / "app", "dotnet")
    assert find_root("dotnet", top) == (top / "app").resolve()


def test_inherited_git_variables_do_not_move_the_listing(tmp_path: Path, monkeypatch) -> None:
    top = make_repo(tmp_path / "mine")
    add_project(top / "client")
    other = make_repo(tmp_path / "other")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    assert find_root("unity", top) == (top / "client").resolve()
