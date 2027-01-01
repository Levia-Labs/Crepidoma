"""Stale projects build from synced copies in the user cache; the repository is not touched."""

from __future__ import annotations

import random
import subprocess
from pathlib import Path
from xml.etree import ElementTree

import csharp_build
import csharp_mirror
import pytest

GUID = "{{00000000-0000-0000-abcd-{:012d}}}"
PROJECT = """<?xml version="1.0" encoding="utf-8"?>
<Project DefaultTargets="Build"
    xmlns="http://schemas.microsoft.com/developer/msbuild/2003"> <!-- scrub:allow namespace URL -->
  <PropertyGroup>
    <AssemblyName>{name}</AssemblyName>
    <OutputPath>Temp\\Bin\\{name}\\</OutputPath>
  </PropertyGroup>
  <ItemGroup>
    <Reference Include="UnityEngine.CoreModule">
      <HintPath>Library\\Managed\\Core.dll</HintPath>
    </Reference>
    <Analyzer Include="Library\\Analyzers\\A.dll" />
    <None Include="Assets\\{name}\\{name}.asmdef" />
  </ItemGroup>
  <ItemGroup>
    <Compile Include="Assets\\{name}\\Old.cs" />
  </ItemGroup>
  <ItemGroup>
    <ProjectReference Include="Core.csproj" />
    <ProjectReference Include="..\\shared\\Shared.csproj" /> <!-- scrub:allow invented reference -->
  </ItemGroup>
  <Import Project="$(MSBuildToolsPath)\\Microsoft.CSharp.targets" />
  <Import Project="extra.targets" Condition="Exists('extra.targets')" />
</Project>
"""
LAYOUTS = [("", "repo"), ("apps/the client", "r;$(x) & y")]


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def snapshot(folder):
    return {p: p.read_bytes() for p in folder.rglob("*") if p.is_file() and ".git" not in p.parts}


def assembly(project, name, *scripts):
    put(project, f"Assets/{name}/{name}.asmdef", f'{{"name": "{name}"}}')
    for script in scripts:
        put(project, f"Assets/{name}/{script}")


def solution(*names):
    return "".join(
        f'Project("{GUID.format(0)}") = "{name}", "{name}.csproj", "{GUID.format(i)}"\nEndProject\n'
        for i, name in enumerate(names, 1)
    )


@pytest.fixture(params=LAYOUTS, ids=["root", "nested"])
def game(request, tmp_path, monkeypatch):
    folder, name = request.param
    repo = tmp_path / name
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    project = repo / folder if folder else repo
    put(project, "ProjectSettings/ProjectVersion.txt")
    assembly(project, "Core", "Old.cs")
    assembly(project, "Play", "New.cs")
    for each in ("Core", "Play"):
        put(project, f"{each}.csproj", PROJECT.format(name=each))
    put(project, "Game.sln", solution("Core", "Play"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache dir"))
    monkeypatch.chdir(project)
    return project


@pytest.fixture
def cache(tmp_path):
    return tmp_path / "cache dir"


@pytest.fixture
def dotnet(monkeypatch):
    calls = []
    answer = [0, ""]

    def fake(root, args, given=None):
        target = Path(root, args[1])
        calls.append(target)
        output = answer[1].replace("{at}", str(target.parent))
        return subprocess.CompletedProcess(args, answer[0], output, "")

    monkeypatch.setattr(csharp_build, "dotnet", fake)
    return calls, answer


def includes(csproj, tag, attribute="Include"):
    tree = ElementTree.parse(csproj)  # noqa: S314 - written by the test or the tool
    return [e.get(attribute) for e in tree.iter() if e.tag.split("}")[-1] == tag]


def unescaped(value):
    for code, char in (("%3B", ";"), ("%24", "$"), ("%40", "@"), ("%27", "'"), ("%25", "%")):
        value = value.replace(code, char)
    return Path(value.replace("\\", "/"))


def test_stale_projects_build_from_copies_and_the_repository_is_untouched(
    game, dotnet, cache, capsys
):
    before = snapshot(game)
    assert csharp_build.main([]) == 0
    assert snapshot(game) == before
    built = dotnet[0][0]
    assert built.is_relative_to(cache) and built.suffix == ".sln"
    copy = built.parent / "Play.csproj"
    listed = built.read_text(encoding="utf-8")
    assert str(copy) in listed and str(built.parent / "Core.csproj") in listed
    assert [unescaped(v) for v in includes(copy, "Compile")] == [game / "Assets/Play/New.cs"]
    assert unescaped(includes(copy, "Analyzer")[0]) == game / "Library/Analyzers/A.dll"
    assert unescaped(includes(copy, "None")[0]) == game / "Assets/Play/Play.asmdef"
    assert includes(copy, "Reference") == ["UnityEngine.CoreModule"]
    hint = ElementTree.parse(copy).find(".//{*}HintPath").text  # noqa: S314 - written by the tool
    assert unescaped(hint) == game / "Library/Managed/Core.dll"
    own, other = includes(copy, "ProjectReference")
    assert own == "Core.csproj" and unescaped(other).parts[-2:] == ("shared", "Shared.csproj")
    assert unescaped(other).is_absolute()
    imports = includes(copy, "Import", "Project")
    assert imports[0] == "$(MSBuildToolsPath)\\Microsoft.CSharp.targets"
    assert unescaped(imports[1]) == game / "extra.targets"
    condition = includes(copy, "Import", "Condition")[1]
    assert (
        unescaped(condition.removeprefix("Exists('").removesuffix("')")) == game / "extra.targets"
    )
    assert "<OutputPath>Temp\\Bin\\Play\\</OutputPath>" in copy.read_text(encoding="utf-8-sig")
    assert "1 stale csproj built from synced copies" in capsys.readouterr().out


def test_directory_build_files_stop_at_the_copies(game, dotnet, cache):
    put(game.parent, "Directory.Build.props", "<Project />\n")
    put(game, "Directory.Build.rsp", "-p:A=1\n")
    assert csharp_build.main([]) == 0
    work = dotnet[0][0].parent
    assert work.parent == cache / "crepidoma" / "csharp"
    for name in csharp_mirror.SEARCHED:
        assert (work / name).is_file(), name
    props = (work / "Directory.Build.props").read_text(encoding="utf-8")
    ElementTree.fromstring(props)  # noqa: S314 - written by the tool under test
    assert "Directory.Build.props" in props and "<BaseIntermediateOutputPath>obj" in props
    assert "Import" not in (work / "Directory.Build.targets").read_text(encoding="utf-8")
    rsp = (work / "Directory.Build.rsp").read_text(encoding="utf-8")
    assert rsp == f'@"{game / "Directory.Build.rsp"}"\n'


def test_errors_in_copies_are_reported_at_the_repository_path(game, dotnet, capsys):
    dotnet[1][:] = [1, "{at}/Play.csproj(3,1): error MSB4025: broken\n"]
    assert csharp_build.main([]) == 1
    assert capsys.readouterr().out.startswith("Play.csproj(3): MSB4025 broken\n")


def test_a_csproj_target_is_built_from_its_copy(game, dotnet, cache):
    assert csharp_build.main(["Play.csproj"]) == 0
    assert dotnet[0][0].is_relative_to(cache) and dotnet[0][0].name == "Play.csproj"


def test_a_slnx_points_at_the_copies(game, dotnet):
    paths = '<Project Path="Play.csproj" />\n  <Project Path="../x/Far.csproj" />'
    put(game, "Game.slnx", f"<Solution>\n  {paths}\n</Solution>\n")
    assert csharp_build.main(["Game.slnx"]) == 0
    built = dotnet[0][0]
    own, far = includes(built, "Project", "Path")
    assert Path(own) == built.parent / "Play.csproj"
    assert Path(far).is_absolute() and built.suffix == ".slnx"


@pytest.mark.parametrize("how", ["flag", "config"])
def test_sync_updates_the_files_in_place_on_request(game, dotnet, cache, capsys, how):
    if how == "config":
        put(game, "crepidoma.toml", "[csharp]\nsync = true\n")
    assert csharp_build.main(["--sync"] if how == "flag" else []) == 0
    assert dotnet[0][0] == game / "Game.sln" and not cache.exists()
    assert "New.cs" in (game / "Play.csproj").read_text(encoding="utf-8-sig")
    assert "synced 1 csproj" in capsys.readouterr().out


def test_no_sync_is_gone(game, dotnet):
    with pytest.raises(SystemExit) as stopped:
        csharp_build.main(["--no-sync"])
    assert stopped.value.code == 2


def test_current_projects_are_built_where_they_are(game, dotnet, cache, capsys):
    csharp_build.main(["--sync"])
    dotnet[0].clear()
    capsys.readouterr()
    assert csharp_build.main([]) == 0
    assert dotnet[0] == [game / "Game.sln"] and not cache.exists()
    assert capsys.readouterr().out == "build ok: Game.sln\n"


def test_a_globbing_sdk_project_is_not_copied(game, dotnet):
    put(game, "Loose.csproj", '<Project Sdk="Microsoft.NET.Sdk">\n</Project>\n')
    put(game, "Game.sln", solution("Core", "Play", "Loose"))
    assert csharp_build.main([]) == 0
    built = dotnet[0][0]
    assert not (built.parent / "Loose.csproj").exists()
    assert str(game / "Loose.csproj") in built.read_text(encoding="utf-8")


def test_assemblies_without_a_project_are_named_without_failing(game, dotnet, capsys):
    assembly(game, "Phone", "P.cs")
    assembly(game, "Empty")
    assert csharp_build.main([]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "not covered: Phone"


def test_an_asmdef_found_nowhere_is_named_in_the_receipt(game, dotnet, capsys):
    put(game, "Assets/Lost/Lost.asmref", '{"reference": "Ghost"}')
    assert csharp_build.main([]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "asmdef not found, items kept: Ghost"


def test_sync_that_would_lose_a_file_builds_nothing(game, dotnet, capsys):
    put(game, "Assets/Play/Sub/Moved.cs")
    assert csharp_build.main(["--sync"]) == 0
    put(game, "Assets/Play/Sub/Sub.asmdef", '{"name": "Sub"}')
    dotnet[0].clear()
    assert csharp_build.main(["--sync"]) == 3
    assert "Moved.cs" in capsys.readouterr().err and not dotnet[0]


def test_many_uncovered_assemblies_stay_inside_the_receipt(game, dotnet, capsys):
    for number in range(30):
        assembly(game, f"Game.Platform.Number{number:02d}.With.A.Long.Name", "P.cs")
    errors = "".join(f"{{at}}/A.cs({i},1): error CS0103: no x{i}\n" for i in range(1, 60))
    dotnet[1][:] = [1, errors.replace("{{at}}", "{at}")]
    assert csharp_build.main([]) == 1
    out = capsys.readouterr().out
    assert "not covered: Game.Platform.Number00" in out and " more" in out.splitlines()[-1]
    assert len(out.splitlines()) <= 20 and len(out.encode()) <= 1024


def test_every_relative_path_becomes_the_original(tmp_path):
    rng = random.Random(7)  # noqa: S311 - seeded test data
    parts = ["Assets", "My Game", "a&b", "v(2)", "x'y"]
    for _ in range(200):
        value = "\\".join(rng.choice(parts) for _ in range(rng.randrange(1, 4))) + "\\A.cs"
        quoted = value.replace("&", "&amp;")
        text = f'<Project>\n  <Compile Include="{quoted}" />\n</Project>\n'
        out = csharp_mirror.relocate(text, tmp_path, set())
        element = ElementTree.fromstring(out).find("Compile")  # noqa: S314 - built above
        assert unescaped(element.get("Include")) == tmp_path / value.replace("\\", "/")
        assert csharp_mirror.relocate(out, tmp_path / "elsewhere", set()) == out
