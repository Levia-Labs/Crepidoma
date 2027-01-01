import random
from pathlib import Path

import pytest
import unity_common as common
import unity_report as report


def case(name, result="Passed", message="", stack=""):
    body = ""
    if result == "Inconclusive":
        body = f"<reason><message>{message}</message></reason>"
    elif message:
        body = f"<failure><message>{message}</message><stack-trace>{stack}</stack-trace></failure>"
    return (
        f'<test-case name="{name}" fullname="Game.ATests.{name}" result="{result}">'
        f"{body}</test-case>"
    )


def run_xml(*cases, result="Passed", **counts):
    total = counts.get("total", len(cases))
    failed = sum('result="Failed"' in c for c in cases)
    inconclusive = sum('result="Inconclusive"' in c for c in cases)
    return (
        f'<test-run result="{result}" total="{total}" passed="{total - failed - inconclusive}" '
        f'failed="{failed}" inconclusive="{inconclusive}" skipped="0" duration="2,5">'
        '<test-suite type="Assembly" name="Game.Tests.dll" testcasecount="2">'
        '<test-suite type="TestFixture" name="ATests" fullname="Game.ATests" duration="1,25" '
        f'testcasecount="{total}">{"".join(cases)}</test-suite></test-suite></test-run>'
    )


@pytest.fixture
def game(tmp_path, monkeypatch):
    (tmp_path / "ProjectSettings").mkdir()
    (tmp_path / "ProjectSettings" / "ProjectVersion.txt").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def host_for(game):
    return common.Host(env={"XDG_CACHE_HOME": str(game / "cache")})


def logs(game):
    return common.scratch(host_for(game), game.resolve()) / "logs"


def write(game, text, mode="edit", record=True):
    if record:
        report.start_run(logs(game), [mode])
    path = logs(game) / f"{mode}-results.xml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return str(path)


def show(capsys, *argv):
    code = report.main(list(argv), host_for(Path.cwd()))
    return code, capsys.readouterr().out


def test_green_run_is_one_line(game, capsys):
    write(game, run_xml(case("A"), case("B")))
    code, out = show(capsys)
    assert code == 0
    assert out == "tests=ok total=2 passed=2 failed=0 inconclusive=0 skipped=0 duration=2.5s\n"


def test_failures_and_inconclusive(game, capsys):
    path = write(
        game,
        run_xml(
            case("A", "Failed", "Expected: 3\n  But was: 4"),
            case("B", "Inconclusive", "no fixture data"),
            result="Failed(Child)",
        ),
    )
    code, out = show(capsys, path)
    assert code == 1
    assert "FAIL Game.ATests.A: Expected: 3 | But was: 4" in out
    assert "INCONCLUSIVE Game.ATests.B: no fixture data" in out


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("<test-run", "unreadable"),
        ("<other/>", "no run result"),
        ("<!DOCTYPE x><x/>", "unreadable"),
        ('<test-run result="Passed" total="0"/>', "no test ran"),
    ],
)
def test_unfinished_runs_fail(game, capsys, text, reason):
    code, out = show(capsys, write(game, text))
    assert code == 1 and reason in out


def test_missing_file_fails(game, capsys):
    code, out = show(capsys)
    assert code == 1 and "no results" in out


def test_suite_failure_without_a_failed_case_fails(game, capsys):
    code, out = show(capsys, write(game, run_xml(case("A"), result="Failed(Child)")))
    assert code == 1 and out.startswith("tests=fail")


def test_expect_catches_a_missing_assembly(game, capsys):
    path = write(game, run_xml(case("A")))
    code, out = show(capsys, path, "--expect", "5")
    assert code == 1 and "fewer than 5" in out
    assert show(capsys, path, "--expect", "1")[0] == 0


def test_both_modes_of_the_last_run_are_reported(game, capsys):
    report.start_run(logs(game), ["edit", "play"])
    write(game, run_xml(case("A")), "edit", record=False)
    code, out = show(capsys)
    assert code == 1 and "play: tests=fail results=missing" in out
    write(game, run_xml(case("B", "Failed", "x"), result="Failed"), "play", record=False)
    code, out = show(capsys)
    assert code == 1 and out.startswith("tests=fail modes=edit,play")
    assert "edit: tests=ok" in out and "FAIL Game.ATests.B: x" in out
    write(game, run_xml(case("B")), "play", record=False)
    assert show(capsys)[0] == 0


def test_results_older_than_the_last_run_are_never_reported(game, capsys):
    write(game, run_xml(case("A")), "play")
    report.start_run(logs(game), ["edit"])
    code, out = show(capsys)
    assert code == 1 and "results=missing" in out
    report.start_run(logs(game), [])
    code, out = show(capsys)
    assert code == 1 and "ran no test" in out


def test_everything_skipped_is_not_ok(game, capsys):
    text = '<test-run result="Skipped" total="3" passed="0" failed="0" skipped="3"/>'
    code, out = show(capsys, write(game, text))
    assert code == 1 and out.startswith("tests=fail") and "nothing passed" in out


def test_failed_filter_slowest_assemblies_and_causes(game, capsys):
    stack = "at UnityEngine.X () [0x0]\nat Game.Core.Boom () in Assets/Game/Core.cs:3"
    path = write(
        game,
        run_xml(
            case("A", "Failed", "boom", stack),
            case("B", "Failed", "boom", stack),
            result="Failed",
        ),
    )
    assert show(capsys, path, "--failed-filter") == (0, "Game.ATests\n")
    _, out = show(capsys, path, "--slowest", "3", "--assemblies")
    assert "1.2s" in out and "Game.Tests.dll" in out
    code, out = show(capsys, path, "--causes")
    assert code == 1 and "2  Game.ATests" in out and "Core.cs:3" in out


def test_output_is_bounded_and_the_report_holds_everything(game, capsys, monkeypatch):
    monkeypatch.setattr(common.path_guard, "toplevel", lambda: game.resolve())
    cases = [case(f"T{i}", "Failed", "m" * 100) for i in range(80)]
    path = write(game, run_xml(*cases, result="Failed"))
    code, out = show(capsys, path, "--report", str(game / "full.txt"))
    assert code == 1 and len(out.encode()) <= 1025 and len(out.splitlines()) <= 20
    assert (game / "full.txt").read_text(encoding="utf-8").count("FAIL ") == 80
    assert report.main([path, "--report", str(game.parent / "x.txt")], common.Host(env={})) == 2


def test_number_accepts_either_decimal_mark():
    rng = random.Random(1)  # noqa: S311
    for _ in range(200):
        value = rng.randint(0, 10**6) / 1000
        assert report.number(str(value)) == value
        assert report.number(str(value).replace(".", ",")) == value
    assert report.number(None) == 0.0 and report.number("?") == 0.0


def test_any_truncation_of_a_results_file_is_a_failure(game, capsys):
    text = run_xml(case("A"), case("B"))
    rng = random.Random(2)  # noqa: S311
    for _ in range(40):
        path = write(game, text[: rng.randrange(len(text) - 1)])
        assert show(capsys, path)[0] == 1


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"])
def test_a_doctype_is_refused_in_every_encoding(tmp_path, encoding):
    path = tmp_path / "results.xml"
    path.write_bytes('<!DOCTYPE test-run><test-run result="Passed" total="1"/>'.encode(encoding))
    with pytest.raises(common.UnityError, match="DOCTYPE"):
        report.load(path)
