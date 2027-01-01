import json
import random
from pathlib import Path

import pytest
import unity_common as common
import unity_filter as filt


def put(root, path, text=""):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def add(root, path, *classes, namespace="Game.Tests"):
    body = "".join(f"    public class {name}\n    {{\n    }}\n" for name in classes)
    put(root, path, f"namespace {namespace}\n{{\n{body}}}\n")


def assembly(root, folder, name, refs=(), test=False, editor=False):
    data = {"name": name, "references": list(refs)}
    if test:
        data["defineConstraints"] = ["UNITY_INCLUDE_TESTS"]
    if editor:
        data["includePlatforms"] = ["Editor"]
    put(root, f"{folder}/{name}.asmdef", json.dumps(data))


@pytest.fixture
def game(tmp_path, monkeypatch):
    put(tmp_path, "ProjectSettings/ProjectVersion.txt")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def host_with(*changed):
    def run(args, cwd=None):
        return 0, "".join(f"{p}\0" for p in changed) if "diff" in args else ""

    return common.Host(env={"XDG_CACHE_HOME": str(Path.cwd() / "cache")}, run=run)


def listed(capsys, argv, host):
    code = filt.main([*argv, "--list"], host)
    return code, capsys.readouterr().out


def module(game):
    """A module that keeps its tests beside its source, under folder names of its own."""
    assembly(game, "Assets/Alpha", "Alpha")
    assembly(game, "Assets/Alpha/Checks", "Alpha.Checks", ["Alpha"], test=True, editor=True)
    add(game, "Assets/Alpha/Widget.cs", "Widget")
    add(game, "Assets/Alpha/Checks/WidgetTests.cs", "WidgetTests")
    add(game, "Assets/Alpha/Checks/WidgetTests.Extra.cs", "WidgetExtraTests")
    add(game, "Assets/Alpha/Checks/WidgetBoxTests.cs", "BoxTests")


def test_mirror_in_the_referencing_test_assembly(game, capsys):
    module(game)
    assembly(game, "Assets/Other", "Other.Checks", test=True, editor=True)
    add(game, "Assets/Other/WidgetTests.cs", "StrangerTests")
    code, out = listed(capsys, ["changed"], host_with("Assets/Alpha/Widget.cs"))
    assert code == 0 and out == "edit: Game.Tests.WidgetTests\n"


def test_fixture_naming_is_config(game, capsys):
    module(game)
    (game / "crepidoma.toml").write_text(
        '[unity.tests]\nfixture_files = ["{stem}Tests.cs", "{stem}Tests.*.cs"]\n', encoding="utf-8"
    )
    _, out = listed(capsys, ["changed"], host_with("Assets/Alpha/Widget.cs"))
    assert "Game.Tests.WidgetExtraTests" in out and "BoxTests" not in out


def test_mirrored_trees_and_both_modes(game, capsys):
    assembly(game, "Assets/Code", "Code")
    assembly(game, "Assets/Proof/Fast", "Fast", ["Code"], test=True, editor=True)
    assembly(game, "Assets/Proof/Slow", "Slow", ["Code"], test=True)
    add(game, "Assets/Code/Beta/Deep/Gadget.cs", "Gadget")
    add(game, "Assets/Proof/Fast/Beta/Deep/GadgetTests.cs", "GadgetEditTests")
    add(game, "Assets/Proof/Fast/Else/GadgetTests.cs", "ElsewhereTests")
    add(game, "Assets/Proof/Slow/Beta/Deep/GadgetTests.cs", "GadgetPlayTests")
    host = host_with("Assets/Code/Beta/Deep/Gadget.cs")
    _, out = listed(capsys, ["changed"], host)
    assert out == "edit: Game.Tests.GadgetEditTests\nplay: Game.Tests.GadgetPlayTests\n"
    assert "edit:" not in listed(capsys, ["changed", "--mode", "play"], host)[1]


def test_a_changed_test_file_is_its_own_filter_and_a_helper_is_not(game, capsys):
    assembly(game, "Assets/Proof", "Proof", test=True, editor=True)
    put(game, "Assets/Proof/Misc.cs", "public class Oddly\n{\n    [Test]\n    void A() { }\n}\n")
    add(game, "Assets/Proof/Helper.cs", "Helper")
    host = host_with("Assets/Proof/Misc.cs", "Assets/Proof/Helper.cs", "README.md")
    assert listed(capsys, ["changed"], host)[1] == "edit: Oddly\n"


def test_explicit_files_and_no_mirror(game, capsys):
    add(game, "Assets/Lonely.cs", "Lonely")
    code, out = listed(capsys, ["changed", "Assets\\Lonely.cs"], host_with())
    assert code == 1 and out.startswith("tests=none") and "no mirror test" in out
    code, out = listed(capsys, ["changed"], host_with())
    assert code == 1 and out.startswith("tests=none")


def test_only_resolves_class_glob_and_dotted_names(game, capsys):
    assembly(game, "Assets/E", "E", test=True, editor=True)
    assembly(game, "Assets/P", "P", test=True)
    add(game, "Assets/E/ATests.cs", "ATests", "AMoreTests")
    add(game, "Assets/P/BTests.cs", "BTests")
    _, out = listed(capsys, ["only", "ATests|BTests"], host_with())
    assert "edit: Game.Tests.ATests" in out and "play: Game.Tests.BTests" in out
    _, out = listed(capsys, ["only", "A*"], host_with())
    assert "Game.Tests.ATests;Game.Tests.AMoreTests" in out
    _, out = listed(capsys, ["only", "Game.Tests.BTests.Case"], host_with())
    assert out == "play: Game.Tests.BTests.Case\n"
    code, out = listed(capsys, ["only", "Nope"], host_with())
    assert code == 1 and "no test fixture matches: Nope" in out


def tests_named(game, *classes):
    assembly(game, "Assets/E", "E", test=True, editor=True)
    add(game, "Assets/E/ATests.cs", *classes)


def test_runs_each_mode_with_a_filter(game, monkeypatch):
    tests_named(game, "ATests")
    calls = []
    monkeypatch.setattr(filt.unity_run, "run_tests", lambda c, m, f: calls.append((m, f)) or 0)
    monkeypatch.setattr(filt.unity_run, "context", lambda args, host: object())
    assert filt.main(["only", "ATests"], host_with()) == 0
    assert calls == [("edit", "Game.Tests.ATests")]


def test_there_is_no_ceiling_unless_one_is_set(game, capsys):
    tests_named(game, *(f"T{i}Tests" for i in range(100)))
    host = host_with("Assets/E/ATests.cs")
    assert "whole suite" not in listed(capsys, ["changed"], host)[1]
    assert "whole suite" in listed(capsys, ["changed", "--ceiling", "99"], host)[1]


def test_past_the_ceiling_the_whole_suite_runs(game, monkeypatch):
    (game / "crepidoma.toml").write_text("[unity.tests]\nceiling = 1\n", encoding="utf-8")
    tests_named(game, "ATests", "BTests")
    calls = []
    monkeypatch.setattr(filt.unity_run, "run_tests", lambda c, m, f: calls.append((m, f)) or 1)
    monkeypatch.setattr(filt.unity_run, "context", lambda args, host: object())
    assert filt.main(["changed"], host_with("Assets/E/ATests.cs")) == 1
    assert calls == [("edit", None)]


def test_class_parsing_property():
    rng = random.Random(5)  # noqa: S311
    for _ in range(100):
        space = f"N{rng.randrange(99)}.S{rng.randrange(99)}"
        name = f"C{rng.randrange(999)}Tests"
        mods = rng.choice(["", "sealed ", "partial ", "sealed partial "])
        text = f"namespace {space}\n{{\n  public {mods}class {name} : Base\n  {{ }}\n}}\n"
        assert filt.unity_csharp.fixtures(text, r"\w+") == [f"{space}.{name}"]
        assert filt.unity_csharp.fixtures(text.replace("public ", "public abstract "), r"\w+") == []


def test_a_namespace_covers_both_modes_and_any_unmatched_name_is_an_error(game, capsys):
    assembly(game, "Assets/E", "E", test=True, editor=True)
    assembly(game, "Assets/P", "P", test=True)
    add(game, "Assets/E/ATests.cs", "ATests")
    add(game, "Assets/P/BTests.cs", "BTests")
    _, out = listed(capsys, ["only", "Game.Tests"], host_with())
    assert out == "edit: Game.Tests\nplay: Game.Tests\n"
    _, out = listed(capsys, ["only", "BTests.Case"], host_with())
    assert out == "play: Game.Tests.BTests.Case\n"
    for bad in ("Game.Tests.Nope", "Nope.Tests"):
        code, out = listed(capsys, ["only", f"ATests,{bad}"], host_with())
        assert code == 1 and f"matches: {bad}" in out


def test_a_deleted_source_still_selects_its_mirror(game, capsys):
    module(game)
    (game / "Assets" / "Alpha" / "Widget.cs").unlink()
    code, out = listed(capsys, ["changed"], host_with("Assets/Alpha/Widget.cs"))
    assert code == 0 and out == "edit: Game.Tests.WidgetTests\n"
