"""Declarations, references and bounded output: what show and where answer."""

from __future__ import annotations

import subprocess

import csharp_show
import csharp_source as cs
import csharp_where
import pytest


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


def lines_of(body, name):
    text = f"class C\n{{\n{body}\n}}\n"
    return [i - 2 for i in cs.declarations(cs.mask(text).splitlines(), name)]


@pytest.mark.parametrize(
    ("body", "name"),
    [
        ("[SerializeField] int hp;", "hp"),
        ("[Range(0, 10)] float speed = 1f;", "speed"),
        ("[Foo(new[] { 1 })] int tag;", "tag"),
        ("int a, b;", "a"),
        ("int a, b;", "b"),
        ("public int a = 1, b;", "b"),
        ("Dictionary<int, int> map = new Dictionary<int, int>(), other;", "other"),
    ],
)
def test_every_field_is_a_declaration(body, name):
    assert lines_of(body, name) == [0]


@pytest.mark.parametrize(
    ("body", "name"),
    [
        ("void M()\n{\n    int count = 0;\n}", "count"),
        ("void M()\n{\n    int a, b;\n}", "b"),
        ("void M(\n    int first,\n    int second)\n{\n}", "first"),
        ("int x = Sum(a, b);", "b"),
        ("Dictionary<int, int> map;", "int"),
    ],
)
def test_locals_parameters_and_uses_are_not(body, name):
    assert lines_of(body, name) == []


NOISE = """class U
{
    /* a Widget
       public class Widget */
    string a = @"
public class Widget { }
";
    string b = \"\"\"
        Widget
        \"\"\";
    string c = $"{Helper.Widget} Widget {{Widget}}";
}
"""


def test_comments_and_long_strings_are_not_code(game, capsys):
    put(game, "Assets/Widget.cs", "public class Widget\n{\n}\n")
    put(game, "Assets/Use.cs", NOISE)
    assert csharp_where.main(["Widget"]) == 0
    out = capsys.readouterr().out
    assert "declared (1)" in out and "referenced 1 in 1 file(s)" in out


def shown(capsys, *argv, code=0):
    assert csharp_show.main(list(argv)) == code
    out, err = capsys.readouterr()
    return (out or err).splitlines()


LONG = (
    "class Big\n{\n    void Fill()\n    {\n"
    + ("        var s = " + "x" * 200 + ";\n") * 60
    + "    }\n}\n"
)


@pytest.mark.parametrize(
    "argv",
    [["1-66"], ["Fill"], ["--find", "var"], ["--max", "5"], ["Big"]],
)
def test_cut_output_says_where_to_go_on(game, capsys, argv):
    extra = "".join(f"    int f{i}_{'y' * 90};\n" for i in range(60))
    put(game, "Assets/Big.cs", LONG + "class Wide\n{\n" + extra + "}\n")
    rows = shown(capsys, "Assets/Big.cs", *argv)
    assert "next: Assets/Big.cs " in rows[-1]
    assert len("\n".join(rows).encode()) <= 4096 or "--max" in argv


@pytest.fixture
def adders(game):
    put(game, "Assets/Sum/Adder.cs", "class Adder\n{\n    int Add(int a) => a;\n}\n")
    put(game, "Assets/Sum/Other.cs", "class Other\n{\n    void Reset() { }\n}\n")
    return game


@pytest.mark.parametrize("argv", [["Adder.Add"], ["Adder", "Add"], ["Add"]])
def test_a_name_needs_no_file(adders, capsys, argv):
    assert shown(capsys, *argv)[0] == "Assets/Sum/Adder.cs:3-3"


def test_a_type_name_prints_the_type(adders, capsys):
    assert shown(capsys, "Adder")[0] == "Assets/Sum/Adder.cs:1-4"
    assert shown(capsys, "Adder", "1-2")[0] == "Assets/Sum/Adder.cs:1-2"
    assert shown(capsys, "Adder.cs")[0].startswith("Assets/Sum/Adder.cs: 4 lines")
    assert "no declaration" in shown(capsys, "Nope", code=1)[0]


def test_several_matches_are_listed_not_guessed(adders, capsys):
    put(
        adders, "Assets/Two/Adder.cs", "namespace Two;\npartial class Adder\n{\n    int Total;\n}\n"
    )
    rows = "\n".join(shown(capsys, "Adder", code=2))
    assert "Assets/Sum/Adder.cs:1" in rows and "Assets/Two/Adder.cs:2" in rows
    assert shown(capsys, "Adder.Add")[0] == "Assets/Sum/Adder.cs:3-3"
    assert shown(capsys, "Adder", "Total")[0] == "Assets/Two/Adder.cs:4-4"


NESTED = """class Outer
{
    int size;
    class Inner
    {
        int size;
        int depth;
    }
}
partial class Split
{
    class Part { int size; }
}
"""
REST = "partial class Split\n{\n    int size;\n}\n"
POSITIONAL = """public record Cell(int Row, string Label = "a,b");
public sealed record Person<T>(
    [property: Obsolete] Dictionary<string, T> Names,
    (int From, int To) Span,
    int Age);
public class Service(ILogger log, int[] ids) : Base(log)
{
    void Use(int other) => log.Write(ids, other);
}
"""


@pytest.fixture
def members(game):
    put(game, "Assets/M/Nested.cs", NESTED)
    put(game, "Assets/M/Rest.cs", REST)
    put(game, "Assets/M/Positional.cs", POSITIONAL)
    return game


@pytest.mark.parametrize(
    ("name", "places"),
    [
        ("Outer.size", ["Nested.cs:3"]),
        ("Inner.size", ["Nested.cs:6"]),
        ("Split.size", ["Rest.cs:3"]),
        ("Part.size", ["Nested.cs:12"]),
        ("Outer.Inner", ["Nested.cs:4"]),
        ("Outer.depth", []),
        ("Cell.Label", ["Positional.cs:1"]),
        ("Person.Names", ["Positional.cs:3"]),
        ("Person.Span", ["Positional.cs:4"]),
        ("Person.Age", ["Positional.cs:5"]),
        ("Service.log", ["Positional.cs:6"]),
        ("Service.ids", ["Positional.cs:6"]),
        ("Service.other", []),
    ],
)
def test_a_member_of_a_type_is_the_one_inside_it(members, capsys, name, places):
    assert csharp_where.main([name]) == (0 if places else 1)
    rows = capsys.readouterr().out.split("referenced")[0].splitlines()[1:]
    assert [row.split()[0] for row in rows] == [f"Assets/M/{place}" for place in places]
    code = 0 if places else 1
    assert csharp_show.main([name]) == code
    first = capsys.readouterr().out.split("\n")[0]
    assert not places or first.startswith(f"Assets/M/{places[0]}-")


def test_a_parameter_is_shown_alone(members, capsys):
    assert shown(capsys, "Person.Names")[0] == "Assets/M/Positional.cs:3-3"
    assert shown(capsys, "Row")[0] == "Assets/M/Positional.cs:1-1"
