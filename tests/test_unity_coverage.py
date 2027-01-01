import json
import random
import subprocess

import pytest
import unity_common as common
import unity_coverage as coverage


def summary(**assemblies):
    rows = "".join(
        f'<Assembly name="{name}" coveredlines="{hit}" coverablelines="{total}" />'
        for name, (hit, total) in assemblies.items()
    )
    return f"<CoverageReport><Coverage>{rows}</Coverage></CoverageReport>"


def session(module, visits):
    points = "".join(
        f'<SequencePoint vc="{vc}" sl="{line}" offset="{line}" />' for line, vc in visits
    )
    return (
        f"<CoverageSession><Modules><Module><ModuleName>{module}</ModuleName>"
        '<Files><File uid="1" fullPath="Assets/Game/A.cs" /></Files><Classes><Class>'
        '<Methods><Method><Name>void A::B()</Name><FileRef uid="1" />'
        f"<SequencePoints>{points}</SequencePoints></Method></Methods></Class></Classes>"
        "</Module></Modules></CoverageSession>"
    )


@pytest.fixture
def game(tmp_path, monkeypatch):
    project = tmp_path / "games here" / "client"
    (project / "ProjectSettings").mkdir(parents=True)
    (project / "ProjectSettings" / "ProjectVersion.txt").write_text(
        "m_EditorVersion: 0000.0.0f0\n", encoding="utf-8"
    )
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    monkeypatch.chdir(project)
    return project


def put(game, name, text):
    path = game / "Out" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run(capsys, *args):
    code = coverage.main([*args], common.Host())
    return code, capsys.readouterr().out


def test_summary_per_assembly(game, capsys):
    put(game, "Report/Summary.xml", summary(Game=(3, 4), Tools=(1, 2)))
    code, out = run(capsys, "Out")
    assert code == 0
    assert out.startswith("coverage=ok assemblies=2 total=66.66% metric=lines baseline=none")
    assert "Game 75.00%" in out and "Tools 50.00%" in out


def test_chunks_of_raw_results_count_each_point_once(game, capsys):
    put(game, "edit/a_0001.xml", session("Game", [(1, 1), (2, 0), (3, 0)]))
    put(game, "play/a_0002.xml", session("Game", [(1, 0), (2, 5), (3, 0)]))
    put(game, "Report/Summary.xml", summary(Game=(0, 9)))
    code, out = run(capsys, "Out")
    assert code == 0 and "metric=points" in out and "Game 66.66%" in out


def test_the_baseline_only_rises(game, capsys):
    put(game, "Summary.xml", summary(Game=(80, 100)))
    args = ["Out", "--baseline", "floor.json"]
    assert run(capsys, *args, "--update-baseline")[0] == 0
    put(game, "Summary.xml", summary(Game=(70, 100), New=(1, 10)))
    code, out = run(capsys, *args)
    assert code == 1 and "Game 70.00% floor 80.00% BELOW" in out and "New 10.00% new" in out
    assert run(capsys, *args, "--tolerance", "10")[0] == 0
    code, out = run(capsys, *args, "--update-baseline")
    assert code == 1 and "baseline=unchanged" in out
    held = json.loads((game / "floor.json").read_text(encoding="utf-8"))
    assert held == {"metric": "lines", "assemblies": {"Game": 80.0}}
    assert run(capsys, *args, "--update-baseline", "--tolerance", "10")[0] == 0
    held = json.loads((game / "floor.json").read_text(encoding="utf-8"))
    assert held["assemblies"] == {"Game": 80.0, "New": 10.0}


def test_an_assembly_that_left_the_report_fails(game, capsys):
    (game / "floor.json").write_text(
        '{"metric": "lines", "assemblies": {"Gone": 5, "Kept.Tests": 5}}', encoding="utf-8"
    )
    put(game, "Summary.xml", summary(Game=(1, 1)))
    code, out = run(capsys, "Out", "--baseline", "floor.json", "--assembly", "!*.Tests")
    assert code == 1 and "Gone missing" in out and "Kept" not in out


def test_config_supplies_results_baseline_and_filter(game, capsys):
    (game / "crepidoma.toml").write_text(
        '[unity]\ncoverage_results = "Out"\ncoverage_baseline = "floor.json"\n'
        'coverage_tolerance = 1.5\ncoverage_assemblies = ["Game*"]\n',
        encoding="utf-8",
    )
    put(game, "Summary.xml", summary(Game=(1, 2), Other=(1, 2)))
    assert run(capsys, "--update-baseline")[0] == 0
    code, out = run(capsys)
    assert code == 0 and "assemblies=1" in out and "Other" not in out


@pytest.mark.parametrize(
    ("files", "args", "code", "said"),
    [
        ({}, [], 2, "coverage_results"),
        ({}, ["Out"], 1, "results=missing"),
        ({"Summary.xml": summary(Game=(1, 2))}, ["Out", "--assembly", "No*"], 1, "no assembly"),
        ({"Summary.xml": "<CoverageReport>"}, ["Out"], 1, "unreadable"),
        ({"Summary.xml": "<!DOCTYPE x><CoverageReport/>"}, ["Out"], 1, "DOCTYPE"),
        ({"a/Summary.xml": summary(), "b/Summary.xml": summary()}, ["Out"], 2, "2 summaries"),
        ({"Summary.xml": "<\x00!\x00D\x00"}, ["Out"], 1, "unreadable"),
        ({}, ["Out", "--update-baseline"], 2, "--baseline"),
        ({}, ["Out", "--tolerance", "-1"], 2, "tolerance"),
    ],
)
def test_what_cannot_be_judged_is_never_a_pass(game, capsys, files, args, code, said):
    for name, text in files.items():
        put(game, name, text)
    got, out = run(capsys, *args)
    assert (got, said in out) == (code, True), out


def test_baseline_of_another_metric_is_refused(game, capsys):
    (game / "floor.json").write_text('{"metric": "points", "assemblies": {}}', encoding="utf-8")
    put(game, "Summary.xml", summary(Game=(1, 2)))
    code, out = run(capsys, "Out", "--baseline", "floor.json")
    assert code == 2 and "points" in out


def test_a_baseline_outside_the_repo_is_not_written(game, capsys):
    put(game, "Summary.xml", summary(Game=(1, 2)))
    code, _ = run(capsys, "Out", "--baseline", "../floor.json", "--update-baseline")
    assert code == 2 and not (game.parent / "floor.json").exists()


def test_updating_never_lowers_any_floor():
    chance = random.Random(0)  # noqa: S311
    for _ in range(200):
        names = "abcde"
        old = {n: chance.uniform(0, 100) for n in names if chance.random() < 0.6}
        now = {n: (chance.randrange(0, 51), 50) for n in names if chance.random() < 0.6}
        new = coverage.raised(old, now)
        assert set(new) == set(old) | set(now)
        for name, floor in new.items():
            assert floor >= old.get(name, 0)
            assert floor <= max(old.get(name, 0), coverage.percent(*now.get(name, (0, 1)))) + 1e-9


def test_a_failing_first_run_creates_no_baseline(game, capsys):
    put(game, "Summary.xml", summary(Game=(1, 2)))
    args = ["Out", "--baseline", "floor.json", "--update-baseline", "--assembly", "No*"]
    assert run(capsys, *args)[0] == 1
    assert not (game / "floor.json").exists()


def test_a_utf16_doctype_is_refused(game, capsys):
    path = game / "Out" / "Summary.xml"
    path.parent.mkdir()
    path.write_bytes("<!DOCTYPE x><CoverageReport/>".encode("utf-16"))
    code, out = run(capsys, "Out")
    assert code == 1 and "DOCTYPE" in out
