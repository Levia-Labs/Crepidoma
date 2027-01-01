"""csharp:unused:check, second table: declarations and text shapes that once read as no use."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).parent))  # importlib mode: the shared repo builder is a sibling
from test_csharp_unused_cases import OTHER_GUID, STAYS, WIDGET, part, repo  # noqa: F401

NAMESPACED = "namespace Old.Things { public class Widget { } }\n"
SPLIT_HEAD = """public partial class Box
{
#if FAST
    public void Quick()
#else
    public void Slow()
#endif
    {
    }
}
"""

# id: (removed file text, staying files, exit code, texts the output must hold)
CASES = {
    "base list on the removed part": (
        "public partial class Box : Base { }\n",
        STAYS,
        3,
        ["Box: base Base"],
    ),
    "interface on the removed part": (
        "public partial class Box : System.IDisposable { }\n",
        STAYS,
        3,
        ["base System.IDisposable"],
    ),
    "attribute on the removed part": (
        '[Menu("a")]\npublic partial class Box { }\n',
        STAYS,
        3,
        ['Box: [Menu("a")]'],
    ),
    "constraint on the removed part": (
        "public partial class Box<T> where T : new() { }\n",
        {"Box.cs": "public partial class Box<T> { }\n"},
        3,
        ["where T:new()"],
    ),
    "a staying part carries the same ones": (
        "[Note]\npublic partial class Box : Base { }\n",
        {"Box.cs": "[Note]\npublic partial class Box : Base { }\n"},
        0,
        ["no use found by text search", "is no proof", "csharp:build"],
    ),
    "using of a namespace that goes": (
        NAMESPACED,
        {"A.cs": "using Old.Things;\nclass A { }\n"},
        1,
        ["A.cs:1: Old.Things namespace"],
    ),
    "qualified name of a parent namespace that goes": (
        NAMESPACED,
        {"A.cs": "class A { object o = typeof(global::Old . Other); }\n"},
        1,
        ["A.cs:1: Old namespace"],
    ),
    "namespace another file still declares": (
        NAMESPACED,
        {"A.cs": "using Old.Things;\nnamespace Old.Things { class Rest { } }\n"},
        0,
        ["no use found"],
    ),
    "extension returning a tuple": (
        "public static class Ext { public static (int, int) Pair(this int v) => (v, v); }\n",
        {"A.cs": "class A { object o = 1.Pair(); }\n"},
        1,
        ["Pair in code"],
    ),
    "extension returning an array of a nested generic": (
        "public static class Ext { public static Outer<int>.Inner[] Many(this int v) => null; }\n",
        {"A.cs": "class A { object o = 1.Many(); }\n"},
        1,
        ["Many in code"],
    ),
    "declared with an at sign": (
        "public class @Widget { }\n",
        {"A.cs": "class A { Widget w; }\n"},
        1,
        ["Widget in code"],
    ),
    "keyword used as a name": (
        "public class @event { }\n",
        {"A.cs": "class A { @event e; }\n"},
        1,
        ["@event in code"],
    ),
    "unicode escape in the use": (
        WIDGET,
        {"A.cs": "class A { W\\u0069dget w; }\n"},
        1,
        ["Widget in code"],
    ),
    "member declared only in another if branch": (
        SPLIT_HEAD,
        {**STAYS, "A.cs": "class A { void B(Box b) => b.Slow(); }\n"},
        1,
        ["Slow in code"],
    ),
    "query method behind query syntax": (
        "public static class Ext { public static Box Where(this Box b, object f) => b; }\n",
        {"A.cs": "class A { object o = from x in box where x select x; }\n"},
        3,
        ["Ext.Where"],
    ),
    "query method of a removed type": (
        "public class Seq { public Seq SelectMany(object a) => this; }\n",
        {},
        3,
        ["Seq.SelectMany"],
    ),
    "dispose of a removed type": (
        "public struct Scope { public void Dispose() { } }\n",
        {},
        3,
        ["Scope.Dispose"],
    ),
}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_review_case(repo, case):  # noqa: F811
    removed, stays, expected, texts = case
    repo.code("Gone.cs", removed)
    for name, text in stays.items():
        repo.code(name, text, OTHER_GUID)
    repo.commit()
    repo.remove("Gone.cs")

    code, out = repo.check()

    assert code == expected, out
    for text in texts:
        assert text in out, out
