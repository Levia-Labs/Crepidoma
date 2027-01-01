import json
import random
import sys

import claude_batch
import claude_batch_call as call
import claude_batch_io as bio
import pytest

FAKE = """
import json, sys
from pathlib import Path

mode, log = sys.argv[1], Path(sys.argv[2])
prompt = sys.stdin.buffer.read().decode("utf-8")
seen = log.read_text(encoding="utf-8").count(prompt + "\\n") if log.exists() else 0
with log.open("a", encoding="utf-8") as handle:
    handle.write(prompt + "\\n")
out = {"type": "result", "subtype": "success", "is_error": False, "result": "got " + prompt}
if mode != "free":
    out["total_cost_usd"] = 0.25
if mode == "limit" and not seen or mode == "limited":
    out.update(is_error=True, result="429 rate limit, retry after 0", total_cost_usd=0)
if mode == "flaky" and "b" in prompt.split()[-1]:
    print("boom", file=sys.stderr)
    sys.exit(1)
print(json.dumps(out))
"""


@pytest.fixture
def batch(tmp_path, capsys):
    home = tmp_path / "my batch"
    home.mkdir()
    (home / "fake.py").write_text(FAKE, encoding="utf-8")

    def run(inputs, *options, mode="cost"):
        (home / "in.txt").write_text("".join(f"{item}\n" for item in inputs), encoding="utf-8")
        argv = ["--inputs", str(home / "in.txt"), "--out", str(home / "out.jsonl")]
        argv += ["--prompt", "do {input}", "--wait", "0", *options]
        argv += ["--", sys.executable, str(home / "fake.py"), mode, str(home / "calls.log")]
        code = claude_batch.main(argv)
        captured = capsys.readouterr()
        return code, captured.out + captured.err

    run.records = lambda: [
        json.loads(line)
        for line in (home / "out.jsonl").read_text(encoding="utf-8").splitlines()
        if line.startswith("{") and line.endswith("}")
    ]
    run.calls = lambda: (
        (home / "calls.log").read_text(encoding="utf-8").splitlines()
        if (home / "calls.log").exists()
        else []
    )
    run.home = home
    return run


def test_each_input_gives_one_line(batch):
    code, out = batch(["a", "b", "\u0105 {input}"], "--jobs", "2")
    assert code == 0, out
    records = {record["input"]: record for record in batch.records()}
    assert records["\u0105 {input}"]["result"] == "got do \u0105 {input}"
    assert records["a"]["status"] == "ok" and records["a"]["cost"] == 0.25
    assert "done 3" in out and "0.75" in out


def test_resume_runs_only_what_is_left(batch):
    assert batch(["a", "b"], "--max-calls", "1")[0] == 3
    with (batch.home / "out.jsonl").open("a", encoding="utf-8") as handle:
        handle.write('{"id": "torn')
    code, out = batch(["a", "b"])
    assert code == 0, out
    assert batch.calls() == ["do a", "do b"]
    assert "already done 1" in out
    code, out = batch(["a", "b"])
    assert code == 0 and "nothing to run" in out
    assert len(batch.calls()) == 2


def test_cap_stops_and_counts_earlier_runs(batch):
    code, out = batch(["a", "b", "c", "d"], "--cap", "0.5")
    assert code == 3 and "cap" in out and "not run 2" in out
    assert len(batch.calls()) == 2
    code, out = batch(["a", "b", "c", "d"], "--cap", "0.5")
    assert code == 3 and len(batch.calls()) == 2


def test_cap_without_reported_cost_is_refused(batch):
    code, out = batch(["a", "b", "c"], "--cap", "1", "--jobs", "3", mode="free")
    assert code == 2 and "--max-calls" in out
    assert len(batch.calls()) == 1


def test_cap_without_reported_cost_runs_under_a_call_limit(batch):
    code, out = batch(["a", "b", "c"], "--cap", "1", "--max-calls", "2", mode="free")
    assert code == 3 and len(batch.calls()) == 2
    assert "cost not reported" in out


def test_rate_limit_waits_and_retries(batch):
    code, out = batch(["a"], mode="limit")
    assert code == 0, out
    assert batch.records()[-1]["attempts"] == 2


def test_lasting_rate_limit_stops_the_run(batch):
    code, out = batch(["a", "b"], "--retries", "1", mode="limited")
    assert code == 3 and "rate limit" in out
    assert batch.calls() == ["do a", "do a"]


def test_one_failure_does_not_stop_the_rest(batch):
    code, out = batch(["a", "b", "c"], "--retries", "1", mode="flaky")
    assert code == 1 and "failed 1" in out and "boom" in out
    assert [r["status"] for r in batch.records()].count("ok") == 2
    assert batch.calls().count("do b") == 2


@pytest.mark.parametrize("inputs", [[], ["", "  "]])
def test_no_input_is_not_a_pass(batch, inputs):
    assert batch(inputs)[0] == 2


def test_out_file_that_is_not_a_result_file_is_left_alone(batch):
    (batch.home / "out.jsonl").write_text("precious\n", encoding="utf-8")
    code, _ = batch(["a"])
    assert code == 2
    assert (batch.home / "out.jsonl").read_text(encoding="utf-8") == "precious\n"


def test_missing_command_is_usage_error(tmp_path, capsys):
    (tmp_path / "in.txt").write_text("a\n", encoding="utf-8")
    argv = ["--inputs", str(tmp_path / "in.txt"), "--out", str(tmp_path / "o"), "--prompt"]
    assert claude_batch.main([*argv, "{input}", "--claude", str(tmp_path / "no-such")]) == 2
    assert "--claude" in capsys.readouterr().err


def test_jsonl_inputs_fill_named_fields(tmp_path):
    path = tmp_path / "in.jsonl"
    path.write_text('{"id": "one", "name": "Game", "n": 2}\n"plain"\n', encoding="utf-8")
    first, second = bio.read_inputs(str(path))
    assert bio.render("{name} x{n} {other} {}", first) == "Game x2 {other} {}"
    assert bio.render("see {input}", second) == "see plain"
    with pytest.raises(bio.UsageError):
        bio.render("no placeholder", second)


def test_property_render_never_expands_inside_a_value():
    rng = random.Random(3)  # noqa: S311
    for _ in range(500):
        value = "".join(rng.choice("{}input_ \\$1g<>") for _ in range(rng.randint(0, 30)))
        assert bio.render("[{input}|{input}]", {"input": value}) == f"[{value}|{value}]"


def test_default_command_uses_print_mode_json_model_and_budget():
    argv = call.command(["claude"], [], "some-model", 0.5)
    assert argv == [
        "claude",
        "-p",
        "--output-format",
        "json",
        "--model",
        "some-model",
        "--max-budget-usd",
        "0.5",
    ]
    assert call.command([], ["tool", "--m={model}"], "x", 1.0) == ["tool", "--m=x"]


@pytest.mark.parametrize(
    ("code", "stdout", "ok", "limited"),
    [
        (
            0,
            '{"is_error": false, "result": "fine, mentions 429", "total_cost_usd": 1}',
            True,
            False,
        ),
        (1, '{"is_error": true, "api_error_status": 429}', False, True),
        (1, "Overloaded", False, True),
        (0, "plain text", True, False),
        (0, '{"is_error": true, "subtype": "error_max_budget_usd"}', False, False),
    ],
)
def test_parse(code, stdout, ok, limited):
    found = call.parse(code, stdout, "")
    assert (found.ok, found.rate_limited) == (ok, limited)
