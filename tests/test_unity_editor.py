import json

import pytest
import unity_common as common
import unity_editor as editor

VERSION = "0000.0.0f0"


def install(root, platform, version=VERSION):
    path = editor.executable(root, version, platform)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("platform", "tail"),
    [
        ("win32", "Editor/Unity.exe"),
        ("darwin", "Unity.app/Contents/MacOS/Unity"),
        ("linux", "Editor/Unity"),
    ],
)
def test_executable_layout(tmp_path, platform, tail):
    path = editor.executable(tmp_path, VERSION, platform)
    assert path.as_posix().endswith(f"{VERSION}/{tail}")


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_found_under_a_root_from_env(tmp_path, platform):
    wanted = install(tmp_path / "hub", platform)
    host = common.Host(
        env={"UNITY_EDITOR_ROOT": str(tmp_path / "hub")}, platform=platform, home=tmp_path
    )
    assert editor.find_editor(VERSION, {}, host)[0] == wanted


def test_variable_names_are_config(tmp_path):
    wanted = install(tmp_path / "hub", "linux")
    host = common.Host(env={"EXAMPLE_ROOT": str(tmp_path / "hub")}, platform="linux", home=tmp_path)
    assert editor.find_editor(VERSION, {"editor_root_env": "EXAMPLE_ROOT"}, host)[0] == wanted
    own = tmp_path / "own"
    own.write_text("", encoding="utf-8")
    host.env = {"EXAMPLE_EDITOR": str(own)}
    assert editor.find_editor(VERSION, {"editor_env": "EXAMPLE_EDITOR"}, host)[0] == own


def test_linux_default_root_is_under_home(tmp_path):
    wanted = install(tmp_path / "Unity" / "Hub" / "Editor", "linux")
    host = common.Host(env={}, platform="linux", home=tmp_path)
    assert editor.find_editor(VERSION, {}, host)[0] == wanted


def test_hub_records_an_editor_installed_anywhere(tmp_path):
    wanted = install(tmp_path / "somewhere else", "linux")
    hub = tmp_path / "cfg" / "UnityHub"
    hub.mkdir(parents=True)
    record = {"data": [{"version": VERSION, "location": [str(wanted)]}]}
    (hub / "editors-v2.json").write_text(json.dumps(record), encoding="utf-8")
    host = common.Host(
        env={"XDG_CONFIG_HOME": str(tmp_path / "cfg")}, platform="linux", home=tmp_path
    )
    assert editor.find_editor(VERSION, {}, host)[0] == wanted


def test_a_unity_on_path_counts_only_when_its_version_matches(tmp_path):
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "Unity").write_text("", encoding="utf-8")
    asked = []

    def run(args, cwd=None, timeout=None):
        asked.append(args)
        return 0, VERSION

    host = common.Host(env={"PATH": str(folder)}, platform="linux", home=tmp_path, run=run)
    assert editor.find_editor(VERSION, {}, host)[0] == folder / "Unity"
    assert asked == [[str(folder / "Unity"), "-version"]]
    assert editor.find_editor("1111.1.1f1", {}, host)[0] is None
    host.env = {"PATH": "."}
    assert editor.find_editor(VERSION, {}, host)[0] is None and len(asked) == 2


def test_windows_default_root_uses_program_files(tmp_path):
    wanted = install(tmp_path / "pf" / "Unity" / "Hub" / "Editor", "win32")
    host = common.Host(env={"ProgramFiles": str(tmp_path / "pf")}, platform="win32", home=tmp_path)
    assert editor.find_editor(VERSION, {}, host)[0] == wanted


def test_hub_secondary_install_path(tmp_path):
    wanted = install(tmp_path / "second", "linux")
    hub = tmp_path / ".config" / "UnityHub"
    hub.mkdir(parents=True)
    (hub / "secondaryInstallPath.json").write_text(
        json.dumps(str(tmp_path / "second")), encoding="utf-8"
    )
    host = common.Host(env={}, platform="linux", home=tmp_path)
    assert editor.find_editor(VERSION, {}, host)[0] == wanted


def test_override_wins_and_a_missing_override_does_not_fall_back(tmp_path):
    install(tmp_path / "Unity" / "Hub" / "Editor", "linux")
    own = tmp_path / "own"
    own.write_text("", encoding="utf-8")
    host = common.Host(env={"UNITY_EDITOR": str(own)}, platform="linux", home=tmp_path)
    assert editor.find_editor(VERSION, {}, host)[0] == own
    host.env = {"UNITY_EDITOR": str(tmp_path / "gone")}
    assert editor.find_editor(VERSION, {}, host) == (None, [tmp_path / "gone"])
    host.env = {}
    assert editor.find_editor(VERSION, {"editor": str(own)}, host)[0] == own


def test_missing_editor_lists_versions(tmp_path, capsys, monkeypatch):
    install(tmp_path / "hub", "linux", "1111.1.1f1")
    settings = tmp_path / "ProjectSettings"
    settings.mkdir()
    (settings / "ProjectVersion.txt").write_text(f"m_EditorVersion: {VERSION}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    host = common.Host(
        env={"UNITY_EDITOR_ROOT": str(tmp_path / "hub")}, platform="linux", home=tmp_path
    )
    assert editor.main([], host) == 2
    out = capsys.readouterr().out
    assert "editor=missing" in out and "1111.1.1f1" in out
    assert "--unity PATH or set UNITY_EDITOR" in out
    assert editor.main(["--unity-version", "1111.1.1f1"], host) == 0
    assert "version=1111.1.1f1" in capsys.readouterr().out
    assert editor.main(["--unity-version", "../x"], host) == 2
