"""Which assemblies the editor compiles now: borrowed package ones, excluded ones, twins."""

import json
import random
from pathlib import Path

import pytest
import unity_asmdef
import unity_common as common
import unity_compile as compile_
import unity_defines

GUID = "0123456789abcdef0123456789abcdef"
KIT = "Library/PackageCache/com.example.kit@000000/Runtime"


def put(root, path, text=""):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def csproj(root, name, defines=""):
    constants = f"<DefineConstants>{defines}</DefineConstants>" if defines else ""
    put(root, f"{name}.csproj", f"<Project>\n  {constants}\n</Project>\n")


def asmdef(root, folder, name, **data):
    put(root, f"{folder}/{name}.asmdef", json.dumps({"name": name, **data}))
    put(root, f"{folder}/{name}.cs")


@pytest.fixture
def root(tmp_path, monkeypatch):
    project = tmp_path / "an app"
    put(project, "ProjectSettings/ProjectVersion.txt", "m_EditorVersion: 0000.0.0f0\n")
    monkeypatch.chdir(project)
    return project


class Fake:
    def __init__(self, *changed):
        self.changed, self.built = changed, {}
        env = {"XDG_CACHE_HOME": str(Path.cwd().parent / "cache")}
        self.host = common.Host(env=env, run=self.run)

    def run(self, args, cwd=None):
        if args[1] == "build":
            project = Path(args[2])
            self.built[project.stem] = project.read_text(encoding="utf-8")
            return 0, ""
        if "diff" in args and Path(cwd).resolve() == Path.cwd().resolve():
            return 0, "".join(f"{p}\0" for p in self.changed)
        return 0, ""

    def main(self, *argv):
        return compile_.main(list(argv), self.host)


def kit(root, reference="Vendor.Kit"):
    put(root, f"{KIT}/Vendor.Kit.asmdef", json.dumps({"name": "Vendor.Kit"}))
    put(root, f"{KIT}/Vendor.Kit.asmdef.meta", f"guid: {GUID}\n")
    put(root, f"{KIT}/Kit.cs")
    asmdef(root, f"{KIT}/Own", "Vendor.Own")
    put(root, "Assets/Borrowed/Ref.asmref", json.dumps({"reference": reference}))
    put(root, "Assets/Borrowed/Mine.cs")
    put(root, "Assets/S.cs")
    csproj(root, "Assembly-CSharp")


@pytest.mark.parametrize("reference", ["Vendor.Kit", f"GUID:{GUID}"])
def test_files_of_a_borrowed_package_assembly_compile_with_it(root, reference):
    kit(root, reference)
    csproj(root, "Vendor.Kit")
    fake = Fake("Assets/Borrowed/Mine.cs")
    assert fake.main() == 0 and list(fake.built) == ["Vendor.Kit"]
    assert "Mine.cs" in fake.built["Vendor.Kit"] and "Kit.cs" in fake.built["Vendor.Kit"]
    assert "Vendor.Own.cs" not in fake.built["Vendor.Kit"]
    fake = Fake("Assets/S.cs")
    assert fake.main() == 0 and "Mine.cs" not in fake.built["Assembly-CSharp"]


def test_a_borrowed_assembly_without_csproj_is_named_as_not_checked(root, capsys):
    kit(root)
    fake = Fake("Assets/Borrowed/Mine.cs")
    assert fake.main() == 3 and not fake.built
    assert "Vendor.Kit: not checked" in capsys.readouterr().out
    assert unity_asmdef.scan(root).owner("Assets/Borrowed/Mine.cs") == "Vendor.Kit"


EXCLUDED = [
    {"includePlatforms": ["Android"]},
    {"excludePlatforms": ["Editor"]},
    {"defineConstraints": ["GAME_MISSING"]},
    {"defineConstraints": ["!GAME_PRESENT"]},
    {
        "defineConstraints": ["HAS_KIT"],
        "versionDefines": [{"name": "com.example.absent", "define": "HAS_KIT"}],
    },
]


def two(root, **data):
    asmdef(root, "Assets/Core", "Game.Core")
    csproj(root, "Game.Core", "UNITY_EDITOR;GAME_PRESENT")
    asmdef(root, "Assets/Other", "Game.Other", **data)


@pytest.mark.parametrize("data", EXCLUDED)
def test_what_the_editor_does_not_compile_is_named_and_left(root, capsys, data):
    two(root, **data)
    fake = Fake("Assets/Core/Game.Core.cs", "Assets/Other/Game.Other.cs")
    assert fake.main() == 0 and list(fake.built) == ["Game.Core"]
    out = capsys.readouterr().out
    assert "compile=ok assemblies=1" in out and "not for this editor: Game.Other" in out
    # Nothing compiled: neither ok nor a run that has to be repeated.
    assert Fake("Assets/Other/Game.Other.cs").main() == 0
    out = capsys.readouterr().out
    assert out.startswith("compile=none") and "not for this editor: Game.Other" in out
    # Neither a leftover csproj nor a leftover DLL brings it back.
    csproj(root, "Game.Other")
    put(root, "Library/ScriptAssemblies/Game.Other.dll")
    put(root, "Assets/Core/Game.Core.asmdef", '{"name": "Game.Core", "references": ["Game.Other"]}')
    fake = Fake("Assets/Core/Game.Core.cs", "Assets/Other/Game.Other.cs")
    assert fake.main() == 0 and list(fake.built) == ["Game.Core"]
    assert "Game.Other.dll" not in fake.built["Game.Core"]


@pytest.mark.parametrize(
    "data",
    [
        {"includePlatforms": ["Android", "Editor"]},
        {"excludePlatforms": ["Android"]},
        {"defineConstraints": ["GAME_MISSING || GAME_PRESENT", "UNITY_EDITOR", "!GAME_MISSING"]},
        {
            "defineConstraints": ["HAS_KIT"],
            "versionDefines": [{"name": "com.example.kit", "define": "HAS_KIT"}],
        },
    ],
)
def test_what_the_editor_compiles_still_needs_its_csproj(root, data):
    two(root, **data)
    put(root, "Packages/manifest.json", '{"dependencies": {"com.example.kit": "1.0.0"}}')
    assert Fake("Assets/Other/Game.Other.cs").main() == 3


@pytest.mark.parametrize("testable", [False, True])
def test_package_tests_compile_only_when_the_package_is_testable(root, capsys, testable):
    manifest = {"dependencies": {"com.example.pkg": "file:../../local pkg"}}
    manifest["testables"] = ["com.example.pkg"] if testable else []
    put(root, "Packages/manifest.json", json.dumps(manifest))
    package = root.parent / "local pkg"
    asmdef(package, "Tests", "Pkg.Tests", defineConstraints=["UNITY_INCLUDE_TESTS"])
    # Outside any repository the whole package counts as changed, with nothing edited.
    fake = Fake()
    fake.host.run = lambda args, cwd=None: (
        (128, "") if args[0] == "git" and Path(cwd).resolve() == package.resolve() else (0, "")
    )
    put(root, "Packages/packages-lock.json", "{}")
    assert compile_.main([], fake.host) == (3 if testable else 0)
    assert ("not for this editor: Pkg.Tests" in capsys.readouterr().out) is not testable


def test_two_assemblies_of_one_name_fail_and_name_both_folders(root, capsys):
    asmdef(root, "Assets/First", "Game.Twin")
    asmdef(root, "Assets/Second", "Game.Twin")
    fake = Fake("Assets/First/Game.Twin.cs")
    assert fake.main() == 1 and not fake.built
    out = capsys.readouterr().out
    assert "Game.Twin" in out and "Assets/First" in out and "Assets/Second" in out


def test_a_constraint_is_any_of_its_terms_negations_included():
    rng = random.Random(7)  # noqa: S311
    symbols = ["GAME_A", "GAME_B", "GAME_C"]
    for _ in range(200):
        defines = {s for s in symbols if rng.random() < 0.5}
        terms = [(rng.choice(symbols), rng.random() < 0.5) for _ in range(rng.randrange(1, 4))]
        text = " || ".join(("!" if negated else "") + s for s, negated in terms)
        expected = any((s in defines) != negated for s, negated in terms)
        assert unity_defines.met(text, defines) is expected
