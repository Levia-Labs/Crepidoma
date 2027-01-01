"""What unity_compile references and when it may trust an earlier result."""

import json
import os
from pathlib import Path

import pytest
import unity_common as common
import unity_compile as compile_

GUID = "0123456789abcdef0123456789abcdef"
BUILT = "Library/ScriptAssemblies"


def put(root, path, text=""):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def csproj(*items):
    return "<Project>\n  <ItemGroup>\n" + "".join(items) + "  </ItemGroup>\n</Project>\n"


def hinted(name, path):
    return (
        f'    <Reference Include="{name}">\n      <HintPath>{path}</HintPath>\n    </Reference>\n'
    )


def linked(name):
    return f'    <ProjectReference Include="{name}.csproj">\n    </ProjectReference>\n'


def asmdef(root, folder, name, **data):
    put(root, f"{folder}/{name}.asmdef", json.dumps({"name": name, **data}))
    put(root, f"{folder}/C.cs")
    put(root, f"{name}.csproj", csproj())


def editor_dll(root, name, mtime=None):
    path = put(root, f"{BUILT}/{name}.dll", name)
    if mtime is not None:
        os.utime(path, (mtime, mtime))


@pytest.fixture
def game(tmp_path, monkeypatch):
    root = tmp_path / "a game"
    put(root, "ProjectSettings/ProjectVersion.txt", "m_EditorVersion: 0000.0.0f0\n")
    monkeypatch.chdir(root)
    return root


class Fake:
    def __init__(self, changed=(), code=0, sdk="9.0.000"):
        self.changed, self.code, self.sdk = changed, code, sdk
        self.built, self.seen = [], []
        env = {"XDG_CACHE_HOME": str(Path.cwd().parent / "cache")}
        self.host = common.Host(env=env, run=self.run)

    def run(self, args, cwd=None):
        if args[1] == "build":
            project = Path(args[2])
            out = project.parent.parent / "out"
            self.built.append(project.stem)
            self.seen.append(sorted(p.name for p in out.glob("*.dll")))
            if not self.code:
                put(out, f"{project.stem}.dll")
            return self.code, ""
        if args[1] == "--version":
            return 0, self.sdk
        return 0, "".join(f"{p}\0" for p in self.changed) if "diff" in args else ""

    def main(self, *argv):
        return compile_.main(list(argv), self.host)

    def copy(self, name):
        cache = common.scratch(self.host, Path.cwd().resolve()) / "compile"
        return (cache / name / f"{name}.csproj").read_text(encoding="utf-8")


PREDEFINED = {
    "Assembly-CSharp-firstpass": "Assets/Plugins/P.cs",
    "Assembly-CSharp": "Assets/S.cs",
    "Assembly-CSharp-Editor-firstpass": "Assets/Plugins/Editor/E.cs",
    "Assembly-CSharp-Editor": "Assets/Editor/F.cs",
}


def predefined(game):
    for name, source in PREDEFINED.items():
        put(game, source)
        put(game, f"{name}.csproj", csproj())


def test_predefined_assemblies_build_in_unitys_order_against_this_run(game):
    predefined(game)
    fake = Fake(changed=PREDEFINED.values())
    assert fake.main() == 0
    assert fake.built == list(PREDEFINED)
    cache = common.scratch(fake.host, game.resolve()) / "compile"
    assert str(cache / "out" / "Assembly-CSharp-firstpass.dll") in fake.copy("Assembly-CSharp")
    assert "Assembly-CSharp.dll" not in fake.copy("Assembly-CSharp-Editor-firstpass")
    # Nothing of the earlier run is there to be built against.
    assert fake.main("--force") == 0
    assert fake.seen[4] == []


def test_a_predefined_dependency_the_editor_has_not_built_yet_is_built(game):
    predefined(game)
    asmdef(game, "Assets/Lib", "Game.Lib")
    for name in [*PREDEFINED, "Game.Lib"]:
        editor_dll(game, name, mtime=1)
    fake = Fake(changed=["Assets/Editor/F.cs"])
    assert fake.main() == 0
    assert set(fake.built) == {*PREDEFINED, "Game.Lib"}
    assert fake.built.index("Game.Lib") < fake.built.index("Assembly-CSharp")


def test_a_predefined_assembly_without_sources_is_not_referenced(game):
    put(game, "Assets/S.cs")
    put(game, "Assembly-CSharp.csproj", csproj(linked("Assembly-CSharp-firstpass")))
    editor_dll(game, "Assembly-CSharp-firstpass")
    fake = Fake(changed=["Assets/S.cs"])
    assert fake.main() == 0
    assert "firstpass.dll" not in fake.copy("Assembly-CSharp")


def test_the_asmdef_decides_the_references_not_a_stale_csproj(game):
    cache = "Library/PackageCache/com.example.text@0.0.0"
    put(game, f"{cache}/Vendor.Text.asmdef", json.dumps({"name": "Vendor.Text"}))
    put(game, f"{cache}/Vendor.Text.asmdef.meta", f"guid: {GUID}\n")
    put(game, f"{cache}/nunit.framework.dll")
    put(game, "engine/UnityEngine.dll")
    asmdef(game, "Assets/Old", "Game.Old")
    asmdef(game, "Assets/Use", "Game.Use", references=[f"GUID:{GUID}", "Game.Gone"])
    items = [
        linked("Game.Old"),
        hinted("Game.Old", f"{BUILT}/Game.Old.dll"),
        hinted("Vendor.Stale", str(game / BUILT / "Vendor.Stale.dll").replace("/", "\\")),
        hinted("UnityEngine", "engine/UnityEngine.dll"),
        hinted("nunit.framework", f"{cache}/nunit.framework.dll"),
    ]
    put(game, "Game.Use.csproj", csproj(*items))
    for name in ("Game.Old", "Game.Gone", "Vendor.Stale", "Vendor.Text"):
        editor_dll(game, name)
    fake = Fake(changed=["Assets/Use/C.cs"])
    assert fake.main() == 0
    copy = fake.copy("Game.Use")
    assert "Vendor.Text.dll" in copy and "UnityEngine.dll" in copy and "nunit" in copy
    for gone in ("Game.Old", "Game.Gone", "Vendor.Stale"):
        assert gone not in copy


def test_test_assemblies_keep_the_runners_unity_adds(game):
    asmdef(game, "Assets/T", "Game.T", optionalUnityReferences=["TestAssemblies"])
    runner = "UnityEngine.TestRunner"
    put(game, "Game.T.csproj", csproj(hinted(runner, f"{BUILT}/{runner}.dll")))
    cache = "Library/PackageCache/com.example.runner@0.0.0"
    put(game, f"{cache}/{runner}.asmdef", json.dumps({"name": runner}))
    editor_dll(game, runner)
    fake = Fake(changed=["Assets/T/C.cs"])
    assert fake.main() == 0
    assert f"{runner}.dll" in fake.copy("Game.T")


def test_predefined_assemblies_reference_only_auto_referenced_asmdefs(game):
    asmdef(game, "Assets/Manual", "Game.Manual", autoReferenced=False)
    asmdef(game, "Assets/Auto", "Game.Auto")
    put(game, "Assets/S.cs")
    put(game, "Assembly-CSharp.csproj", csproj(linked("Game.Manual")))
    editor_dll(game, "Game.Manual")
    editor_dll(game, "Game.Auto")
    fake = Fake(changed=["Assets/S.cs"])
    assert fake.main() == 0
    copy = fake.copy("Assembly-CSharp")
    assert "Game.Auto.dll" in copy and "Game.Manual" not in copy


def test_a_failed_run_forgets_the_earlier_success(game):
    asmdef(game, "Assets/Core", "Game.Core")
    fake = Fake(changed=["Assets/Core/C.cs"])
    assert fake.main() == 0
    fake.code = 1
    assert fake.main("--force") == 1
    fake.code = 0
    assert fake.main() == 0
    assert len(fake.built) == 3


def test_editor_dlls_and_the_sdk_version_are_compile_inputs(game):
    asmdef(game, "Assets/Core", "Game.Core")
    fake = Fake(changed=["Assets/Core/C.cs"])
    assert fake.main() == 0 and fake.main() == 0 and len(fake.built) == 1
    editor_dll(game, "Vendor.New")
    assert fake.main() == 0 and len(fake.built) == 2
    fake.sdk = "9.0.001"
    assert fake.main() == 0 and len(fake.built) == 3


@pytest.mark.parametrize("name", ["Bad.asmdef", "Bad.asmref"])
@pytest.mark.parametrize("text", ['{"name": "Bad",', "[]"])
def test_a_broken_definition_fails_the_run_and_is_named(game, capsys, name, text):
    asmdef(game, "Assets/Core", "Game.Core")
    put(game, f"Assets/Bad/{name}", text)
    fake = Fake(changed=["Assets/Core/C.cs"])
    assert fake.main() == 1 and not fake.built
    assert f"Assets/Bad/{name}" in capsys.readouterr().out


@pytest.mark.parametrize("loop", [["Game.A", "Game.B"], ["Game.A", "Game.B", "Game.C"], ["Game.A"]])
def test_a_reference_cycle_fails_the_run_and_is_named(game, capsys, loop):
    for index, name in enumerate(loop):
        asmdef(game, f"Assets/{name}", name, references=[loop[(index + 1) % len(loop)]])
    fake = Fake(changed=["Assets/Game.A/C.cs"])
    assert fake.main() == 1 and not fake.built
    assert " -> ".join([*loop, loop[0]]) in capsys.readouterr().out
