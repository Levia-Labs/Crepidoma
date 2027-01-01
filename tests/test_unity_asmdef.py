import json
import os
import random

import pytest
import unity_asmdef as asm

GUID = "0123456789abcdef0123456789abcdef"


def put(root, path, text=""):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def asmdef(root, folder, name, refs=(), guid="", **extra):
    path = put(
        root,
        f"{folder}/{name}.asmdef",
        json.dumps({"name": name, "references": list(refs), **extra}),
    )
    if guid:
        put(root, f"{folder}/{name}.asmdef.meta", f"fileFormatVersion: 2\nguid: {guid}\n")
    return path


@pytest.fixture
def game(tmp_path):
    asmdef(tmp_path, "Assets/Core", "Game.Core", guid=GUID)
    asmdef(tmp_path, "Assets/Alpha", "Game.Alpha", refs=["GUID:" + GUID])
    asmdef(tmp_path, "Assets/Beta", "Game.Beta", refs=["Game.Alpha"])
    asmdef(
        tmp_path,
        "Assets/Tests",
        "Game.AlphaTests",
        refs=["Game.Alpha"],
        defineConstraints=["UNITY_INCLUDE_TESTS"],
    )
    put(tmp_path, "Assets/Core/A.cs")
    put(tmp_path, "Assets/Core/Deep/B.cs")
    put(tmp_path, "Assets/Core/Skipped~/C.cs")
    put(tmp_path, "Assets/Core/.hidden/D.cs")
    put(tmp_path, "Assets/Alpha/Part.cs")
    put(tmp_path, "Assets/Extra/Bonus.cs")
    put(tmp_path, "Assets/Extra/extra.asmref", json.dumps({"reference": "GUID:" + GUID}))
    put(tmp_path, "Assets/Loose.cs")
    put(tmp_path, "Assets/Editor/Tool.cs")
    put(tmp_path, "Assets/Plugins/Early.cs")
    return tmp_path


def names(paths, root):
    return sorted(p.relative_to(root).as_posix() for p in paths)


def test_sources_follow_unitys_folder_rule(game):
    found = asm.scan(game)
    assert names(found.sources("Game.Core"), game) == [
        "Assets/Core/A.cs",
        "Assets/Core/Deep/B.cs",
        "Assets/Extra/Bonus.cs",
    ]
    assert names(found.sources("Assembly-CSharp"), game) == ["Assets/Loose.cs"]
    assert names(found.sources("Assembly-CSharp-Editor"), game) == ["Assets/Editor/Tool.cs"]
    assert names(found.sources("Assembly-CSharp-firstpass"), game) == ["Assets/Plugins/Early.cs"]


def test_owning_assembly(game):
    found = asm.scan(game)
    assert found.owner("Assets/Core/Deep/B.cs") == "Game.Core"
    assert found.owner("Assets/Extra/Deleted.cs") == "Game.Core"
    assert found.owner("Assets/Loose.cs") == "Assembly-CSharp"
    assert found.owner("Packages/x/NoAsmdef.cs") is None


def test_plan_adds_referencing_tests_or_all_dependents(game):
    found = asm.scan(game)
    assert found.plan((), ["Assets/Alpha/Part.cs", "a.txt"]) == {"Game.Alpha", "Game.AlphaTests"}
    assert found.plan(("Game.Core",), (), tests=False) == {"Game.Core"}
    assert found.plan(("Game.Core",), (), dependents=True) == {
        "Game.Core",
        "Game.Alpha",
        "Game.Beta",
        "Game.AlphaTests",
        # Unity's predefined assemblies reference every auto-referenced asmdef.
        "Assembly-CSharp-firstpass",
        "Assembly-CSharp",
        "Assembly-CSharp-Editor",
    }


@pytest.mark.parametrize(
    ("extra", "seen_by"),
    [
        ({"includePlatforms": ["Editor"]}, {"Assembly-CSharp-Editor"}),
        ({"autoReferenced": False}, set()),
    ],
)
def test_dependents_are_the_predefined_assemblies_that_see_it(game, extra, seen_by):
    asmdef(game, "Assets/Tool", "Game.Tool", **extra)
    put(game, "Assets/Tool/T.cs")
    assert asm.scan(game).dependents({"Game.Tool"}) == seen_by


@pytest.mark.parametrize(
    "mark",
    [
        {"defineConstraints": ["UNITY_INCLUDE_TESTS"]},
        {"optionalUnityReferences": ["TestAssemblies"]},
        {"precompiledReferences": ["nunit.framework.dll"]},
    ],
)
def test_test_assemblies_are_read_from_the_asmdef(tmp_path, mark):
    asmdef(tmp_path, "Assets/a", "One", includePlatforms=["Editor"], **mark)
    asmdef(tmp_path, "Assets/b", "Two", **mark)
    asmdef(tmp_path, "Assets/c", "ThreeTests")
    found = asm.scan(tmp_path)
    assert found.test_mode("Assets/a/X.cs") == "edit"
    assert found.test_mode("Assets/b/X.cs") == "play"
    assert found.test_mode("Assets/c/X.cs") is None
    assert found.test_mode("Assets/Editor/X.cs") == "edit"


def test_edited_dependencies_are_stale(game):
    found = asm.scan(game)
    built = game / "Library" / "ScriptAssemblies"
    dll = put(game, "Library/ScriptAssemblies/Game.Core.dll")
    os.utime(dll, (4_000_000_000, 4_000_000_000))
    assert found.stale({"Game.Alpha"}, built) == set()
    os.utime(dll, (1, 1))
    assert found.stale({"Game.Alpha"}, built) == {"Game.Core"}


def test_build_order_property():
    rng = random.Random(11)  # noqa: S311
    for _ in range(200):
        nodes = [f"a{i}" for i in range(rng.randint(1, 8))]
        deps = {n: set(rng.sample(nodes[:i], rng.randint(0, i))) for i, n in enumerate(nodes)}
        targets = set(rng.sample(nodes, rng.randint(1, len(nodes))))
        order = asm.build_order(targets, deps)
        assert sorted(order) == sorted(targets)
        for name in order:
            assert all(order.index(d) < order.index(name) for d in deps[name] & targets)


@pytest.mark.parametrize(
    "changed",
    [
        "Assets/Plugins/lib.dll",
        "Packages/manifest.json",
        "ProjectSettings/ProjectSettings.asset",
        "Assets/csc.rsp",
        "Assets/Gone/Gone.asmdef",
    ],
)
def test_a_change_that_reaches_everything_plans_every_assembly(game, changed):
    names = asm.scan(game).plan((), [changed])
    assert {"Game.Core", "Game.Alpha", "Game.Beta", "Assembly-CSharp"} <= names
    assert "Assembly-CSharp-Editor" in names
