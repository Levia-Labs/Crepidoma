"""csharp:unused:check, one row per way a use can hide: nothing a text search can see is dropped."""

from __future__ import annotations

import subprocess

import csharp_unused
import pytest

GUID = "0123456789abcdef0123456789abcdef"
OTHER_GUID = "fedcba9876543210fedcba9876543210"
PROJECT = "apps/My Client"
CODE = "Assets/Über Stuff"


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))


def git(repo, *args):
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "-C", str(repo), *identity, *args], check=True, capture_output=True)


class Repo:
    def __init__(self, top, capsys):
        self.top, self.root, self.capsys = top, top / PROJECT, capsys
        put(self.root, "ProjectSettings/ProjectVersion.txt")
        git(top, "init", "-q")

    def code(self, name, text, guid=GUID):
        put(self.root, f"{CODE}/{name}", text)
        put(self.root, f"{CODE}/{name}.meta", f"guid: {guid}\n")

    def commit(self):
        git(self.top, "add", "-A")
        git(self.top, "commit", "-qm", "x")

    def remove(self, *names):
        for name in names:
            git(self.root, "rm", "-q", f"{CODE}/{name}", f"{CODE}/{name}.meta")

    def check(self, *args):
        code = csharp_unused.main(["--project", PROJECT, *args])
        out = self.capsys.readouterr()
        return code, out.out + out.err


@pytest.fixture
def repo(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    return Repo(tmp_path, capsys)


def part(body, name="Box"):
    return f"public partial class {name}\n{{\n    {body}\n}}\n"


STAYS = {"Box.cs": part("")}
TAG = "public class TagAttribute : System.Attribute { }\n"
WIDGET = "public class Widget { }\n"

# id: (removed file text, staying files, exit code, texts the output must hold)
CASES = {
    "field named like its type": (
        "public class Settings { }\n",
        {"A.cs": "class A { public Settings Settings; }\n"},
        1,
        ["A.cs:1: Settings in code"],
    ),
    "call on a line that declares the same name": (
        part("public void Save() { }"),
        {**STAYS, "B.cs": "class B { Box a; void Save() => a.Save(); }\n"},
        1,
        ["B.cs:1: Save in code"],
    ),
    "another declaration of the name alone is no use": (
        "public class Settings { }\n",
        {"A.cs": "class Other { int Settings; void Settings_() { } }\n"},
        0,
        ["no use found by text search", "csharp:build"],
    ),
    "constructor of another type of the name is no use": (
        f"namespace Old {{ {WIDGET} }}\n",
        {"A.cs": "namespace New { public class Widget { public Widget() { } } }\n"},
        0,
        ["no use found by text search"],
    ),
    "attribute in a list": (
        TAG,
        {"A.cs": "[System.Serializable, Tag]\nclass A { }\n"},
        1,
        ["A.cs:1: Tag in code"],
    ),
    "attribute with a target": (
        TAG,
        {"A.cs": "class A { [field: Tag] int X { get; set; } }\n"},
        1,
        ["A.cs:1: Tag"],
    ),
    "attribute with its suffix": (
        TAG,
        {"A.cs": "class A { System.Type t = typeof(TagAttribute); }\n"},
        1,
        ["TagAttribute in code"],
    ),
    "short attribute name outside brackets": (
        TAG,
        {"A.cs": "class A { void B() { var Tag = 1; } }\n"},
        0,
        [],
    ),
    "extension with an attribute before this": (
        "public static class Ext { public static int Twice([Note] this int v) => v; }\n",
        {"A.cs": "class A { int B() => 2.Twice(); }\n"},
        1,
        ["Twice in code"],
    ),
    "extension with a modifier before this": (
        "public static class Ext { public static int Twice<T>(in this T v) => 0; }\n",
        {"A.cs": "class A { int B(int n) => n.Twice(); }\n"},
        1,
        ["Twice in code"],
    ),
    "nested type": (
        "public class Outer { public class Inner { } }\n",
        {"A.cs": "using static Outer;\nclass A { Inner x; }\n"},
        1,
        ["A.cs:2: Inner"],
    ),
    "member of a generic partial type": (
        part("public void Drain() { }", "Pool<T>"),
        {"Pool.cs": part("", "Pool<T>"), "A.cs": "class A { void B(Pool<int> p) => p.Drain(); }\n"},
        1,
        ["Drain in code"],
    ),
    "inherited call": (
        part("protected void Drain() { }"),
        {**STAYS, "C.cs": "class Child : Box { void A() { Drain(); } }\n"},
        1,
        ["C.cs:1: Drain"],
    ),
    "name that other types share": (
        part("public void Drain() { }"),
        {
            **STAYS,
            "A.cs": "class User { void A(Box b) { b.Drain(); } }\n",
            "O.cs": "class Pipe { public void Drain() { } }\n",
        },
        1,
        ["A.cs:1: Drain"],
    ),
    "generic explicit implementation names the interface": (
        "public interface IThing<T> { void Do(); }\n",
        {"A.cs": "class A { void IThing<int>.Do() { } }\n"},
        1,
        ["A.cs:1: IThing"],
    ),
    "name in a comment": (
        WIDGET,
        {"A.cs": "// see Widget\nclass A { }\n"},
        1,
        ["A.cs:1: Widget in a comment"],
    ),
    "name inside a longer string": (
        WIDGET,
        {"A.cs": 'class A { string s = "load the Widget now"; }\n'},
        1,
        ["Widget in a string"],
    ),
    "operator": (
        part("public static Box operator +(Box a, Box b) => a;"),
        STAYS,
        3,
        ["not judged", "Box.operator +", "csharp:build"],
    ),
    "conversion": (
        part("public static implicit operator int(Box b) => 0;"),
        STAYS,
        3,
        ["Box.operator int"],
    ),
    "constructor": (part("public Box(int size) { }"), STAYS, 3, ["Box..ctor"]),
    "indexer": (part("public int this[int i] => i;"), STAYS, 3, ["Box.this[]"]),
    "member that may implement an interface": (
        part("public void Drain() { }"),
        {"Box.cs": "public partial class Box : IDrain { }\n"},
        3,
        ["Box.Drain"],
    ),
    "name the language calls unseen": (
        part("public void Dispose() { }"),
        STAYS,
        3,
        ["Box.Dispose"],
    ),
    "method an attribute may call": (part("[Note] static void Boot() { }"), STAYS, 3, ["Box.Boot"]),
    "file without a type": (
        "[assembly: System.CLSCompliant(true)]\n",
        {},
        3,
        ["not judged", "Gone.cs"],
    ),
}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_review_case(repo, case):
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
    assert "safe" not in out
