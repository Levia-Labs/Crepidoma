import json
import sys
import threading
import time

import claude_batch
import claude_batch_call as call
import pytest
from claude_batch_io import Results
from claude_batch_run import Batch, Job, Limits


def jobs(count):
    return [Job(str(i), i, str(i), str(i)) for i in range(1, count + 1)]


class Fake:
    """Stands in for one command run: fixed cost, records budgets and overlap."""

    def __init__(self, cost):
        self.cost, self.budgets, self.overlap = cost, [], []
        self.active, self.lock = 0, threading.Lock()

    def __call__(self, argv, prompt, timeout, cost_field):
        with self.lock:
            self.active += 1
            self.overlap.append(self.active)
            self.budgets.append(float(argv[-1]) if argv else None)
        time.sleep(0.05)
        with self.lock:
            self.active -= 1
        return call.Outcome(True, "ok", cost=self.cost)


def saved(path, *costs):
    records = [
        {"id": f"old{i}", "status": "ok", "cost": cost, "charged": cost}
        for i, cost in enumerate(costs)
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return Results(path)


def run(monkeypatch, results, limits, fake, count, shares=False):
    monkeypatch.setattr(call, "run", fake)

    def build(budget):
        return [] if budget is None else call.command(["claude"], [], "", budget)

    batch = Batch(results, limits, build, "", shares=shares)
    return batch, batch.run(jobs(count))


@pytest.mark.parametrize("shares", [False, True])
def test_parallel_calls_keep_room_for_the_expected_cost(tmp_path, monkeypatch, shares):
    fake = Fake(0.4)
    limits = Limits(jobs=4, cap=1.0)
    batch, left = run(monkeypatch, Results(tmp_path / "out"), limits, fake, 10, shares)
    assert batch.spent <= 1.0 and len(fake.overlap) == 2 and left == 8
    assert "cap" in batch.stop


@pytest.mark.parametrize(("costs", "calls"), [((0.4,), 1), ((0.4, 0.4), 0)])
def test_resume_expects_the_highest_saved_cost(tmp_path, monkeypatch, costs, calls):
    fake = Fake(0.4)
    limits = Limits(jobs=4, cap=1.0)
    batch, _ = run(monkeypatch, saved(tmp_path / "out", *costs), limits, fake, 6)
    assert len(fake.overlap) == calls and batch.spent <= 1.0


@pytest.mark.parametrize("max_calls", [None, 50])
def test_first_call_runs_alone_while_no_cost_is_known(tmp_path, monkeypatch, max_calls):
    fake = Fake(0.01)
    limits = Limits(jobs=4, cap=10, max_calls=max_calls)
    run(monkeypatch, Results(tmp_path / "out"), limits, fake, 6)
    assert fake.overlap[:2] == [1, 1] and max(fake.overlap) > 1


@pytest.mark.parametrize(("count", "max_calls", "share"), [(2, None, 4.95), (6, 1, 9.9)])
def test_budget_is_divided_by_the_calls_that_can_run(
    tmp_path, monkeypatch, count, max_calls, share
):
    fake = Fake(0.1)
    limits = Limits(jobs=4, cap=10, max_calls=max_calls)
    run(monkeypatch, saved(tmp_path / "out", 0.1), limits, fake, count, shares=True)
    assert fake.budgets[0] == pytest.approx(share)


def test_help_says_a_call_can_cost_more_than_expected():
    text = " ".join(claude_batch.parser().format_help().split())
    assert "more than expected" in text


def test_interrupt_counts_what_was_in_flight(tmp_path, monkeypatch):
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr("claude_batch_run.wait", interrupted)
    batch, left = run(
        monkeypatch, Results(tmp_path / "out"), Limits(cap=1.0), Fake(0.1), 3, shares=True
    )
    assert left == 2 and batch.stop == "interrupted"
    assert Results(tmp_path / "out").spent == 1.0


def test_success_without_any_output_is_a_failure():
    assert not call.parse(0, "  \n", "").ok


def batch_main(tmp_path, out):
    (tmp_path / "in.txt").write_text("a\n", encoding="utf-8")
    log = tmp_path / "called"
    code = "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text('x'); print('done')"
    argv = ["--inputs", str(tmp_path / "in.txt"), "--out", str(out), "--prompt", "{input}"]
    argv += ["--", sys.executable, "-c", code, str(log)]
    return claude_batch.main(argv), log.exists()


def test_output_folder_is_made_before_the_first_call(tmp_path):
    out = tmp_path / "new dir" / "deep" / "out.jsonl"
    assert batch_main(tmp_path, out) == (0, True)
    assert out.is_file()


def test_unwritable_output_is_refused_before_any_call(tmp_path, capsys):
    (tmp_path / "plain").write_text("", encoding="utf-8")
    assert batch_main(tmp_path, tmp_path / "plain" / "out.jsonl") == (2, False)
    assert "cannot write" in capsys.readouterr().err
