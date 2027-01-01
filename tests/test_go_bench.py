"""go benchmarks against a saved result: limits are inputs, and nothing compared never passes."""

import json
import subprocess
from pathlib import Path

import go_bench
import pytest


def make_module(top: Path, where: str) -> Path:
    subprocess.run(["git", "init", "-q", str(top)], check=True)
    root = top / where
    root.mkdir(parents=True, exist_ok=True)
    (root / "go.mod").write_text("module example.com/game\n", encoding="utf-8")
    return root


def output(ns: float, allocs: int = 0, name: str = "BenchmarkRun", runs: int = 3) -> str:
    row = f"{name}-8 \t 1000 \t {ns} ns/op \t 16 B/op \t {allocs} allocs/op\n"
    return f"goos: any\npkg: example.com/game/core\n{row * runs}PASS\n"


def run(monkeypatch, cwd: Path, argv: list[str], out: str, code: int = 0):
    monkeypatch.chdir(cwd)
    calls = []

    def fake(command, **options):
        calls.append((command, str(options["cwd"])))
        return subprocess.CompletedProcess(command, code, out, "")

    return go_bench.main([*argv, "--go", "go"], run=fake), calls


@pytest.mark.parametrize("where", [".", "services/My Indexer"])
def test_saves_then_compares(tmp_path, monkeypatch, capsys, where):
    root = make_module(tmp_path / "a repo", where)
    base = tmp_path / "a repo" / "bench.json"
    args = ["--baseline", str(base)]
    code, calls = run(monkeypatch, root, [*args, "--save"], output(100))
    assert code == 0 and calls[0][1] == str(root.resolve())
    assert {"-bench", "-benchmem", "-run", "^$"} <= set(calls[0][0])
    assert run(monkeypatch, root, [*args, "--limit", "10"], output(109))[0] == 0
    assert run(monkeypatch, root, [*args, "--limit", "10"], output(130))[0] == 1
    printed = capsys.readouterr().out
    assert "1 compared, 1 over" in printed and "+30.0%" in printed


def test_limit_and_baseline_come_from_the_config(tmp_path, monkeypatch):
    make_module(tmp_path, ".")
    config = '[go]\nbench_baseline = "bench.json"\nbench_limit = 5\n'
    (tmp_path / "crepidoma.toml").write_text(config, encoding="utf-8")
    assert run(monkeypatch, tmp_path, ["--save"], output(100))[0] == 0
    assert run(monkeypatch, tmp_path, [], output(106))[0] == 1
    assert run(monkeypatch, tmp_path, ["--limit", "50"], output(106))[0] == 0


@pytest.mark.parametrize("argv", [[], ["--baseline", "b.json"], ["--limit", "5"]])
def test_missing_inputs_are_named(tmp_path, monkeypatch, capsys, argv):
    make_module(tmp_path, ".")
    (tmp_path / "b.json").write_text('{"benchmarks": {"a": {"ns/op": 1}}}', encoding="utf-8")
    assert run(monkeypatch, tmp_path, argv, output(1))[0] == 2
    assert "bench_" in capsys.readouterr().err


@pytest.mark.parametrize("saved", [None, "not json", "{}", '{"benchmarks": {}}'])
def test_unusable_baseline_is_not_a_pass(tmp_path, monkeypatch, saved):
    make_module(tmp_path, ".")
    if saved is not None:
        (tmp_path / "b.json").write_text(saved, encoding="utf-8")
    code = run(monkeypatch, tmp_path, ["--baseline", "b.json", "--limit", "5"], output(1))[0]
    assert code == 2


def test_no_benchmarks_and_failed_runs_fail_and_save_nothing(tmp_path, monkeypatch):
    make_module(tmp_path, ".")
    args = ["--baseline", "b.json", "--save"]
    assert run(monkeypatch, tmp_path, args, "PASS\n")[0] == 1
    assert run(monkeypatch, tmp_path, args, output(1), code=1)[0] == 1
    assert not (tmp_path / "b.json").exists()


def test_a_vanished_benchmark_fails_and_a_new_one_is_listed(tmp_path, monkeypatch, capsys):
    make_module(tmp_path, ".")
    args = ["--baseline", "b.json"]
    assert run(monkeypatch, tmp_path, [*args, "--save"], output(1))[0] == 0
    other = output(1, name="BenchmarkOther")
    assert run(monkeypatch, tmp_path, [*args, "--limit", "5"], other)[0] == 1
    printed = capsys.readouterr().out
    assert "missing: example.com/game/core BenchmarkRun" in printed and "new:" in printed


def test_allocations_from_zero_are_over_any_limit(tmp_path, monkeypatch):
    make_module(tmp_path, ".")
    args = ["--baseline", "b.json", "--metric", "allocs/op"]
    assert run(monkeypatch, tmp_path, [*args, "--save"], output(1))[0] == 0
    assert run(monkeypatch, tmp_path, [*args, "--limit", "1000"], output(1, allocs=1))[0] == 1


def test_baseline_outside_the_repo_is_refused_on_save(tmp_path, monkeypatch):
    make_module(tmp_path / "repo", ".")
    args = ["--baseline", str(tmp_path / "out.json"), "--save"]
    assert run(monkeypatch, tmp_path / "repo", args, output(1))[0] == 2


@pytest.mark.parametrize("values", [[5], [9, 1, 5], [1, 100, 2, 3], [7, 7, 7, 7, 7]])
def test_repeated_runs_reduce_to_the_median(values):
    text = "".join(f"BenchmarkA-4 \t 1 \t {value} ns/op\n" for value in values)
    median = sorted(values)
    middle = (median[(len(median) - 1) // 2] + median[len(median) // 2]) / 2
    assert go_bench.parse(text)["BenchmarkA"]["ns/op"] == middle


def test_proc_suffix_is_only_stripped_when_shared():
    text = "BenchmarkA/n-10 \t 1 \t 1 ns/op\nBenchmarkA/n-20 \t 1 \t 2 ns/op\n"
    assert sorted(go_bench.parse(text)) == ["BenchmarkA/n-10", "BenchmarkA/n-20"]
    assert json.dumps(go_bench.parse("")) == "{}"


# Recorded: go 1.26.2 windows/386, `go test -run ^$ -bench . -count 2 -benchtime 5x ./...` over
# benchmarks that print; the `cpu:` line is left out.
PRINTING = (
    "goos: windows\ngoarch: 386\npkg: example.com/game\n"
    "BenchmarkLine-24      \tnoise\n"
    "       5\t      1820 ns/op\n"
    "BenchmarkLine-24      \tnoise\nnoise\n"
    "       5\t      2720 ns/op\n"
    "gluedBenchmarkInline-24    \tglued       5\t      3100 ns/op\n"
    "BenchmarkInline-24    \tgluedglued       5\t      2360 ns/op\n"
    "PASS\nok  \t"
    "example.com/game\t0.477s\n"
)
# Same run: a sub-benchmark that skips after its first iteration.
SKIPPING = (
    "pkg: example.com/game\nparent\n"
    "BenchmarkSub/leaf-24  \t       0\t               NaN ns/op\nPASS\n"
)


def test_rows_split_by_benchmark_output_are_joined():
    results, lost = go_bench.read(PRINTING)
    assert lost == []
    assert results == {
        "example.com/game BenchmarkLine": {"ns/op": 2270},
        "example.com/game BenchmarkInline": {"ns/op": 2730},
    }


@pytest.mark.parametrize(
    "text",
    [
        SKIPPING,
        "BenchmarkA-8 \tnoise\nPASS\n",
        "BenchmarkA-8 \tnoise\nBenchmarkB-8 \t 5\t 1 ns/op\n",
        "BenchmarkA-8 \t\npkg: example.com/other\n",
        "noise 5\t 1 ns/op\n",
    ],
)
def test_a_started_benchmark_without_a_result_is_reported(tmp_path, monkeypatch, capsys, text):
    assert go_bench.read(text)[1]
    make_module(tmp_path, ".")
    args = ["--baseline", "b.json", "--save"]
    assert run(monkeypatch, tmp_path, args, output(1) + text)[0] == 1
    assert "without a result" in capsys.readouterr().out
    assert not (tmp_path / "b.json").exists()


@pytest.mark.parametrize("drop", ["saved", "current"])
def test_a_requested_metric_missing_from_either_side_fails(tmp_path, monkeypatch, capsys, drop):
    make_module(tmp_path, ".")
    args = ["--baseline", "b.json", "--metric", "ns/op", "--metric", "MB/s"]
    full = output(1).replace(" ns/op", " ns/op \t 5 MB/s")
    first, second = (output(1), full) if drop == "saved" else (full, output(1))
    assert run(monkeypatch, tmp_path, [*args, "--save"], first)[0] == 0
    assert run(monkeypatch, tmp_path, [*args, "--limit", "5"], second)[0] == 1
    assert f"no MB/s in the {drop} result" in capsys.readouterr().out
