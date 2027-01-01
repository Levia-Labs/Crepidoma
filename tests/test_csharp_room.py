from __future__ import annotations

import subprocess

import csharp_room
import pytest


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def code(total, member="LoadItem"):
    members = [f"    void {member}{i}() {{ }}" for i in range(3)]
    filler = ["    // x"] * (total - len(members) - 3)
    return "\n".join(["class A", "{", *members, *filler, "}"]) + "\n"


@pytest.fixture
def game(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    put(tmp_path, "ProjectSettings/ProjectVersion.txt")
    put(tmp_path, "Assets/Game/Small.cs", code(20))
    put(tmp_path, "Assets/Game/Near.Items.cs", code(295))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_lists_only_files_near_the_cap(game, capsys):
    assert csharp_room.main(["--warn", "10"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Assets/Game/Near.Items.cs: 295 lines, 5 left of 300; split next, e.g. Near.Load.cs",
        "1 file(s) within 10 of the 300-line cap",
    ]


def test_over_the_cap_is_a_finding(game, capsys):
    put(game, "Assets/Game/Big.cs", code(312, member="SortItem"))
    assert csharp_room.main(["--warn", "10"]) == 1
    assert "Big.cs: 312 lines, 12 over 300; split next, e.g. Big.Sort.cs" in capsys.readouterr().out


def test_named_files_always_report(game, capsys):
    assert csharp_room.main(["Assets/Game/Small.cs"]) == 0
    assert capsys.readouterr().out == "Assets/Game/Small.cs: 20 lines, 280 left of 300\n"


def test_cap_comes_from_config(game, capsys):
    put(game, "crepidoma.toml", "[csharp]\nmax_lines = 25\n")
    csharp_room.main(["Small.cs"])
    assert "5 left of 25" in capsys.readouterr().out


def test_many_files_stay_inside_the_receipt(game, capsys):
    for number in range(40):
        put(game, f"Assets/Game/Big{number}.cs", code(298))
    assert csharp_room.main(["--warn", "10"]) == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) <= 20 and len(out.encode()) <= 1024


def test_without_a_margin_only_the_cap_counts(game, capsys):
    assert csharp_room.main([]) == 0
    assert capsys.readouterr().out == "0 file(s) within 0 of the 300-line cap\n"
    assert csharp_room.main(["--cap", "290"]) == 1
    assert "5 over 290" in capsys.readouterr().out


def test_unknown_file_is_a_usage_error(game):
    assert csharp_room.main(["Nope.cs"]) == 2
