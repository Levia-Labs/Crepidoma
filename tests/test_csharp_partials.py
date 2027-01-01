"""csharp:partials: scattered parts and limits, in a Unity project and a plain .NET one."""

from __future__ import annotations

import csharp_partials
import pytest


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def part(namespace="Game", name="Box", body=""):
    return f"namespace {namespace}\n{{\n    public partial class {name}\n    {{\n{body}    }}\n}}\n"


# (project folder, source folder, how an assembly is declared there)
LAYOUTS = [
    ("", "Assets/Code", "unity"),
    ("apps/My Client", "Assets/Über Stuff", "unity"),
    ("tooling", "lib", "dotnet"),
]


@pytest.fixture(params=LAYOUTS, ids=["root", "nested", "dotnet"])
def project(request, tmp_path, monkeypatch):
    folder, source, kind = request.param
    root = tmp_path / folder
    if kind == "unity":
        put(root, "ProjectSettings/ProjectVersion.txt")
    else:
        put(root, "Game.sln", 'Project = "A.csproj"')
    monkeypatch.chdir(tmp_path)

    def assembly(under, name):
        if kind == "unity":
            put(root, f"{under}/{name}.asmdef", f'{{"name": "{name}"}}')
        else:
            put(root, f"{under}/{name}.csproj", "<Project />")

    def run(*args):
        return csharp_partials.main(["--project", folder or ".", *args])

    return root, source, assembly, run


def test_parts_together_pass_and_are_counted(project, capsys):
    root, source, _, run = project
    put(root, f"{source}/Box.cs", part())
    put(root, f"{source}/Box.Draw.cs", part())

    assert run() == 0
    assert "0 findings; 1 partial types in 2 parts" in capsys.readouterr().out


def test_parts_in_two_folders(project, capsys):
    root, source, _, run = project
    put(root, f"{source}/Box.cs", part())
    put(root, f"{source}/Draw/Box.Draw.cs", part())

    assert run() == 1
    assert "Game.Box: parts in 2 folders" in capsys.readouterr().out


def test_parts_in_two_assemblies(project, capsys):
    root, source, assembly, run = project
    assembly(f"{source}/One", "One")
    assembly(f"{source}/Two", "Two")
    put(root, f"{source}/One/Box.cs", part())
    put(root, f"{source}/Two/Box.cs", part())

    assert run() == 1
    assert "Game.Box: parts in assemblies One, Two" in capsys.readouterr().out


def test_stray_namespace(project, capsys):
    root, source, _, run = project
    put(root, f"{source}/Box.cs", part())
    put(root, f"{source}/Box.Draw.cs", part("Game.Drawing"))

    assert run() == 1
    assert "Box: parts in namespaces Game, Game.Drawing" in capsys.readouterr().out


def test_two_whole_types_of_one_name_pass(project):
    root, source, _, run = project
    for space in ("A", "B"):
        put(root, f"{source}/{space}.cs", part(space))
        put(root, f"{source}/{space}.Rest.cs", part(space))

    assert run() == 0


def test_limits_from_arguments(project, capsys):
    root, source, _, run = project
    put(root, f"{source}/Box.cs", part(body="        int a;\n"))
    put(root, f"{source}/Box.Draw.cs", part(body="        int b;\n"))

    assert run("--max-parts", "2", "--max-lines", "8") == 0
    assert run("--max-parts", "1", "--max-lines", "7") == 1
    out = capsys.readouterr().out
    assert "2 parts, limit 1" in out and "8 lines, limit 7" in out


def test_limit_from_config_and_argument_wins(project, tmp_path):
    root, source, _, run = project
    put(tmp_path, "crepidoma.toml", "[csharp]\nmax_parts = 1\n")
    put(root, f"{source}/Box.cs", part())
    put(root, f"{source}/Box.Draw.cs", part())

    assert run() == 1
    assert run("--max-parts", "0") == 0


def test_no_source_is_not_a_pass(project, capsys):
    _, _, _, run = project

    assert run() == 3
    assert "nothing checked" in capsys.readouterr().err
