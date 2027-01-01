import io
import os
import random
import string
import subprocess
import sys

import pytest
import unity_common as common


def project(root, version="0000.0.0f0"):
    settings = root / "ProjectSettings"
    settings.mkdir(parents=True)
    (settings / "ProjectVersion.txt").write_text(
        f"m_EditorVersion: {version}\nm_EditorVersionWithRevision: {version} (abc)\n",
        encoding="utf-8",
    )
    return root


def test_missing_config_is_empty(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert common.load_config() == {}


def test_config_reads_the_unity_table(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "crepidoma.toml").write_text("[unity]\ntimeout = 5\n", encoding="utf-8")
    assert common.load_config() == {"timeout": 5}


def test_broken_config_is_a_usage_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "crepidoma.toml").write_text("[unity\n", encoding="utf-8")
    assert common.entry(lambda: len(common.load_config())) == 2
    assert "crepidoma.toml is not valid" in capsys.readouterr().out


def test_editor_version(tmp_path):
    assert common.editor_version(project(tmp_path)) == "0000.0.0f0"


def test_editor_version_missing_is_a_usage_error(tmp_path):
    with pytest.raises(common.UnityError):
        common.editor_version(tmp_path)


def test_safe_name_property():
    rng = random.Random(7)  # noqa: S311
    alphabet = string.ascii_letters + string.digits + "._- /\\:;\"'<>|*?\n"
    for _ in range(500):
        name = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 12)))
        try:
            assert common.safe_name(name) == name
        except common.UnityError:
            continue
        assert name and ".." not in name and not name.startswith(("-", "."))
        assert not set(name) & set("/\\:;\"'<>|*?\n")


def test_safe_ref_refuses_options():
    assert common.safe_ref("origin/main") == "origin/main"
    for bad in ("--output=x", "", "-O"):
        with pytest.raises(common.UnityError):
            common.safe_ref(bad)


def test_bounded_property():
    rng = random.Random(3)  # noqa: S311
    for _ in range(300):
        lines = ["x" * rng.randint(0, 400) for _ in range(rng.randint(0, 60))]
        shown = common.bounded(lines)
        assert len(shown) <= 20
        assert len("\n".join(shown).encode()) <= 1024
        if len(shown) < len(lines):
            assert "more lines" in shown[-1]


def test_durations_have_no_built_in_value():
    assert common.seconds(None, {}, "timeout") is None
    assert common.seconds(None, {"timeout": 3}, "timeout") == 3
    assert common.seconds(5, {"timeout": 3}, "timeout") == 5
    assert common.seconds(0, {"wait": 3}, "wait") == 0
    for bad in ("3", -1):
        with pytest.raises(common.UnityError):
            common.seconds(None, {"wait": bad}, "wait")


def test_file_arguments_stay_inside_the_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    project = tmp_path / "a game"
    (project / "Assets").mkdir(parents=True)
    (project / "Assets" / "A.cs").write_text("", encoding="utf-8")
    for given in ("a game/Assets/A.cs", "Assets\\A.cs", str(project / "Assets" / "A.cs")):
        assert common.inside_project(project, given) == "Assets/A.cs"
    with pytest.raises(common.UnityError):
        common.inside_project(project, "../other/A.cs")


def test_changed_files_joins_diff_and_untracked(tmp_path):
    calls = []

    def run(args, cwd=None):
        calls.append(args)
        return 0, "Assets/b.cs\0" if "diff" in args else "Assets/a.cs\0"

    host = common.Host(run=run)
    assert common.changed_files(tmp_path, host) == ["Assets/a.cs", "Assets/b.cs"]
    assert common.changed_files(tmp_path, host, against="main") == ["Assets/a.cs", "Assets/b.cs"]
    assert all("--relative" in c for c in calls if "diff" in c)


def test_changed_files_reports_git_failure(tmp_path):
    host = common.Host(run=lambda args, cwd=None: (128, "fatal: no repo"))
    with pytest.raises(common.UnityError):
        common.changed_files(tmp_path, host)


def git(repo, *args):
    options = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    options += ["-c", "commit.gpgsign=false", "-c", "core.hooksPath=.no-hooks"]
    subprocess.run(["git", "-C", str(repo), *options, *args], check=True, capture_output=True)


def test_a_repo_without_commits_has_everything_changed(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "a.cs").write_text("a", encoding="utf-8")
    git(tmp_path, "add", "a.cs")
    (tmp_path / "b.cs").write_text("b", encoding="utf-8")
    assert common.changed_files(tmp_path, common.Host()) == ["a.cs", "b.cs"]


def test_against_counts_untracked_files_and_both_names_of_a_rename(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "old.cs").write_text("class Same {}\n" * 9, encoding="utf-8")
    git(tmp_path, "add", "old.cs")
    git(tmp_path, "commit", "-qm", "one")
    git(tmp_path, "mv", "old.cs", "new.cs")
    (tmp_path / "extra.cs").write_text("e", encoding="utf-8")
    wanted = ["extra.cs", "new.cs", "old.cs"]
    assert common.changed_files(tmp_path, common.Host(), against="HEAD") == wanted
    assert common.changed_files(tmp_path, common.Host()) == wanted


@pytest.mark.parametrize(
    ("platform", "env", "tail"),
    [
        ("linux", {}, ".cache"),
        ("darwin", {}, "Library/Caches"),
        ("win32", {"LOCALAPPDATA": "local"}, "local"),
        ("linux", {"XDG_CACHE_HOME": "xdg"}, "xdg"),
    ],
)
def test_cache_is_per_user(tmp_path, platform, env, tail):
    env = {key: str(tmp_path / value) for key, value in env.items()}
    host = common.Host(env=env, platform=platform, home=tmp_path, uid=None)
    folder = common.scratch(host, tmp_path / "game")
    assert folder.is_dir() and folder.parent == tmp_path / tail / "crepidoma"
    if os.name == "posix":
        assert folder.stat().st_mode & 0o777 == 0o700


def test_a_relative_cache_variable_is_ignored(tmp_path):
    host = common.Host(env={"XDG_CACHE_HOME": "here"}, platform="linux", home=tmp_path)
    assert common.cache_root(host) == tmp_path / ".cache"


def test_a_cache_folder_of_another_user_is_refused(tmp_path):
    host = common.Host(env={}, platform="linux", home=tmp_path, uid=lambda: 424242)
    with pytest.raises(common.UnityError, match="another user"):
        common.scratch(host, tmp_path)


def test_a_piped_console_never_fails_on_a_character(monkeypatch):
    sink = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(sink, encoding="cp1252"))
    assert common.entry(lambda: common.emit(["za\u017c\u00f3\u0142\u0107 \u2192"]) or 0) == 0
    sys.stdout.flush()
    assert "\u2192".encode() in sink.getvalue()
