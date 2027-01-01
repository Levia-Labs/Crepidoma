"""csharp:unused:check: encodings, asset shapes, and everything that is named when not searched."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).parent))  # importlib mode: the shared repo builder is a sibling
from test_csharp_unused_cases import CODE, GUID, OTHER_GUID, PROJECT, git, put, repo  # noqa: F401

GONE = "public class Gone { public void OnPressed() { } }\n"
USE = "class A { Gone g; }\n"
TYPE = "Game.Gone, Assembly-CSharp"

# id: (file in the repository, its content, exit code, text the output must hold)
FILES = {
    "override of an event method": (
        f"{PROJECT}/Assets/B.prefab",
        "      propertyPath: m_Calls.Array.data[0].m_MethodName\n      value: OnPressed\n",
        1,
        "B.prefab:2: OnPressed",
    ),
    "override of a type string": (
        f"{PROJECT}/Assets/B.prefab",
        f"      value: {TYPE}\n",
        1,
        "B.prefab:1: Gone",
    ),
    "type string under any key": (
        f"{PROJECT}/Assets/C.asset",
        f"  handler: {TYPE}\n",
        1,
        "C.asset:1: Gone",
    ),
    "axaml": (f"{PROJECT}/ui/Main.axaml", "<local:Gone />\n", 1, "Main.axaml:1: Gone"),
    "config": (f"{PROJECT}/app.config", f'<add type="{TYPE}"/>\n', 1, "app.config:1: Gone"),
    "resx": (f"{PROJECT}/a.resx", f"<value>{TYPE}</value>\n", 1, "a.resx:1: Gone"),
    "utf-16 source": (f"{PROJECT}/{CODE}/U.cs", USE.encode("utf-16"), 1, "U.cs:1: Gone"),
    "utf-16 source without a mark": (
        f"{PROJECT}/{CODE}/U.cs",
        USE.encode("utf-16-le"),
        1,
        "U.cs:1: Gone",
    ),
    "utf-16 asset": (
        f"{PROJECT}/Assets/U.prefab",
        f"  m_Script: {{guid: {GUID}}}\n".encode("utf-16"),
        1,
        "U.prefab:1: Gone script GUID",
    ),
    "source that cannot be decoded": (
        f"{PROJECT}/{CODE}/L.cs",
        "class L { } // za\u017c\u00f3\u0142\u0107\n".encode("cp1250"),
        3,
        "L.cs (undecodable)",
    ),
}


@pytest.mark.parametrize("case", FILES.values(), ids=FILES.keys())
def test_file_case(repo, case):  # noqa: F811
    rel, content, expected, text = case
    repo.code("Gone.cs", GONE)
    put(repo.top, rel, content)
    repo.commit()
    repo.remove("Gone.cs")

    code, out = repo.check()

    assert code == expected, out
    assert text in out, out


def test_submodule_that_is_not_checked_out_is_named(repo):  # noqa: F811
    repo.code("Gone.cs", GONE)
    repo.commit()
    head = "0123456789012345678901234567890123456789"
    git(repo.top, "update-index", "--add", "--cacheinfo", f"160000,{head},{PROJECT}/vendor/lib")
    (repo.root / "vendor/lib").mkdir(parents=True)
    git(repo.top, "commit", "-qm", "sub")
    repo.remove("Gone.cs")

    code, out = repo.check()

    assert code == 3, out
    assert "vendor/lib (submodule not checked out)" in out


def test_removed_submodule_is_not_judged(repo):  # noqa: F811
    repo.code("Gone.cs", GONE)
    repo.commit()
    head = "0123456789012345678901234567890123456789"
    git(repo.top, "update-index", "--add", "--cacheinfo", f"160000,{head},{PROJECT}/vendor/lib")
    git(repo.top, "commit", "-qm", "sub")
    git(repo.top, "rm", "-q", "--cached", f"{PROJECT}/vendor/lib")

    code, out = repo.check()

    assert code == 3, out
    assert "vendor/lib (submodule removed or moved)" in out


def test_file_outside_the_sparse_checkout(repo):  # noqa: F811
    repo.code("Gone.cs", GONE)
    put(repo.root, "Assets/Far/F.cs", "class F { Gone g; }\n")
    repo.commit()
    git(repo.top, "sparse-checkout", "set", "--no-cone", "/*", "!/apps/My Client/Assets/Far/")

    code, out = repo.check(f"{CODE}/Gone.cs")

    assert code == 3, out
    assert "F.cs (outside the sparse checkout)" in out


def test_ignored_source_is_named(repo):  # noqa: F811
    repo.code("Gone.cs", GONE)
    put(repo.top, ".gitignore", "Secret.cs\n")
    put(repo.root, f"{CODE}/Secret.cs", "class S { Gone g; }\n")
    repo.commit()
    repo.remove("Gone.cs")

    code, out = repo.check()

    assert code == 3, out
    assert "Secret.cs (ignored by git)" in out


@pytest.mark.parametrize("folder", ["Old~", ".old"])
def test_move_into_a_folder_unity_ignores_is_a_deletion(repo, folder):  # noqa: F811
    repo.code("Gone.cs", GONE)
    repo.code("A.cs", USE, OTHER_GUID)
    repo.commit()
    (repo.root / CODE / folder).mkdir()
    for suffix in (".cs", ".cs.meta"):
        git(repo.root, "mv", f"{CODE}/Gone{suffix}", f"{CODE}/{folder}/Gone{suffix}")

    code, out = repo.check()

    assert code == 1, out
    assert "A.cs:1: Gone" in out
