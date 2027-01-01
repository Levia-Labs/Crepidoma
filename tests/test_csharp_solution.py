from __future__ import annotations

import os
import subprocess
from pathlib import Path

import csharp_build
import csharp_mirror
import pytest


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def guid(number):
    return f"{{00000000-0000-0000-abcd-{number:012d}}}"


def solution(*projects):
    """A generated solution, as editors write it: one block and two settings lines per project."""
    blocks = "".join(
        f'Project("{guid(0)}") = "{name}", "{path}", "{guid(i)}"\nEndProject\n'
        for i, (name, path) in enumerate(projects, 1)
    )
    settings = "".join(
        f"\t\t{guid(i)}.Debug|Any CPU.ActiveCfg = Debug|Any CPU\n"
        f"\t\t{guid(i).upper()}.Debug|Any CPU.Build.0 = Debug|Any CPU\n"
        for i in range(1, len(projects) + 1)
    )
    return (
        "Microsoft Visual Studio Solution File\n"
        f"{blocks}Global\n\tGlobalSection(ProjectConfigurationPlatforms) = postSolution\n"
        f"{settings}\tEndGlobalSection\nEndGlobal\n"
    )


TWICE = (
    ("Game.Checks", "Game.Checks.csproj"),
    ("Game", "Game.csproj"),
    ("Game", "Game.Player.csproj"),
    ("Tools", "My Tools\\Tools.csproj"),
)


@pytest.fixture
def game(tmp_path, monkeypatch):
    project = tmp_path / "my repo"
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    put(project, "ProjectSettings/ProjectVersion.txt")
    put(project, "Game.sln", solution(*TWICE))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache dir"))
    monkeypatch.chdir(project)
    return project


@pytest.fixture
def dotnet(monkeypatch):
    calls = []
    answer = [0, ""]

    def fake(root, args, given=None):
        calls.append((args[1], Path(root, args[1]).read_text(encoding="utf-8")))
        return subprocess.CompletedProcess(args, answer[0], answer[1], "")

    monkeypatch.setattr(csharp_build, "dotnet", fake)
    return calls, answer


def test_one_variant_per_name_is_built_from_the_cache(game, dotnet, capsys, tmp_path):
    before = (game / "Game.sln").read_bytes()
    assert csharp_build.main([]) == 0
    target, text = dotnet[0][0]
    assert Path(target).is_relative_to(tmp_path / "cache dir")
    assert "Game.Player.csproj" not in text and guid(3) not in text and guid(3).upper() not in text
    for number in (1, 2, 4):
        assert text.count(guid(number)) + text.count(guid(number).upper()) == 3
    assert str(game / "Game.csproj") in text and str(game / "My Tools" / "Tools.csproj") in text
    assert (game / "Game.sln").read_bytes() == before
    assert "left out Game.Player.csproj; --player selects" in capsys.readouterr().out


def test_player_variants_on_request(game, dotnet, capsys):
    assert csharp_build.main(["--player"]) == 0
    text = dotnet[0][0][1]
    assert "Game.Player.csproj" in text and str(game / "Game.csproj") not in text
    assert "left out Game.csproj" in capsys.readouterr().out


def test_unique_names_build_the_generated_solution(game, dotnet, tmp_path):
    put(game, "Game.sln", solution(("Game", "Game.csproj")))
    assert csharp_build.main([]) == 0
    assert dotnet[0][0][0] == "Game.sln"
    assert not (tmp_path / "cache dir").exists()
    assert csharp_build.main(["--player"]) == 2


def test_a_cache_folder_of_another_user_is_refused(game, dotnet, monkeypatch, capsys):
    monkeypatch.setattr(os, "getuid", lambda: 4242, raising=False)
    assert csharp_build.main([]) == 3
    assert "another user" in capsys.readouterr().err
    assert not dotnet[0]


@pytest.mark.parametrize("variable", ["XDG_CACHE_HOME", None])
def test_cache_folder_is_per_user(tmp_path, monkeypatch, variable):
    for name in ("XDG_CACHE_HOME", "LOCALAPPDATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(csharp_mirror.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(csharp_mirror.sys, "platform", "linux")
    if variable:
        monkeypatch.setenv(variable, str(tmp_path / "chosen"))
    base = tmp_path / ("chosen" if variable else ".cache")
    assert csharp_mirror.cache_dir() == base / "crepidoma" / "csharp"


def test_solution_file_errors_are_read(tmp_path):
    line = f'{tmp_path}/Game.sln : Solution file error MSB5004: Two projects named "Game".\n'
    assert csharp_build.errors(line, tmp_path) == ['Game.sln: MSB5004 Two projects named "Game".']


def test_the_first_error_line_survives_a_long_summary(game, dotnet, capsys):
    summary = "Build FAILED.\n    0 Warning(s)\n    1 Error(s)\n\n" + "Time Elapsed\n" * 6
    dotnet[1][:] = [1, f"odd tool: error while loading\n{summary}"]
    assert csharp_build.main([]) == 1
    assert capsys.readouterr().out.startswith("odd tool: error while loading\n")


def test_player_with_a_slnx_without_player_projects_is_a_usage_error(game, dotnet, capsys):
    put(game, "Other.slnx", '<Solution>\n  <Project Path="Game.csproj" />\n</Solution>\n')
    assert csharp_build.main(["Other.slnx", "--player"]) == 2
    assert "lists no player project" in capsys.readouterr().err and not dotnet[0]
    put(game, "Other.slnx", '<Solution>\n  <Project Path="Game.Player.csproj" />\n</Solution>\n')
    assert csharp_build.main(["Other.slnx", "--player"]) == 0
