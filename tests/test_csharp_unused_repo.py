"""csharp:unused:check over the repository: assets, the index, renames and long answers."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).parent))  # importlib mode: the shared repo builder is a sibling
from test_csharp_unused_cases import CODE, GUID, OTHER_GUID, PROJECT, git, put, repo  # noqa: F401

GONE = "public class Gone { public int Size { get; set; } }\n"
TALL = "public class Gone\n{\n    public int Size;\n    public int Tall;\n}\n"
POINTER = "version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 1\n"

# id: (file in the repository, its content, exit code, text the output must hold)
ASSETS = {
    "prefab outside the project": (
        "shared/A.prefab",
        f"  m_Script: {{guid: {GUID}}}\n",
        1,
        "A.prefab:1: Gone script GUID",
    ),
    "prefab in a local package": (
        f"{PROJECT}/vendor/pack/A.prefab",
        f"  m_Script: {{guid: {GUID}}}\n",
        1,
        "A.prefab:1: Gone script GUID",
    ),
    "xaml": (f"{PROJECT}/ui/Main.xaml", '<local:Gone x:Name="a" />\n', 1, "Main.xaml:1: Gone"),
    "razor": (f"{PROJECT}/ui/Main.razor", "@inject Gone Service\n", 1, "Main.razor:1: Gone"),
    "cshtml": (f"{PROJECT}/ui/Main.cshtml", "@model Gone\n", 1, "Main.cshtml:1: Gone"),
    "uxml": (f"{PROJECT}/Assets/Main.uxml", "<Game.Gone />\n", 1, "Main.uxml:1: Gone"),
    "link.xml": (
        f"{PROJECT}/Assets/link.xml",
        '<type fullname="Game.Gone"/>\n',
        1,
        "link.xml:1: Gone",
    ),
    "UnityEvent property setter": (
        f"{PROJECT}/Assets/B.prefab",
        "  m_MethodName: set_Size\n",
        1,
        "B.prefab:1: Size Unity event",
    ),
    "binary asset": (f"{PROJECT}/Assets/Blob.asset", b"\x00\x01\x02", 3, "Blob.asset"),
    "large file pointer": (f"{PROJECT}/Assets/Big.prefab", POINTER, 3, "Big.prefab"),
}


@pytest.mark.parametrize("case", ASSETS.values(), ids=ASSETS.keys())
def test_asset_case(repo, case):  # noqa: F811
    rel, content, expected, text = case
    repo.code("Gone.cs", GONE)
    put(repo.top, rel, content)
    repo.commit()
    repo.remove("Gone.cs")

    code, out = repo.check()

    assert code == expected, out
    assert text in out, out


def test_staying_files_are_read_from_the_index(repo):  # noqa: F811
    repo.code("Gone.cs", GONE)
    repo.code("Staged.cs", "class A { Gone g; }\n", OTHER_GUID)
    repo.code("Later.cs", "class B { }\n", OTHER_GUID)
    repo.commit()
    repo.remove("Gone.cs")
    put(repo.root, f"{CODE}/Staged.cs", "class A { }\n")
    put(repo.root, f"{CODE}/Later.cs", "class B { Gone g; }\n")

    code, out = repo.check()

    assert code == 1, out
    assert "Staged.cs:1: Gone" in out and "Later.cs" not in out


def test_named_files_are_checked_against_the_disk(repo):  # noqa: F811
    repo.code("Gone.cs", GONE)
    repo.code("Later.cs", "class B { }\n", OTHER_GUID)
    repo.commit()
    put(repo.root, f"{CODE}/Later.cs", "class B { Gone g; }\n")

    code, out = repo.check(f"{CODE}/Gone.cs")

    assert code == 1, out
    assert "Later.cs:1: Gone" in out


def test_rename_keeping_the_guid_is_no_deletion(repo):  # noqa: F811
    repo.code("Gone.cs", TALL)
    repo.code("A.cs", "class A { Gone g; }\n", OTHER_GUID)
    repo.commit()
    (repo.root / CODE / "Sub").mkdir()
    for suffix in (".cs", ".cs.meta"):
        git(repo.root, "mv", f"{CODE}/Gone{suffix}", f"{CODE}/Sub/Gone{suffix}")

    code, out = repo.check()

    assert code == 3, out
    assert "nothing checked" in out


def test_rename_with_another_guid_is_a_deletion(repo):  # noqa: F811
    repo.code("Gone.cs", TALL)
    repo.code("A.cs", "class A { Gone g; }\n", OTHER_GUID)
    repo.commit()
    git(repo.root, "mv", f"{CODE}/Gone.cs", f"{CODE}/Moved.cs")
    git(repo.root, "rm", "-q", f"{CODE}/Gone.cs.meta")
    put(repo.root, f"{CODE}/Moved.cs.meta", "guid: 00000000000000000000000000000000\n")
    git(repo.root, "add", f"{CODE}/Moved.cs.meta")

    code, out = repo.check()

    assert code == 1, out
    assert "A.cs:1: Gone" in out


def test_rename_that_drops_a_member_is_not_judged(repo):  # noqa: F811
    repo.code("Gone.cs", TALL)
    repo.commit()
    for suffix in (".cs", ".cs.meta"):
        git(repo.root, "mv", f"{CODE}/Gone{suffix}", f"{CODE}/Moved{suffix}")
    put(repo.root, f"{CODE}/Moved.cs", TALL.replace("    public int Tall;\n", ""))
    git(repo.root, "add", f"{CODE}/Moved.cs")

    code, out = repo.check()

    assert code == 3, out
    assert "Gone.Tall" in out


def test_many_uses_are_grouped_by_file_with_counts(repo):  # noqa: F811
    repo.code("Gone.cs", GONE)
    repo.code("A.cs", "class A\n{\n" + "    Gone g;\n" * 30 + "}\n", OTHER_GUID)
    repo.commit()
    repo.remove("Gone.cs")

    code, out = repo.check("--report", "all.txt")

    assert code == 1, out
    assert "30 possible uses" in out and "A.cs: Gone x30" in out
    assert (repo.top / "all.txt").read_text(encoding="utf-8").count("A.cs:") == 30
