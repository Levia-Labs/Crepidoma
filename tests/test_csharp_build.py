from __future__ import annotations

import random
import subprocess

import csharp_build
import pytest


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


SOLUTION = 'Project = "A.csproj"'


@pytest.fixture
def game(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    put(tmp_path, "ProjectSettings/ProjectVersion.txt")
    (tmp_path / "Assets").mkdir()
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def dotnet(monkeypatch):
    calls = []
    answer = [0, ""]

    def fake(root, args, given=None):
        calls.append(args)
        return subprocess.CompletedProcess(args, answer[0], answer[1], "")

    monkeypatch.setattr(csharp_build, "dotnet", fake)
    return calls, answer


def test_errors_read_back_from_any_msbuild_line(tmp_path):
    rng = random.Random(5)  # noqa: S311 - seeded test data
    words = ["a", "Widget", "x y", "(z)", "'[q]'", "1", ":"]
    for _ in range(300):
        path = (
            "/".join(rng.choice(["Assets", "My Game", "v(2)"]) for _ in range(rng.randrange(1, 4)))
            + "/A.cs"
        )
        line, code = rng.randrange(1, 999), f"CS{rng.randrange(1, 999):04d}"
        message = " ".join(rng.choice(words) for _ in range(rng.randrange(1, 6)))
        at = f"{tmp_path / path}({line},{rng.randrange(1, 80)})"
        text = f"{at}: error {code}: {message} [{tmp_path}/G.csproj]"
        assert csharp_build.errors(text, tmp_path) == [f"{path}({line}): {code} {message}"]


def test_errors_without_a_line_and_repeats(tmp_path):
    text = (
        "MSBUILD : error MSB1009: Project file does not exist.\n" * 2 + "warning CS0168: unused\n"
    )
    assert csharp_build.errors(text, tmp_path) == ["MSBUILD: MSB1009 Project file does not exist."]


def test_builds_the_one_solution(game, dotnet, capsys):
    put(game, "Game.sln", SOLUTION)
    assert csharp_build.main([]) == 0
    assert dotnet[0][0][:2] == ["build", "Game.sln"]
    assert capsys.readouterr().out == "build ok: Game.sln\n"


def test_solution_named_like_the_folder_wins(game, dotnet):
    put(game, "Other.sln", SOLUTION)
    put(game, f"{game.name}.sln", SOLUTION)
    assert csharp_build.main([]) == 0
    assert dotnet[0][0][1] == f"{game.name}.sln"


def test_config_names_what_to_build(game, dotnet):
    put(game, "A.csproj")
    put(game, "B.csproj")
    put(game, "crepidoma.toml", '[csharp]\nprojects = ["A.csproj", "B.csproj"]\n')
    assert csharp_build.main([]) == 0
    assert [call[1] for call in dotnet[0]] == ["A.csproj", "B.csproj"]


def test_which_solution_is_a_usage_question(game, dotnet, capsys):
    put(game, "One.sln", SOLUTION)
    put(game, "Two.sln", SOLUTION)
    assert csharp_build.main([]) == 2
    assert "One.sln" in capsys.readouterr().err


def test_no_project_files_is_not_now(game, dotnet, capsys):
    assert csharp_build.main([]) == 3
    assert "Regenerate project files" in capsys.readouterr().err


@pytest.mark.parametrize("target", ["-p:X=1.sln", "../Game.sln", "Missing.sln", "Game.txt"])
def test_targets_are_project_files_in_the_repository(game, dotnet, target):
    put(game, "Game.txt")
    assert csharp_build.main(["--", target]) == 2
    assert not dotnet[0]


def test_many_errors_stay_inside_the_receipt(game, dotnet, capsys):
    put(game, "Game.sln", SOLUTION)
    dotnet[1][:] = [
        1,
        "".join(f"{game}/Assets/A.cs({i},1): error CS0103: no x{i}\n" for i in range(1, 60)),
    ]
    assert csharp_build.main(["--report", "errors.txt"]) == 1
    out = capsys.readouterr().out
    assert "Assets/A.cs(1): CS0103 no x1" in out and "59 error(s)" in out
    assert len(out.splitlines()) <= 20 and len(out.encode()) <= 1024
    assert "no x59" in (game / "errors.txt").read_text(encoding="utf-8")


def test_failure_without_error_lines_keeps_the_tail(game, dotnet, capsys):
    put(game, "Game.sln", SOLUTION)
    dotnet[1][:] = [1, "something odd\n"]
    assert csharp_build.main([]) == 1
    assert "something odd" in capsys.readouterr().out


@pytest.mark.parametrize("folder", ["", "my src/app"])
def test_one_project_file_and_no_solution_is_built(tmp_path, monkeypatch, dotnet, folder):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    put(tmp_path / folder, "Solo.csproj")
    monkeypatch.chdir(tmp_path)
    assert csharp_build.main([]) == 0
    assert dotnet[0][0][:2] == ["build", "Solo.csproj"]


def test_several_project_files_still_need_a_choice(game, dotnet, capsys):
    put(game, "A.csproj")
    put(game, "B.csproj")
    assert csharp_build.main([]) == 2
    assert "A.csproj, B.csproj" in capsys.readouterr().err
    assert not dotnet[0]
