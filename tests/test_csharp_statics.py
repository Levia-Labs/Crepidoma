from __future__ import annotations

import random
import subprocess

import csharp_statics
import pytest

HOOK = "[RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.SubsystemRegistration)]"
MARK = "// keep-alive: keyed"


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def game(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    put(tmp_path, "ProjectSettings/ProjectVersion.txt")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def found(root, **options):
    return {item.key for item in csharp_statics.uncovered(csharp_statics.scan(root, options))}


def in_class(root, body, extra="", **options):
    put(root, "Assets/Game/A.cs", f"namespace N {{\nclass A {{\n{body}\n}}\n}}\n")
    put(root, "Assets/Game/Other.cs", f"namespace N {{\n{extra}\n}}\n")
    return {key.removeprefix("N.A.") for key in found(root, **options)}


@pytest.mark.parametrize(
    ("body", "names"),
    [
        ("private static int x;", {"x"}),
        ("static int a = 1, b;", {"a", "b"}),
        ("static readonly int R = 2; const int K = 1; static int P => 3;", set()),
        ("static string Name { get; }\nstatic int Get() => 1;\nstatic A() { }", set()),
        (
            "public static event System.Action Changed;\nstatic A Instance { get; private set; }",
            {"Changed", "Instance"},
        ),
        ("static int P\n{ get; set; }\nstatic int Q\n{\n    get;\n}", {"P"}),
        ("static int P { get => _p; set => _p = value; }\nstatic int _p;", {"_p"}),
        (
            "static readonly List<int> L = Make();\nreadonly static int[] Arr = Make();",
            {"L", "Arr"},
        ),
        ("static readonly System.Text.StringBuilder Sb = new();", {"Sb"}),
        ("static A Made { get; } = new A();", {"Made"}),
        (
            "static readonly Dictionary<int, int> M = new Dictionary<int, int>(), N2 = new();",
            {"M", "N2"},
        ),
        ("static readonly Dictionary<string,\n    List<int>> Wrapped\n    = new();", {"Wrapped"}),
        ('[Foo(new[] { 1 }, "}")]\nstatic (int, int) Pair;\nstatic int* Raw;', {"Pair", "Raw"}),
        ('static readonly Vector3 V = new(1, 0, 0);\nstatic readonly Regex Rx = new("x");', set()),
        ("char c = '{';\nstring s = $@\"{{\";\n/* { */\nstatic int x;", {"x"}),
        ("#if UNITY_EDITOR\n#region State\nstatic int x;\n#endregion\n#endif", {"x"}),
        ("public static bool operator ==(A a, A b) => true;", set()),
    ],
)
def test_which_members_are_state(game, body, names):
    assert in_class(game, body) == names


@pytest.mark.parametrize(
    ("body", "names"),
    [
        (f"static int x;\n{HOOK}\nstatic void R() {{ x = 0; }}", set()),
        (f"static int x;\n{HOOK} static void R() => x = 0;", set()),
        (f"static int x, y;\n{HOOK}\nstatic void R() =>\n    x = 0;\nvoid U() {{ y = 1; }}", {"y"}),
        (
            "static int x;\n[RuntimeInitializeOnLoadMethod(\n"
            "    RuntimeInitializeLoadType.SubsystemRegistration\n)]\n"
            "static void R()\n{\n    x = 0;\n}",
            set(),
        ),
        ("static int x;\n[InitializeOnEnterPlayMode]\nstatic void R() { x = 0; }", set()),
        ("static int x;\n[RuntimeInitializeOnLoadMethod]\nstatic void R() { x = 0; }", {"x"}),
        (
            f"static int x;\n{HOOK}\nstatic void R() {{ Wipe(); }}\n"
            "static void Wipe() { x = 0; }",
            set(),
        ),
        (f"static readonly List<int> L = new();\n{HOOK}\nstatic void R() {{ L.Clear(); }}", set()),
        (
            f"static readonly int[] L = new int[2];\n{HOOK}\n"
            "static void R() { System.Array.Clear(L, 0, 2); }",
            set(),
        ),
        (f"static readonly Box B = new();\n{HOOK}\nstatic void R() {{ B.Count = 0; }}", set()),
        (f"static int x;\n{HOOK}\nstatic void R() {{ other.x = 0; if (x == 0) {{ }} }}", {"x"}),
    ],
)
def test_what_a_reset_reaches(game, body, names):
    assert in_class(game, body) == names


def test_reset_in_another_partial_or_type_counts(game):
    reset = "x = 0; Helper.Wipe(); B.z = 0; Unknown.w = 1;"
    other = f"partial class A {{\n{HOOK}\nstatic void R() {{ {reset} }}\n}}\n"
    other += "static class Helper { public static void Wipe() { B.y = 0; } }\n"
    other += "class B { public static int y, z, w; }"
    assert in_class(game, "static int x;", other) == {"N.B.w"}


def test_nested_types_own_their_statics(game):
    put(game, "Assets/Game/A.cs", "namespace N;\nclass A {\nclass B {\nstatic bool f;\n}\n}\n")
    assert found(game) == {"N.A+B.f"}


def test_instances_of_value_types_are_not_state(game):
    extra = "struct Cell { }\nenum Kind { A }\nreadonly struct Pair { }\nclass Box { }"
    body = "static readonly Cell C = new();\nstatic readonly Kind K = new();\n"
    body += "static readonly Box X = new Box { };"
    assert in_class(game, body, extra) == {"X"}
    assert in_class(game, body, extra, statics_immutable=["Box"]) == set()


def test_marked_members_are_kept_unless_they_hold_unity_objects(game):
    extra = "class B : UnityEngine.MonoBehaviour { }\nclass C : B { }"
    body = f"static int ok; {MARK}\n{MARK}\nstatic int also;\n"
    body += f"static B b; {MARK}\nstatic List<C> c; {MARK}\n"
    body += f"static Material m; {MARK}\n"
    body += f"static readonly Dictionary<int, int> d = new(); {MARK}\nstatic int next;"
    assert in_class(game, body, extra, lifetime_marker="keep-alive:") == {"b", "c", "m", "next"}


def test_hook_names_attributes_and_load_types_are_inputs(game):
    body = "static int x;\n[OnBoot]\nstatic void R() { x = 0; }"
    assert in_class(game, body) == {"x"}
    assert in_class(game, body, reset_attributes=["OnBoot"]) == set()
    assert in_class(game, body, reset_methods=["R"]) == set()
    late = "static int x;\n[RuntimeInitializeOnLoadMethod]\nstatic void R() { x = 0; }"
    assert in_class(game, late, reset_load_types=[]) == set()


def test_editor_folders_and_unshipped_assemblies_are_skipped(game):
    put(game, "Assets/Game/Checks/Checks.asmdef", '{"defineConstraints": ["UNITY_INCLUDE_TESTS"]}')
    put(game, "Assets/Game/Checks/C.cs", "class C { static int n; }")
    put(game, "Assets/Game/Tools/Tools.asmdef", '{"includePlatforms": ["Editor"]}')
    put(game, "Assets/Game/Tools/U.cs", "class U { static int n; }")
    put(game, "Assets/Game/Old/O.cs", "class O { static int n; }")
    assert found(game) == {"O.n"}
    assert found(game, statics_skip=["Assets/Game/Old"]) == set()
    put(game, "Assets/Game/Editor/E.cs", "class E { static int n; }")
    assert found(game) == {"O.n"}


def test_generated_classes_report_exactly_the_unreset_names(game):
    rng = random.Random(3)  # noqa: S311 - seeded test data
    noise = [
        'string s{i} = "}}{{";',
        "// }} static int ghost;",
        "/* {{ */",
        "void M{i}() {{ var a = '{{'; }}",
    ]
    for _ in range(150):
        names = [f"f{i}" for i in range(rng.randrange(1, 8))]
        cleared = {name for name in names if rng.random() < 0.5}
        parts = [f"static int {name};" for name in names]
        parts += [rng.choice(noise).format(i=i) for i in range(rng.randrange(6))]
        rng.shuffle(parts)
        writes = " ".join(f"{name} = 0;" for name in sorted(cleared))
        parts.append(f"{HOOK}\nstatic void R() {{ {writes} }}")
        assert in_class(game, "\n".join(parts)) == set(names) - cleared


def test_command_lists_findings_inside_the_receipt(game, capsys):
    put(
        game,
        "Assets/Game/A.cs",
        "class A {\n" + "".join(f"static int f{i};\n" for i in range(40)) + "}\n",
    )
    assert csharp_statics.main(["--report", "all.txt"]) == 1
    out = capsys.readouterr().out
    assert "Assets/Game/A.cs:2 A.f0 (int)" in out and "40 without a reset" in out
    assert len(out.splitlines()) <= 20 and len(out.encode()) <= 1024
    assert "A.f39" in (game / "all.txt").read_text(encoding="utf-8")


def test_baseline_is_seeded_once_and_then_only_shrinks(game, capsys):
    put(game, "Assets/Game/A.cs", "class A {\nstatic int one;\n}\n")
    flag = ["--baseline", "statics.baseline"]
    assert csharp_statics.main([*flag, "--update-baseline"]) == 0
    assert csharp_statics.main(flag) == 0
    put(game, "Assets/Game/A.cs", "class A {\nstatic int two;\n}\n")
    assert csharp_statics.main([*flag, "--update-baseline"]) == 0
    assert csharp_statics.main(flag) == 1
    assert "A.two" in capsys.readouterr().out
    assert (game / "statics.baseline").read_text(encoding="utf-8") == ""


def test_baseline_path_comes_from_config(game):
    put(game, "Assets/Game/A.cs", "class A { static int one; }")
    put(game, "crepidoma.toml", '[csharp]\nstatics_baseline = "b.txt"\n')
    assert csharp_statics.main(["--update-baseline"]) == 0
    assert (game / "b.txt").is_file()


@pytest.mark.parametrize(
    "argv", [["--update-baseline"], ["--update-baseline", "--baseline", "b", "--folder", "Assets"]]
)
def test_baseline_update_needs_a_path_and_the_whole_tree(game, argv):
    put(game, "Assets/Game/A.cs", "class A { }")
    assert csharp_statics.main(argv) == 2


def test_one_type_lists_every_static_with_its_state(game, capsys):
    body = f"class Pool {{\n    static int used = 3; {MARK}\n    static int free;\n    {HOOK}\n"
    put(game, "Assets/Game/Pool.cs", body + "    static void R() { free = 0; }\n}\n")
    put(game, "crepidoma.toml", '[csharp]\nlifetime_marker = "keep-alive:"\n')
    assert csharp_statics.main(["--type", "Pool"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Assets/Game/Pool.cs:2 used = 3 reset=no lifetime: keyed",
        "Assets/Game/Pool.cs:3 free = default reset=yes",
    ]
    assert csharp_statics.main(["--type", "Nope"]) == 1


def static(name):
    return f"class {name} {{ static int n; }}"


def test_the_assembly_of_a_file_decides_not_its_folders(game):
    put(game, "Assets/Run/Run.asmdef", '{"name": "Run"}')
    put(game, "Assets/Run/Editor/Kept.cs", static("Kept"))
    put(game, "Assets/Tools/Tools.asmdef", '{"name": "Tools", "includePlatforms": ["Editor"]}')
    put(game, "Assets/Tools/Skipped.cs", static("Skipped"))
    put(game, "Assets/Tools/Play/Play.asmdef", '{"name": "Play"}')
    put(game, "Assets/Tools/Play/Nested.cs", static("Nested"))
    put(game, "Assets/Add/Tools.asmref", '{"reference": "Tools"}')
    put(game, "Assets/Add/Extended.cs", static("Extended"))
    put(game, "Assets/Back/Run.asmref", '{"reference": "Run"}')
    put(game, "Assets/Back/Editor/Back.cs", static("Back"))
    put(game, "Assets/Loose/Editor/Loose.cs", static("Loose"))
    assert found(game) == {"Kept.n", "Nested.n", "Back.n"}


def test_an_asmref_into_an_editor_package_is_editor_code(game):
    kit = "Library/PackageCache/com.example.kit@1"
    put(game, f"{kit}/Kit.asmdef", '{"name": "Kit", "includePlatforms": ["Editor"]}')
    put(game, "Assets/Add/Kit.asmref", '{"reference": "Kit"}')
    put(game, "Assets/Add/Skipped.cs", static("Skipped"))
    assert found(game) == set()


@pytest.mark.parametrize("typed", [True, False], ids=["--root", "config"])
def test_a_root_without_sources_is_an_error_beside_full_ones(game, capsys, typed):
    put(game, "Assets/Game/A.cs", static("A"))
    put(game, "Assets/No Code/notes.txt")
    roots = ["Assets/Game", "Assets/No Code"]
    if not typed:
        put(game, "crepidoma.toml", f"[csharp]\nroots = {roots}\n")
    argv = [part for root in roots for part in ("--root", root)] if typed else []
    assert csharp_statics.main(argv) == 2
    assert "no .cs file under source root Assets/No Code" in capsys.readouterr().err


@pytest.mark.parametrize("folder", ["", "apps/the tool"], ids=["root", "nested"])
def test_an_editor_folder_is_runtime_code_outside_unity(tmp_path, monkeypatch, folder):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    project = tmp_path / folder
    put(project, "Tool.sln")
    put(project, "Code/Editor/E.cs", static("E"))
    monkeypatch.chdir(project)
    assert found(project) == {"E.n"}


def test_a_unity_project_without_asmdefs_keeps_the_editor_rule(game):
    put(game, "Assets/Game/Editor/E.cs", static("E"))
    put(game, "Assets/Game/A.cs", static("A"))
    assert found(game) == {"A.n"}
