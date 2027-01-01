"""Every csharp tool on invented layouts: at the repo root, nested with spaces, and plain .NET."""

from __future__ import annotations

import json
import subprocess

import csharp_build
import csharp_fmt
import csharp_layout
import csharp_room
import csharp_show
import csharp_statics
import csharp_where
import pytest

CODE = "public class Widget\n{\n    static int _count;\n}\n"
USE = "class Shelf\n{\n    void Add(Widget w) { }\n}\n"
# (project folder inside the repo, source folder inside the project, is a Unity project)
LAYOUTS = [
    ("", "Assets/Code", True),
    ("apps/My Client", "Assets/Über Stuff/Runtime", True),
    ("tooling", "lib", False),
]


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def make(repo, folder, source, unity):
    project = repo / folder if folder else repo
    if unity:
        put(project, "ProjectSettings/ProjectVersion.txt")
        csproj = "<Project>\n<AssemblyName>Assembly-CSharp</AssemblyName>\n</Project>\n"
        put(project, "Assembly-CSharp.csproj", csproj)
    put(project, "Game.sln", 'Project = "A.csproj"')
    put(project, f"{source}/Widget.cs", CODE)
    put(project, f"{source}/Shelf.cs", USE)
    put(project, "dotnet-tools.json", json.dumps({"tools": {"csharpier": {"version": "1.0.0"}}}))
    return project


@pytest.fixture(params=LAYOUTS, ids=["root", "nested", "dotnet"])
def layout(request, tmp_path, monkeypatch, tmp_path_factory):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path_factory.mktemp("cache")))
    folder, source, unity = request.param
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    project = make(tmp_path, folder, source, unity)
    put(tmp_path, "notes/design.md", "Widget\n")
    calls = []

    def dotnet(root, args, given=None):
        calls.append((root, args))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(csharp_build, "dotnet", dotnet)
    monkeypatch.setattr(csharp_fmt, "dotnet", dotnet)
    monkeypatch.chdir(tmp_path)  # run from the repository top, not the project
    return project, source, calls


def out(capsys, tool, *argv, code=0):
    assert tool.main(list(argv)) == code, capsys.readouterr().err
    return capsys.readouterr().out


def test_every_tool_finds_the_project(layout, capsys):
    project, source, calls = layout
    found = out(capsys, csharp_where, "Widget")
    assert f"{source}/Widget.cs:1" in found and f"{source}/Shelf.cs" in found
    assert "notes/design.md:1" in found
    assert out(capsys, csharp_show, "Widget.cs", "Widget").startswith(f"{source}/Widget.cs:1-4")
    assert f"{source}/Widget.cs: 4 lines" in out(capsys, csharp_room, "--cap", "10", "--warn", "9")
    assert f"{source}/Widget.cs:3 Widget._count" in out(capsys, csharp_statics, code=1)
    out(capsys, csharp_build)
    out(capsys, csharp_fmt, "check")
    assert [root for root, _ in calls] == [project.resolve()] * 2
    assert calls[0][1][:2] == ["build", "Game.sln"]


def test_source_folder_can_be_named(layout, capsys):
    project, source, _ = layout
    put(project, "extra/More.cs", "class More : Widget { }")
    narrowed = out(capsys, csharp_where, "Widget", "--root", str(project / source))
    assert "extra" not in narrowed
    assert csharp_where.main(["Widget", "--root", "nowhere"]) == 2


def test_two_projects_ask_which_one(tmp_path, monkeypatch, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name in ("one", "two"):
        make(tmp_path, name, "Assets", True)
    monkeypatch.chdir(tmp_path)
    assert csharp_where.main(["Widget"]) == 2
    assert "one, two" in capsys.readouterr().err
    assert "one" not in out(capsys, csharp_where, "Widget", "--project", "two").split("docs")[0]
    assert out(capsys, csharp_show, "two/Assets/Widget.cs", "1").startswith("Assets/Widget.cs:1-1")
    put(tmp_path, "crepidoma.toml", '[roots]\nunity = "one"\n')
    assert out(capsys, csharp_where, "Widget").startswith("declared (1)")


def test_no_project_is_a_usage_error(tmp_path, monkeypatch, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    assert csharp_where.main(["Widget"]) == 2
    assert "--project" in capsys.readouterr().err


def test_dotnet_is_taken_from_the_argument_or_the_sdk_variable(tmp_path, monkeypatch):
    for name in ("dotnet", "dotnet.exe"):
        put(tmp_path, f"sdk dir/{name}")
    chosen = str(tmp_path / "sdk dir" / "dotnet")
    assert csharp_layout.find_dotnet(chosen) == chosen
    monkeypatch.delenv("DOTNET_HOST_PATH", raising=False)
    monkeypatch.setenv("DOTNET_ROOT", str(tmp_path / "sdk dir"))
    assert csharp_layout.find_dotnet().startswith(str(tmp_path / "sdk dir"))
    with pytest.raises(csharp_layout.UsageError):
        csharp_layout.find_dotnet(str(tmp_path / "nothing"))
