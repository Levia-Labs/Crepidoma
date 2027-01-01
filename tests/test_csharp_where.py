from __future__ import annotations

import subprocess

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
    put(tmp_path, "Assets/Game/Widget.cs", "public class Widget\n{\n    public int Load;\n}\n")
    put(
        tmp_path, "Assets/Game/Shelf.cs", "class Shelf\n{\n    void Add(Widget w) => w.Load++;\n}\n"
    )
    put(tmp_path, "Assets/Game/Box.cs", "class Box\n{\n    public int Load;\n}\n")
    put(
        tmp_path,
        "Assets/Game/Tests/WidgetTests.cs",
        "class WidgetTests\n{\n    [Test]\n    void A() { Widget w; }\n}\n",
    )
    put(tmp_path, "docs/shelf.md", "# Shelf\nA Widget holds items.\n")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_one_answer_holds_declaration_references_tests_and_docs(game, capsys):
    assert csharp_where.main(["Widget"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "declared (1)",
        "  Assets/Game/Widget.cs:1  public class Widget",
        "referenced 1 in 1 file(s)",
        "     1  Assets/Game/Shelf.cs",
        "tests (1)",
        "  Assets/Game/Tests/WidgetTests.cs",
        "docs (1)",
        "  docs/shelf.md:2",
    ]


def test_dotted_name_keeps_only_that_type(game, capsys):
    assert csharp_where.main(["Widget.Load"]) == 0
    out = capsys.readouterr().out
    assert "Widget.cs:3" in out and "Box.cs:3" not in out


def test_undeclared_name_says_so(game, capsys):
    assert csharp_where.main(["Nothing"]) == 1
    assert "declared: none" in capsys.readouterr().out


def test_several_names_stay_inside_the_receipt(game, capsys):
    for number in range(40):
        put(game, f"Assets/Game/Use{number}.cs", "class U { Widget w; Shelf y; }\n")
    assert csharp_where.main(["Widget,Shelf", "--report", "full.txt"]) == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) <= 20 and len(out.encode()) <= 1024
    assert "Use39.cs" in (game / "full.txt").read_text(encoding="utf-8")


def test_refs_limit(game, capsys):
    put(game, "Assets/Game/Use.cs", "class U { Widget w; }\n")
    csharp_where.main(["Widget", "--refs", "1"])
    assert "... 1 more" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["-e", "a b", "a;b", ""])
def test_anything_but_an_identifier_is_refused(game, name):
    assert csharp_where.main(["--", name]) == 2
