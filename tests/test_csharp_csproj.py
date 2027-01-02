from __future__ import annotations

import random
import re
from pathlib import Path, PureWindowsPath

import csharp_csproj
import pytest
from csharp_layout import NotNow

ITEM = re.compile(r'<Compile Include="([^"]*)"')

PROJ = (
    "<Project>\n  <PropertyGroup><AssemblyName>Game</AssemblyName></PropertyGroup>\n  <ItemGroup>\n"
    '    <Compile Include="Assets\\Game\\Gone.cs" />\n  </ItemGroup>\n</Project>\n'
)


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def world(tmp_path):
    put(tmp_path, "Assets/Game/Game.asmdef", '{"name": "Game"}')
    put(tmp_path, "Assets/Game/Game.asmdef.meta", "guid: 0123456789abcdef0123456789abcdef\n")
    put(tmp_path, "Assets/Game/New.cs")
    put(tmp_path, "Assets/Game/Sub/R&D.cs")
    put(tmp_path, "Assets/Game/Other/Other.asmdef", '{"name": "Other"}')
    put(tmp_path, "Assets/Game/Other/Skip.cs")
    put(tmp_path, "Assets/Game/Samples~/Hidden.cs")
    put(
        tmp_path,
        "Assets/Ed/Game.Ed.asmref",
        '{"reference": "GUID:0123456789abcdef0123456789abcdef"}',
    )
    put(tmp_path, "Assets/Ed/Extra.cs")
    put(tmp_path, "Game.csproj", PROJ)
    return tmp_path


def test_items_follow_disk(world):
    assert csharp_csproj.sync(world) == ["Game.csproj"]
    text = (world / "Game.csproj").read_text(encoding="utf-8-sig")
    for name in ("Assets\\Game\\New.cs", "Assets\\Game\\Sub\\R&amp;D.cs", "Assets\\Ed\\Extra.cs"):
        assert f'Include="{name}"' in text
    for name in ("Gone.cs", "Skip.cs", "Hidden.cs"):
        assert name not in text


def test_second_sync_changes_nothing(world):
    csharp_csproj.sync(world)
    assert csharp_csproj.sync(world) == []


def test_check_mode_leaves_the_file_untouched(world):
    assert csharp_csproj.sync(world, write=False) == ["Game.csproj"]
    assert "Gone.cs" in (world / "Game.csproj").read_text(encoding="utf-8")


def test_unknown_assemblies_and_broken_asmdefs_are_left_alone(world):
    put(world, "Plain.csproj", PROJ.replace(">Game<", ">Nobody<"))
    put(world, "Assets/Bad/Bad.asmdef", "{")
    assert csharp_csproj.sync(world) == ["Game.csproj"]


def listing(name, *items):
    rows = "".join(f'    <Compile Include="{item}" />\n' for item in items)
    return (
        f"<Project>\n  <AssemblyName>{name}</AssemblyName>\n"
        f"  <ItemGroup>\n{rows}  </ItemGroup>\n</Project>\n"
    )


def compiled(project, name):
    text = (project / f"{name}.csproj").read_text(encoding="utf-8-sig")
    # Not `.parts`: the root of a POSIX path would become a folder named "\".
    return {Path(project, PureWindowsPath(item).as_posix()) for item in ITEM.findall(text)}


GUID = "89abcdef0123456789abcdef01234567"
KIT = "Library/PackageCache/com.example.kit@1/Runtime"
CACHED = KIT.replace("/", "\\")


@pytest.fixture(params=["", "my apps/the client"], ids=["root", "nested"])
def outer(request, tmp_path):
    """A project whose asmrefs extend assemblies declared by packages."""
    project = tmp_path / request.param / "game"
    put(project, f"{KIT}/Kit.asmdef", '{"name": "Kit"}')
    put(project, f"{KIT}/Kit.asmdef.meta", f"guid: {GUID}")
    put(project, f"{KIT}/Core.cs")
    put(project, f"{KIT}/Own/Own.asmdef", '{"name": "O"}')
    put(project, f"{KIT}/Own/Skip.cs")
    put(project, "Assets/Add/Kit.asmref", f'{{"reference": "GUID:{GUID}"}}')
    put(project, "Assets/Add/Extra.cs")
    return project


def test_an_asmref_into_a_package_keeps_and_completes_its_items(outer):
    put(outer, "Kit.csproj", listing("Kit", f"{CACHED}\\Core.cs", f"{CACHED}\\Deleted.cs"))
    assert csharp_csproj.sync(outer) == ["Kit.csproj"]
    expected = {outer / KIT / "Core.cs", outer / "Assets/Add/Extra.cs"}
    assert compiled(outer, "Kit") == expected
    assert csharp_csproj.sync(outer) == []
    assert csharp_csproj.unresolved(outer) == []


def test_a_local_file_package_is_resolved(outer):
    shared = outer.parent / "shared kit"
    put(shared, "Shared.asmdef", '{"name": "Shared"}')
    put(shared, "Deep/Impl.cs")
    manifest = '{"dependencies": {"com.example.s": "file:../../shared kit"}}'
    put(outer, "Packages/manifest.json", manifest)
    put(outer, "Assets/More/Shared.asmref", '{"reference": "Shared"}')
    put(outer, "Assets/More/Plus.cs")
    put(outer, "Shared.csproj", listing("Shared"))
    assert csharp_csproj.sync(outer) == ["Shared.csproj"]
    assert compiled(outer, "Shared") == {shared / "Deep/Impl.cs", outer / "Assets/More/Plus.cs"}
    assert csharp_csproj.unresolved(outer) == []


def test_an_asmdef_found_nowhere_keeps_the_items_and_is_named(outer):
    held = outer.parent / "vendor" / "Held.cs"
    put(held.parent, held.name)
    put(outer, "Assets/Lost/Lost.asmref", '{"reference": "Ghost"}')
    put(outer, "Assets/Lost/Mine.cs")
    put(outer, "Ghost.csproj", listing("Ghost", str(held), "Assets\\Lost\\Gone.cs"))
    assert csharp_csproj.sync(outer) == ["Ghost.csproj"]
    assert compiled(outer, "Ghost") == {held, outer / "Assets/Lost/Mine.cs"}
    assert csharp_csproj.unresolved(outer) == ["Ghost"]


def test_no_item_on_disk_is_ever_cut_from_a_package_assembly(tmp_path):
    rng = random.Random(11)  # noqa: S311 - seeded test data
    put(tmp_path, "Assets/A/Ref.asmref", '{"reference": "Ghost"}')
    put(tmp_path, "Assets/A/Own.cs")
    for number in range(40):
        names = [f"any/{number}/{n}.cs" for n in range(rng.randrange(1, 6))]
        kept = [name for name in names if rng.random() < 0.6]
        for name in kept:
            put(tmp_path, name)
        put(tmp_path, "Ghost.csproj", listing("Ghost", *(n.replace("/", "\\") for n in names)))
        csharp_csproj.sync(tmp_path)
        assert compiled(tmp_path, "Ghost") == {tmp_path / n for n in [*kept, "Assets/A/Own.cs"]}


def test_sync_refuses_to_lose_a_file_still_on_disk(world):
    csharp_csproj.sync(world)
    put(world, "Assets/Game/Sub/Fresh.asmdef", '{"name": "Fresh"}')
    put(world, "Assets/Game/Added.cs")
    before = (world / "Game.csproj").read_bytes()
    with pytest.raises(NotNow, match=r"Game\.csproj.*R&D\.cs"):
        csharp_csproj.sync(world)
    assert (world / "Game.csproj").read_bytes() == before
    assert csharp_csproj.sync(world, write=False) == ["Game.csproj"]


def test_a_file_that_moves_to_another_project_is_not_lost(world):
    csharp_csproj.sync(world)
    put(world, "Assets/Game/Sub/Fresh.asmdef", '{"name": "Fresh"}')
    put(world, "Fresh.csproj", listing("Fresh"))
    assert csharp_csproj.sync(world) == ["Fresh.csproj", "Game.csproj"]


def test_new_sources_of_a_local_package_make_its_project_stale(outer):
    shared = outer.parent / "shared kit"
    put(shared, "Shared.asmdef", '{"name": "Shared"}')
    put(shared, "Old.cs")
    put(shared, "Bare/Bare.asmdef", '{"name": "Bare"}')
    put(shared, "Bare/B.cs")
    manifest = '{"dependencies": {"com.example.s": "file:../../shared kit"}}'
    put(outer, "Packages/manifest.json", manifest)
    put(outer, "Shared.csproj", listing("Shared", str(shared / "Old.cs")))
    assert csharp_csproj.sync(outer) == []
    assert csharp_csproj.unbuilt(outer)[1] == ["Bare", "Kit"]
    put(shared, "Broken.cs")
    assert csharp_csproj.sync(outer) == ["Shared.csproj"]
    assert compiled(outer, "Shared") == {shared / "Old.cs", shared / "Broken.cs"}


def test_a_local_package_around_the_project_lists_nothing_twice(tmp_path):
    project = tmp_path / "package" / "Sample~" / "game"
    put(tmp_path, "package/Lib.asmdef", '{"name": "Lib"}')
    put(tmp_path, "package/L.cs")
    put(project, "Assets/Code/A.cs")
    put(project, "Packages/manifest.json", '{"dependencies": {"x": "file:../../.."}}')
    sources = csharp_csproj.assembly_sources(project)
    assert sources["Assembly-CSharp"] == ["Assets\\Code\\A.cs"]
    assert sources["Lib"] == [str(tmp_path / "package" / "L.cs")]
