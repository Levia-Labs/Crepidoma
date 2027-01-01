import io
import json
import random
import statistics
import sys

import perf_compare
import perf_frames
import pytest

PRESENTMON = "Application,ProcessID,SwapChainAddress,msBetweenPresents"
PROFILE = "Frame Offset; Frame Index; Frame Time (ms); Time from first frame (ms)"


@pytest.fixture(params=("", "client app/Gra é"))
def work(request, tmp_path, monkeypatch):
    folder = tmp_path / request.param
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(folder)
    return folder


def csv(folder, name, values, header="frame_ms"):
    text = "\n".join([header, *(str(v) for v in values)]) + "\n"
    (folder / name).write_text(text, encoding="utf-8")
    return name


def run(capsys, *argv):
    code = perf_compare.main(list(argv))
    out = capsys.readouterr()
    return code, out.out + out.err


def test_percentile_is_the_linear_rank_rule_for_any_data():
    rng = random.Random(0)  # noqa: S311 - invented fixtures
    for _ in range(200):
        values = [rng.uniform(0, 100) for _ in range(rng.randint(2, 60))]
        cuts = statistics.quantiles(values, n=100, method="inclusive")
        for p in (50, 95, 99):
            got = perf_compare.percentile(sorted(values), p)
            assert got == pytest.approx(cuts[p - 1])
            assert min(values) <= got <= max(values)


def test_compare_reports_the_numbers_of_both_recordings(work, capsys):
    csv(work, "a.csv", [10] * 99 + [50])
    csv(work, "b.csv", [20] * 100)
    code, out = run(capsys, "a.csv", "b.csv", "--column", "frame_ms", "--budget-ms", "16.7")
    assert code == 0
    assert "mean" in out and "p99" in out and "+100.0%" in out
    assert "1.0%" in out and "100.0%" in out  # share over budget
    assert "no limits" in out
    assert "row 101" not in out and "50.00 (line 101)" in out


def test_a_limit_fails_the_comparison(work, capsys):
    csv(work, "a.csv", [10] * 100)
    csv(work, "b.csv", [11] * 100)
    args = ("a.csv", "b.csv", "--column", "frame_ms")
    assert run(capsys, *args, "--max-rise", "p95=20")[0] == 0
    code, out = run(capsys, *args, "--max-rise", "p95=5")
    assert code == 1 and "FAIL" in out and "p95" in out


def test_limits_and_budget_come_from_the_config_and_arguments_win(work, capsys):
    (work / "crepidoma.toml").write_text(
        '[perf]\ncolumn = "frame_ms"\nbudget_ms = 10.5\n'
        "min_frames = 5\n[perf.max_rise]\nover = 1\n",
        encoding="utf-8",
    )
    csv(work, "a.csv", [10] * 20)
    csv(work, "b.csv", [11] * 20)
    assert run(capsys, "a.csv", "b.csv")[0] == 1
    assert run(capsys, "a.csv", "b.csv", "--budget-ms", "12")[0] == 0


@pytest.mark.parametrize(
    ("config", "word"),
    [
        ("colunm = 'x'", "unknown key"),
        ("budget_ms = 'x'", "budget_ms"),
        ("max_rise = {p12 = 1}", "p12"),
    ],
)
def test_a_wrong_config_is_a_usage_error(work, capsys, config, word):
    (work / "crepidoma.toml").write_text(f"[perf]\n{config}\n", encoding="utf-8")
    csv(work, "a.csv", [1] * 100)
    code, out = run(capsys, "a.csv", "a.csv", "--column", "frame_ms")
    assert code == 2 and word in out


def test_warm_up_is_skipped_by_count_or_by_time(work, capsys):
    csv(work, "a.csv", [1000, 1000] + [10] * 100)
    args = ("a.csv", "a.csv", "--column", "frame_ms", "--json")
    for skip in (("--skip-frames", "2"), ("--skip-seconds", "2")):
        code, out = run(capsys, *args, *skip)
        data = json.loads(out)
        assert code == 0
        assert data["before"]["frames"] == 100 and data["before"]["max"] == 10
        assert data["before"]["skipped"] == 2
    assert json.loads(run(capsys, *args, "--skip-seconds", "0.5")[1])["before"]["skipped"] == 1


def test_too_few_frames_is_an_error_not_a_pass(work, capsys):
    csv(work, "a.csv", [10] * 99)
    code, out = run(capsys, "a.csv", "a.csv", "--column", "frame_ms", "--max-rise", "p95=5")
    assert code == 2 and "99 frames" in out
    csv(work, "b.csv", [])
    assert run(capsys, "b.csv", "b.csv", "--column", "frame_ms", "--min-frames", "0")[0] == 2


@pytest.mark.parametrize("bad", ["NA", "-1", "nan", "inf", ""])
def test_a_bad_value_is_an_error(work, capsys, bad):
    csv(work, "a.csv", [10] * 100 + [f'"{bad}"'])
    code, out = run(capsys, "a.csv", "a.csv", "--column", "frame_ms")
    assert code == 2 and "line 102" in out


def test_a_missing_column_or_file_is_an_error(work, capsys):
    csv(work, "a.csv", [10] * 100)
    code, out = run(capsys, "a.csv", "a.csv", "--column", "gpu_ms")
    assert code == 2 and "gpu_ms" in out and "frame_ms" in out
    code, out = run(capsys, "a.csv", "a.csv")
    assert code == 2 and "--column" in out
    assert run(capsys, "a.csv", "gone.csv", "--column", "frame_ms")[0] == 2


def test_different_or_unknown_units_are_errors(work, capsys):
    csv(work, "a.csv", [10] * 100)
    csv(work, "b.csv", [0.01] * 100, "frame_s")
    args = ("a.csv", "b.csv", "--column", "frame_ms", "--after-column", "frame_s")
    code, out = run(capsys, *args)
    assert code == 2 and "ms" in out and "unit" in out
    csv(work, "c.csv", [10] * 100, "duration")
    code, out = run(capsys, "c.csv", "c.csv", "--column", "duration")
    assert code == 2 and "--unit" in out
    assert run(capsys, "c.csv", "c.csv", "--column", "duration", "--unit", "ms")[0] == 0
    assert run(capsys, "a.csv", "a.csv", "--column", "frame_ms", "--unit", "s")[0] == 2


@pytest.mark.parametrize(
    ("name", "unit"),
    [
        ("Frame Time (ms)", "ms"),
        ("msBetweenPresents", "ms"),
        ("cpu_ms", "ms"),
        ("time_s", "s"),
        ("delta_us", "us"),
        ("frame (ns)", "ns"),
        ("GpuMs", "ms"),
        ("frames", None),
        ("items", None),
    ],
)
def test_unit_of_a_column_name(name, unit):
    assert perf_frames.unit_of(name) == unit


def test_profile_analyzer_export_needs_no_column(work, capsys):
    rows = [f"{i}; {i + 1}; 16,5; {i * 16}" for i in range(100)]
    (work / "a.csv").write_text("\n".join([PROFILE, *rows]), encoding="utf-8")
    code, out = run(capsys, "a.csv", "a.csv", "--json")
    assert code == 0 and json.loads(out)["before"]["median"] == 16.5


def test_presentmon_export_refuses_mixed_swap_chains(work, capsys):
    rows = ["game.exe,1,0x1,10"] * 100 + ["other.exe,2,0x2,99"] * 5
    (work / "a.csv").write_text("\n".join([PRESENTMON, *rows]), encoding="utf-8")
    code, out = run(capsys, "a.csv", "a.csv")
    assert code == 2 and "--where" in out
    code, out = run(capsys, "a.csv", "a.csv", "--where", "Application=game.exe", "--json")
    assert code == 0 and json.loads(out)["after"]["frames"] == 100
    assert run(capsys, "a.csv", "a.csv", "--where", "Application=none")[0] == 2


def test_presentmon_frame_time_is_milliseconds(work, capsys):
    header = PRESENTMON.replace("msBetweenPresents", "FrameTime")
    (work / "a.csv").write_text("\n".join([header, *["game.exe,1,0x1,8"] * 100]), encoding="utf-8")
    assert run(capsys, "a.csv", "a.csv")[0] == 0


def test_json_recordings_as_rows_or_columns(work, capsys):
    (work / "a.json").write_text(json.dumps([{"frame_ms": 10}] * 100), encoding="utf-8")
    (work / "b.json").write_text(json.dumps({"frame_ms": [12] * 100}), encoding="utf-8")
    code, out = run(capsys, "a.json", "b.json", "--column", "frame_ms")
    assert code == 0 and "+20.0%" in out
    for text in ("{", "3", '[{"frame_ms": true}]', '[{"other": 1}]'):
        (work / "c.json").write_text(text, encoding="utf-8")
        args = ("c.json", "c.json", "--column", "frame_ms", "--min-frames", "1")
        assert run(capsys, *args)[0] == 2, text


def test_output_survives_a_console_that_cannot_encode(work, monkeypatch):
    csv(work, "a.csv", [10] * 100, "ż_ms")
    buffer = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(buffer, encoding="cp1252"))
    assert perf_compare.main(["a.csv", "a.csv", "--column", "ż_ms"]) == 0
    sys.stdout.flush()
    assert b"\\u017c" in buffer.getvalue()


def test_output_is_short(work, capsys):
    csv(work, "a.csv", range(500))
    args = ("--column", "frame_ms", "--budget-ms", "5", "--worst", "100")
    code, out = run(capsys, "a.csv", "a.csv", *args)
    assert code == 0 and len(out.splitlines()) <= 20 and len(out.encode()) <= 1100


def test_any_recording_round_trips_whatever_the_delimiter(tmp_path):
    rng = random.Random(1)  # noqa: S311 - invented fixtures
    for _ in range(100):
        values = [round(rng.uniform(0, 1000), 3) for _ in range(rng.randint(1, 20))]
        delimiter = rng.choice([",", ";", "\t"])
        rows = [delimiter.join(["frame_ms", "other"])]
        rows += [delimiter.join([str(v), "x"]) for v in values]
        (tmp_path / "a.csv").write_text("\r\n".join(rows) + "\r\n\r\n", encoding="utf-8-sig")
        got = perf_frames.read(tmp_path / "a.csv", "frame_ms", None, [])
        assert [ms for _, ms in got.frames] == values and got.unit == "ms"
