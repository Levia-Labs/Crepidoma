"""A run that checked nothing, or only part of what it claims, must never read as a pass."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import csharp_build
import csharp_csproj
import csharp_fmt
import csharp_room
import csharp_source as cs
import csharp_statics
import pytest

REPO = Path(__file__).resolve().parents[1]


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def game(tmp_path, monkeypatch, tmp_path_factory):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path_factory.mktemp("cache")))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    put(tmp_path, "ProjectSettings/ProjectVersion.txt")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def keys(root, **options):
    return {f.key for f in csharp_statics.uncovered(csharp_statics.scan(root, options))}


def test_no_lifetime_marker_unless_configured(game):
    put(
        game,
        "Assets/A.cs",
        "class A {\n static int x; // accepted: a\n static int y; // keep: b\n}\n",
    )
    assert keys(game) == {"A.x", "A.y"}
    assert keys(game, lifetime_marker="keep:") == {"A.x"}


def csproj(name, items=True):
    item = '    <Compile Include="Assets\\Gone.cs" />\n' if items else ""
    group = f"  <ItemGroup>\n{item}  </ItemGroup>\n" if items else ""
    return f"<Project>\n  <AssemblyName>{name}</AssemblyName>\n{group}</Project>\n"


PREDEFINED = {
    "Assembly-CSharp": "Assets/Code/New.cs",
    "Assembly-CSharp-Editor": "Assets/Code/Editor/Tool.cs",
    "Assembly-CSharp-firstpass": "Assets/Plugins/Lib.cs",
    "Assembly-CSharp-Editor-firstpass": "Assets/Plugins/Editor/Aid.cs",
}


def predefined(root):
    for name, path in PREDEFINED.items():
        put(root, path)
        put(root, f"{name}.csproj", csproj(name))
    for stray in (
        "Assets/StreamingAssets/No.cs",
        "Assets/Mod/M.cs",
        "Assets/Bad/B.cs",
        "Packages/p/P.cs",
    ):
        put(root, stray)
    put(root, "Assets/Mod/Mod.asmdef", '{"name": "Mod"}')
    put(root, "Assets/Bad/Bad.asmdef", "{")


def items(root, name):
    text = (root / f"{name}.csproj").read_text(encoding="utf-8-sig")
    return [
        line.split('"')[1].replace("\\", "/") for line in text.splitlines() if "<Compile " in line
    ]


def test_predefined_assemblies_follow_disk(tmp_path):
    predefined(tmp_path)
    assert len(csharp_csproj.sync(tmp_path)) == 4
    assert {name: items(tmp_path, name) for name in PREDEFINED} == {
        k: [v] for k, v in PREDEFINED.items()
    }
    (tmp_path / PREDEFINED["Assembly-CSharp"]).unlink()
    assert csharp_csproj.sync(tmp_path) == ["Assembly-CSharp.csproj"]
    assert items(tmp_path, "Assembly-CSharp") == []
    put(tmp_path, "Assets/Code/Again.cs")
    assert csharp_csproj.sync(tmp_path) == ["Assembly-CSharp.csproj"]
    assert items(tmp_path, "Assembly-CSharp") == ["Assets/Code/Again.cs"]


def test_predefined_files_without_a_project_are_named(tmp_path):
    predefined(tmp_path)
    (tmp_path / "Assembly-CSharp-Editor.csproj").unlink()
    assert csharp_csproj.unbuilt(tmp_path) == (["Assembly-CSharp-Editor"], ["Mod"])


@pytest.fixture
def dotnet(monkeypatch):
    calls = []

    def fake(root, args, given=None):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "Formatted 1 files.\n", "")

    monkeypatch.setattr(csharp_build, "dotnet", fake)
    monkeypatch.setattr(csharp_fmt, "dotnet", fake)
    return calls


SOLUTION = 'Project("x") = "A", "A.csproj"\n'


def test_build_that_leaves_sources_out_is_not_a_pass(game, dotnet, capsys):
    predefined(game)
    (game / "Assembly-CSharp-Editor.csproj").unlink()
    put(game, "Game.sln", SOLUTION)
    assert csharp_build.main([]) == 3
    assert "Assembly-CSharp-Editor" in capsys.readouterr().err


def test_solution_with_no_project_is_not_a_pass(game, dotnet):
    put(game, "Game.sln", "Microsoft Visual Studio Solution File\n")
    assert csharp_build.main([]) == 3
    assert not dotnet


@pytest.mark.parametrize(
    "argv", [[], ["--folder", "Assets/Empty"], ["--update-baseline", "--baseline", "b"]]
)
def test_statics_that_scanned_nothing_is_an_error(game, capsys, argv):
    (game / "Assets/Empty").mkdir(parents=True)
    assert csharp_statics.main(argv) == 2
    assert "no C# file scanned" in capsys.readouterr().err
    assert not (game / "b").exists()


def test_room_that_measured_nothing_is_an_error(game, capsys):
    (game / "Assets").mkdir()
    assert csharp_room.main([]) == 2
    assert "no C# file" in capsys.readouterr().err


def test_baseline_update_with_a_root_keeps_the_rest(game):
    put(game, "Assets/One/A.cs", "class A { static int a; }")
    put(game, "Assets/Two/B.cs", "class B { static int b; }")
    flag = ["--baseline", "held"]
    assert csharp_statics.main([*flag, "--update-baseline"]) == 0
    put(game, "Assets/One/A.cs", "class A { static int c; }")
    assert csharp_statics.main([*flag, "--update-baseline", "--root", "Assets/One"]) == 0
    held = (game / "held").read_text(encoding="utf-8")
    assert "B.b" in held and "A.a" not in held and "A.c" not in held


@pytest.fixture
def formatter(game, dotnet):
    put(game, "dotnet-tools.json", '{"tools": {"csharpier": {"version": "1.0.0"}}}')
    put(game, "Assets/Game/A.cs", "class A { }")
    put(game, "Assets/Empty/notes.md")
    return dotnet


def test_a_folder_with_sources_is_formatted(formatter):
    assert csharp_fmt.main(["check", "--files", "Assets/Game"]) == 0
    assert formatter == [["csharpier", "check", "Assets/Game/A.cs"]]


@pytest.mark.parametrize(
    "files", ["", "  ", "Assets/Empty", "Assets/Empty/notes.md", "Assets/Nope"]
)
def test_files_that_name_no_source_are_refused(formatter, files):
    assert csharp_fmt.main(["check", f"--files={files}"]) == 2
    assert not formatter


def test_a_project_without_sources_is_not_formatted(game, dotnet):
    (game / "Assets").mkdir()
    put(game, "dotnet-tools.json", '{"tools": {"csharpier": {"version": "1.0.0"}}}')
    assert csharp_fmt.main(["check"]) == 2


@pytest.mark.skipif(not shutil.which("task"), reason="task is not installed")
@pytest.mark.parametrize("name", ["csharp:fmt", "csharp:fmt:check"])
def test_task_passes_an_empty_f_on(name):
    def dry(*extra):
        command = [shutil.which("task"), "--dry", "--verbose", name, *extra]
        done = subprocess.run(command, cwd=REPO, capture_output=True, encoding="utf-8", check=True)
        return done.stdout + done.stderr

    assert "--files=" in dry("F=") and "--files=" not in dry()


BRANCHES = """class A
{
#if FAST
    void Run() {
#else
    void Run(int n) {
#endif
        var x = 1;
    }
#if FAST
    static int first;
#else
    static int second;
#endif
    static int after;
}
class B { static int other; }
"""


def test_conditional_branches_do_not_swallow_later_code(game):
    put(game, "Assets/A.cs", BRANCHES)
    assert keys(game) == {"A.first", "A.second", "A.after", "B.other"}
    masked = cs.mask(BRANCHES).splitlines()
    assert cs.extent(masked, cs.declarations(masked, "Run")[0]) == 8
    assert cs.extent(masked, cs.declarations(masked, "A")[0]) == 15


@pytest.mark.parametrize(
    "branches",
    [("{", "{"), ("}", "}"), ("", "{"), ("{", ""), ("{ {", "{"), ("f(", "f(")],
)
def test_mask_counts_one_branch_of_unbalanced_brackets(branches):
    text = "#if A\n{0}\n#elif B\n{1}\n#else\n{1}\n#endif\n".format(*branches)
    masked = cs.mask(text)
    widest = max(branches, key=lambda b: sum(map(b.count, "{}()")))
    assert len(masked) == len(text)
    assert [masked.count(c) for c in "{}()"] == [widest.count(c) for c in "{}()"]
