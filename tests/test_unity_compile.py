import json
from pathlib import Path

import pytest
import unity_common as common
import unity_compile as compile_

CSPROJ = (
    "<Project>\n  <ItemGroup>\n"
    '    <Compile Include="Assets/Core/A.cs" />\n'
    "  </ItemGroup>\n</Project>\n"
)


def put(root, path, text=""):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


@pytest.fixture
def game(tmp_path, monkeypatch):
    put(tmp_path, "ProjectSettings/ProjectVersion.txt", "m_EditorVersion: 0000.0.0f0\n")
    put(tmp_path, "Assets/Core/Game.Core.asmdef", json.dumps({"name": "Game.Core"}))
    put(tmp_path, "Assets/Core/A.cs", "class A {}")
    put(tmp_path, "Game.Core.csproj", CSPROJ)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def host(changed=("Assets/Core/A.cs",), output="", code=0):
    built = []

    def run(args, cwd=None):
        if args[1] == "build":
            built.append(args)
            return code, output
        return 0, "".join(f"{p}\0" for p in changed) if "diff" in args else ""

    return common.Host(env={"XDG_CACHE_HOME": str(Path.cwd() / "cache")}, run=run), built


def test_compiles_what_changed_then_skips_until_an_input_changes(game, capsys):
    fake, built = host()
    assert compile_.main([], fake) == 0
    assert capsys.readouterr().out.startswith("compile=ok assemblies=1")
    cache = common.scratch(fake, game.resolve()) / "compile"
    project = cache / "Game.Core" / "Game.Core.csproj"
    assert str((game / "Assets" / "Core" / "A.cs").resolve()) in project.read_text(encoding="utf-8")
    assert compile_.main([], fake) == 0
    assert "cached" in capsys.readouterr().out and len(built) == 1
    assert compile_.main(["--force"], fake) == 0 and len(built) == 2
    assert compile_.main(["--cache-dir", "elsewhere"], fake) == 0 and len(built) == 3
    assert (game / "elsewhere" / "compile.json").is_file()
    put(game, "Assets/Core/A.cs", "class A { int x; }")
    assert compile_.main([], fake) == 0 and len(built) == 4


def test_failure_lists_errors_and_is_not_cached(game, capsys):
    fake, built = host(output="A.cs(1,1): error CS1002: ; expected [x.csproj]\n", code=1)
    assert compile_.main([], fake) == 1
    assert compile_.main([], fake) == 1 and len(built) == 2
    out = capsys.readouterr().out
    assert "Game.Core: FAIL" in out and "error CS1002" in out


def test_silent_dotnet_failure_still_says_why(game, capsys):
    fake, _ = host(output="MSB1009: project file does not exist\n", code=1)
    assert compile_.main([], fake) == 1
    assert "MSB1009" in capsys.readouterr().out


def test_nothing_changed(game, capsys):
    fake, built = host(changed=("README.md",))
    assert compile_.main([], fake) == 0
    assert capsys.readouterr().out.startswith("compile=none") and not built


def test_missing_csproj_is_not_now(game, capsys):
    (game / "Game.Core.csproj").unlink()
    fake, built = host()
    assert compile_.main([], fake) == 3
    out = capsys.readouterr().out
    assert "open the editor once" in out and not built
    assert "unity:execute -- --method" in out
    assert "Packages.Rider.Editor.RiderScriptEditor.SyncSolution" in out


def referencing_tests(game):
    put(
        game,
        "Assets/Tests/Game.Tests.asmdef",
        json.dumps(
            {
                "name": "Game.Tests",
                "references": ["Game.Core"],
                "defineConstraints": ["UNITY_INCLUDE_TESTS"],
            }
        ),
    )
    put(game, "Assets/Tests/T.cs")


def test_a_referencing_test_assembly_without_csproj_is_not_cached(game, capsys):
    referencing_tests(game)
    fake, built = host()
    assert compile_.main([], fake) == 0 and len(built) == 1
    out = capsys.readouterr().out
    assert "Game.Tests: skip" in out and "skipped=1" in out
    assert compile_.main([], fake) == 0 and len(built) == 2


def test_a_changed_assembly_without_csproj_is_not_ok(game, capsys):
    referencing_tests(game)
    fake, built = host(changed=("Assets/Tests/T.cs",))
    for _ in range(2):
        assert compile_.main([], fake) == 3
    assert "compile=not-run" in capsys.readouterr().out and not built


def test_named_assembly_must_be_a_safe_name(game, capsys):
    fake, built = host()
    assert compile_.main(["--asm", "../x"], fake) == 2 and not built


def test_dotnet_is_named_by_argument_then_dotnet_root(game):
    fake, built = host()
    put(game, "sdk/dotnet")
    fake.env, fake.platform = {"DOTNET_ROOT": str(game / "sdk")}, "linux"
    assert compile_.main([], fake) == 0
    assert compile_.main(["--force", "--dotnet", "own-dotnet"], fake) == 0
    assert [c[0] for c in built] == [str(game / "sdk" / "dotnet"), "own-dotnet"]


def test_missing_dotnet(game, capsys):
    fake, _ = host(code=common.NOT_FOUND)
    assert compile_.main([], fake) == 2
    assert "set DOTNET_ROOT" in capsys.readouterr().out


def test_naming_nothing_to_compile_is_a_usage_error(game, capsys):
    fake, built = host()
    assert compile_.main(["README.md"], fake) == 2 and not built


def test_deleting_the_last_source_compiles_what_referenced_it(game):
    put(game, "Assets/Use/Use.asmdef", json.dumps({"name": "Use", "references": ["Game.Core"]}))
    put(game, "Assets/Use/U.cs")
    put(game, "Use.csproj", CSPROJ)
    (game / "Assets" / "Core" / "A.cs").unlink()
    fake, built = host()
    assert compile_.main([], fake) == 0
    assert [Path(c[2]).stem for c in built] == ["Use"]


def test_no_directory_build_file_is_imported(game):
    fake, built = host()
    compile_.main([], fake)
    assert "-p:ImportDirectoryBuildProps=false" in built[0]
    assert "-p:ImportDirectoryBuildTargets=false" in built[0]
