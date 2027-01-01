"""csharp:graph: DLL references, overrideReferences, asmref and forbidding a DLL."""

from __future__ import annotations

import json

import csharp_graph
import pytest

GUID = "0123456789abcdef0123456789abcdef"
PACK = "Library/PackageCache/com.example.pack@0000000"


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def asmdef(root, folder, name, **data):
    put(root, f"{folder}/{name}.asmdef", json.dumps({"name": name, **data}))


def forbid(root, source, target):
    put(root, "crepidoma.toml", f'[[csharp.graph.forbid]]\nfrom = "{source}"\nto = "{target}"\n')


@pytest.fixture(params=["", "apps/My Client"], ids=["root", "nested"])
def unity(request, tmp_path, monkeypatch, capsys):
    root = tmp_path / request.param
    put(root, "ProjectSettings/ProjectVersion.txt")
    monkeypatch.chdir(root)

    def run(*args):
        code = csharp_graph.main(list(args))
        out = capsys.readouterr()
        return code, out.out + out.err

    return root, run


def plugin(root, explicit):
    put(root, "Assets/Plugins/Json.Lib.dll")
    text = f"PluginImporter:\n  isExplicitlyReferenced: {explicit}\n"
    put(root, "Assets/Plugins/Json.Lib.dll.meta", text)


@pytest.mark.parametrize("pattern", ["Json.Lib.dll", "Json.Lib", "Json.*"])
def test_precompiled_reference_is_an_edge_a_rule_can_forbid(unity, pattern):
    root, run = unity
    plugin(root, 1)
    asmdef(
        root, "Assets/Core", "Core", overrideReferences=True, precompiledReferences=["Json.Lib.dll"]
    )
    assert run("--json")[1].count('"Json.Lib.dll"') == 1
    forbid(root, "Core", pattern)

    code, out = run()

    assert code == 1, out
    assert "forbidden: Core -> Json.Lib.dll" in out


def test_without_override_every_automatic_dll_is_referenced(unity):
    root, run = unity
    plugin(root, 0)
    asmdef(root, "Assets/Core", "Core")
    forbid(root, "Core", "Json.Lib.dll")

    code, out = run()

    assert code == 1, out
    assert "Core -> Json.Lib.dll" in out and "overrideReferences is off" in out


@pytest.mark.parametrize(("explicit", "override"), [(1, False), (0, True)])
def test_dll_that_is_not_referenced_passes(unity, explicit, override):
    root, run = unity
    plugin(root, explicit)
    asmdef(root, "Assets/Core", "Core", overrideReferences=override)
    forbid(root, "Core", "Json.Lib.dll")

    code, out = run()

    assert code == 0, out


def test_asmref_into_a_package_assembly_brings_its_references(unity):
    root, run = unity
    asmdef(root, "Assets/Core", "Core")
    asmdef(root, f"{PACK}/Runtime", "Pack.Runtime", references=["Core"])
    put(root, f"{PACK}/Runtime/Pack.Runtime.asmdef.meta", f"guid: {GUID}\n")
    put(root, "Assets/Extra/Extra.asmref", json.dumps({"reference": f"GUID:{GUID}"}))

    data = json.loads(run("--json")[1])

    assert data["assemblies"]["Pack.Runtime"]["refs"] == ["Core"]
    assert data["assemblies"]["Pack.Runtime"]["asmrefs"] == ["Assets/Extra/Extra.asmref"]


def test_asmref_to_nothing_is_not_a_pass_under_rules(unity):
    root, run = unity
    asmdef(root, "Assets/Core", "Core")
    put(root, "Assets/Extra/Extra.asmref", json.dumps({"reference": "No.Such"}))
    code, out = run()
    assert code == 3
    assert "unresolved reference Assets/Extra/Extra.asmref: No.Such" in out
    forbid(root, "Core", "Core")

    assert run()[0] == 3


def test_dotnet_dll_reference_is_forbidden_by_file_name(tmp_path, monkeypatch, capsys):
    put(tmp_path, "Game.sln", 'Project = "A.csproj"')
    text = '<Project><ItemGroup><Reference Include="Json.Lib" /></ItemGroup></Project>'
    put(tmp_path, "src/Core/Core.csproj", text)
    forbid(tmp_path, "Core", "Json.Lib.dll")
    monkeypatch.chdir(tmp_path)

    assert csharp_graph.main([]) == 1
    assert "forbidden: Core -> Json.Lib" in capsys.readouterr().out
