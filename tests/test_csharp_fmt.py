from __future__ import annotations

import json
import subprocess

import csharp_fmt
import csharp_layout
import pytest


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def pin(root, version="1.0.1", rel=".config/dotnet-tools.json"):
    put(root, rel, json.dumps({"tools": {"csharpier": {"version": version}}}))


@pytest.fixture
def game(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    put(tmp_path, "ProjectSettings/ProjectVersion.txt")
    put(tmp_path, "Assets/Game/A.cs", "class A { }")
    put(tmp_path, "notes.md")
    put(tmp_path, "Assets/My Game/B.cs", "class B { }")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def dotnet(monkeypatch):
    calls = []
    answer = [0, "Formatted 2 files in 90ms.\n"]

    def fake(root, args, given=None):
        calls.append(args)
        return subprocess.CompletedProcess(args, answer[0], answer[1], "")

    monkeypatch.setattr(csharp_fmt, "dotnet", fake)
    return calls, answer


@pytest.mark.parametrize(
    ("argv", "version", "expected"),
    [
        (["format"], "1.0.1", ["csharpier", "format"]),
        (["check"], "1.0.1", ["csharpier", "check"]),
        (["format"], "0.30.6", ["csharpier"]),
        (["check"], "0.30.6", ["csharpier", "--check"]),
    ],
)
def test_command_follows_the_pinned_version(game, dotnet, argv, version, expected):
    pin(game, version)
    assert csharp_fmt.main(argv) == 0
    assert dotnet[0] == [[*expected, "Assets/Game/A.cs", "Assets/My Game/B.cs"]]


def test_named_files_with_spaces_and_root_manifest(game, dotnet):
    pin(game, rel="dotnet-tools.json")
    assert csharp_fmt.main(["format", "--files", "Assets/My Game/B.cs"]) == 0
    assert csharp_fmt.main(["format", "--files", "Assets/Game/A.cs notes.md"]) == 0
    assert [call[2:] for call in dotnet[0]] == [["Assets/My Game/B.cs"], ["Assets/Game/A.cs"]]


@pytest.mark.parametrize("files", ["../outside.cs", "--help.cs", "Assets/Nope.cs"])
def test_paths_that_cannot_be_formatted_are_refused(game, dotnet, files):
    pin(game)
    assert csharp_fmt.main(["format", f"--files={files}"]) == 2
    assert not dotnet[0]


def test_unpinned_formatter_says_how_to_pin_it(game, dotnet, capsys):
    assert csharp_fmt.main(["check"]) == 3
    assert "dotnet tool install csharpier" in capsys.readouterr().err


def test_unrestored_formatter_says_to_restore(game, dotnet, capsys):
    pin(game)
    dotnet[1][:] = [1, 'Run "dotnet tool restore" to make the "csharpier" command available.\n']
    assert csharp_fmt.main(["check"]) == 3
    assert "dotnet tool restore" in capsys.readouterr().err


def test_check_lists_unformatted_files_within_the_receipt(game, dotnet, capsys):
    pin(game)
    lines = [
        f"Error ./Assets/Game/F{i}.cs - Was not formatted.\n  ---- Expected\n" for i in range(40)
    ]
    dotnet[1][:] = [1, "".join(lines)]
    assert csharp_fmt.main(["check"]) == 1
    out = capsys.readouterr().out
    assert "Assets/Game/F0.cs: Was not formatted." in out
    assert "40 file(s)" in out and len(out.splitlines()) <= 20 and len(out.encode()) <= 1024


def test_unreadable_failure_keeps_its_last_lines(game, dotnet, capsys):
    pin(game)
    dotnet[1][:] = [1, "boom\n"]
    assert csharp_fmt.main(["format"]) == 1
    assert "boom" in capsys.readouterr().out


def test_missing_dotnet_names_the_flag_and_the_variable(game, monkeypatch, capsys):
    pin(game)
    for name in ("DOTNET_HOST_PATH", "DOTNET_ROOT", "PROGRAMFILES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(csharp_layout.shutil, "which", lambda name: None)
    monkeypatch.setattr(csharp_layout.Path, "home", lambda: game)
    assert csharp_fmt.main(["check"]) == 2
    assert "--dotnet PATH, set DOTNET_ROOT" in capsys.readouterr().err


def test_only_cs_files_are_passed_and_counted(game, dotnet, capsys):
    pin(game)
    put(game, "Assets/Game/data.xml", "<a/>")
    put(game, "Assets/Game/Game.csproj", "<Project />")
    put(game, "Assets/Game/obj/Debug/Made.cs", "class Made { }")
    dotnet[1][:] = [0, "Checked 2 files in 9ms.\n"]
    assert csharp_fmt.main(["check"]) == 0
    assert dotnet[0] == [["csharpier", "check", "Assets/Game/A.cs", "Assets/My Game/B.cs"]]
    assert capsys.readouterr().out == "fmt check ok: 2 .cs file(s)\n"


def test_many_files_are_split_below_the_command_line_limit(game, dotnet, capsys):
    pin(game)
    names = [f"Assets/Many/{'n' * 60}{i:04d}.cs" for i in range(900)]
    for name in names:
        put(game, name)
    dotnet[1][:] = [0, "Formatted 7 files in 9ms.\n"]
    assert csharp_fmt.main(["format", "--files", "Assets/Many Assets/Many"]) == 0
    calls = dotnet[0]
    assert len(calls) > 1 and [path for call in calls for path in call[2:]] == names
    assert all(len(subprocess.list2cmdline(call)) < 30000 for call in calls)
    assert capsys.readouterr().out == f"fmt format ok: {7 * len(calls)} .cs file(s)\n"
