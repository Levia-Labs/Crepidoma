from __future__ import annotations

import subprocess

import csharp_show
import pytest

CODE = """using System;

public class Widget
{
    [Obsolete]
    public int Load(int by)
    {
        return by;
    }

    public int Load() => 0;

    private int _count;
}

class Shelf
{
    public int Load() => 1;
}
"""


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def game(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    put(tmp_path, "ProjectSettings/ProjectVersion.txt")
    put(tmp_path, "Assets/Game/Widget.cs", CODE)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def out(capsys, *argv, code=0):
    assert csharp_show.main(list(argv)) == code
    return capsys.readouterr().out.splitlines()


def test_member_is_whole_with_its_attributes(game, capsys):
    rows = out(capsys, "Assets/Game/Widget.cs", "Widget.Load")
    assert rows == [
        "Assets/Game/Widget.cs:5-9",
        "   5      [Obsolete]",
        "   6      public int Load(int by)",
        "   7      {",
        "   8          return by;",
        "   9      }",
        "Assets/Game/Widget.cs:11-11",
        "  11      public int Load() => 0;",
    ]


def test_a_type_is_a_member_too(game, capsys):
    assert out(capsys, "Widget.cs", "Shelf")[0] == "Assets/Game/Widget.cs:16-19"


@pytest.mark.parametrize("span", ["6-7", "6:7", "6,7"])
def test_line_range(game, capsys, span):
    rows = out(capsys, "Game/Widget.cs", span)
    assert rows[0] == "Assets/Game/Widget.cs:6-7" and len(rows) == 3


def test_long_ranges_are_cut_and_say_how_to_go_on(game, capsys):
    rows = out(capsys, "Widget.cs", "1-19", "--max", "5")
    assert len(rows) == 5 and rows[-1] == "... 16 more lines; next: Assets/Game/Widget.cs 4-19"


def test_outline_and_public_surface(game, capsys):
    rows = out(capsys, "Widget.cs")
    assert rows[0] == "Assets/Game/Widget.cs: 19 lines, 281 left of 300"
    assert "   13  private int _count;" in rows
    assert all("public" in row for row in out(capsys, "Widget.cs", "--public")[1:])


def test_find_prints_matches_with_context(game, capsys):
    rows = out(capsys, "Widget.cs", "--find", "return", "-C", "1")
    assert [row.split()[0] for row in rows[1:]] == ["7", "8", "9"]


def test_ambiguous_and_missing(game, capsys):
    put(game, "Assets/Other/Widget.cs", "class Widget { }")
    assert csharp_show.main(["Widget.cs"]) == 2
    assert "Assets/Other/Widget.cs" in capsys.readouterr().err
    assert csharp_show.main(["Nope.cs"]) == 2
    assert out(capsys, "Assets/Game/Widget.cs", "Nope", code=1)


def test_files_outside_the_repository_are_refused(game, capsys):
    (game.parent / "secret.cs").write_text("class S { }", encoding="utf-8")
    assert csharp_show.main(["../secret.cs"]) == 2
    assert "outside" in capsys.readouterr().err


def test_member_of_a_non_csharp_file_points_to_repo_section(game, capsys):
    put(game, "notes.md", "# A\n")
    assert csharp_show.main(["notes.md", "A"]) == 2
    assert "repo:section" in capsys.readouterr().err
