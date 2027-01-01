"""A reading that may be missing a limit never passes for spare allowance."""

import json
import subprocess

import budget
import budget_source
import budget_usage
import hooks_budget
import pytest
import usage_rate
from budget_samples import REPORT, SECTION
from test_budget_all import NOW, answers

EXTRA = "Extra usage: 10% used"
UNREAD = REPORT.replace("Current session", f"{EXTRA}\nCurrent session")


def without(start):
    return "\n".join(line for line in REPORT.splitlines() if not line.startswith(start))


def from_claude(monkeypatch, text):
    monkeypatch.setattr(budget_source, "endpoint", lambda timeout=0: (None, "429: limited"))
    report = budget_usage.parse(text, NOW)
    monkeypatch.setattr(budget_source, "from_claude", lambda timeout: (report, ""))


@pytest.mark.parametrize(
    "line",
    [EXTRA, "Current week (Opus): 7 % used", "  Weekly limit: 99.5% used"],
)
def test_an_unknown_limit_line_is_kept_as_unread(line):
    report = budget_usage.parse(REPORT.replace("Current session", f"{line}\nCurrent session"), NOW)
    assert report["changed"] == [line.strip()]
    assert line in report["other"]
    assert budget_usage.payload(report)["_unread"] == [line.strip()]


def test_a_complete_report_has_nothing_unread():
    assert "_unread" not in budget_usage.payload(budget_usage.parse(REPORT, NOW))


@pytest.mark.parametrize(
    "text",
    [UNREAD, without("Current session"), without("Current week (all models)")],
)
def test_check_is_unknown_on_an_incomplete_reading(monkeypatch, capsys, text):
    from_claude(monkeypatch, text)
    assert budget.main(["check"]) == 1
    assert capsys.readouterr().out == ""
    assert budget.main(["--json", "--ceiling", "95"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_check_needs_only_the_windows_it_judges(monkeypatch):
    from_claude(monkeypatch, without("Current week (all models)"))
    assert budget.main(["check", "--window", "five_hour"]) == 0
    assert budget.main(["check", "--window", "seven_day"]) == 1


def test_wait_and_live_do_not_pass_an_incomplete_reading(monkeypatch, capsys):
    from_claude(monkeypatch, UNREAD)
    ticks = iter([0.0, 10.0])
    monkeypatch.setattr(budget.time, "monotonic", lambda: next(ticks, 1000.0))
    monkeypatch.setattr(budget.time, "sleep", lambda nap: None)
    assert budget.main(["wait", "--timeout", "30"]) == 1
    assert usage_rate.main(["live", "--json"]) == 1
    assert EXTRA in capsys.readouterr().out


def test_show_prints_the_windows_and_the_unread_line(monkeypatch, capsys):
    from_claude(monkeypatch, UNREAD)
    assert budget.main(["show"]) == 1
    captured = capsys.readouterr()
    assert "25.0%" in captured.out
    assert EXTRA in captured.err and "incomplete" in captured.err
    assert budget.main(["show", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False and EXTRA in data["reason"]
    assert data["windows"]


def test_all_prints_the_unread_line_with_a_warning(monkeypatch, capsys):
    from_claude(monkeypatch, UNREAD)
    assert budget.main(["all"]) == 1
    captured = capsys.readouterr()
    assert "25.0%" in captured.out and EXTRA in captured.out and SECTION in captured.out
    assert EXTRA in captured.err and "incomplete" in captured.err


def test_all_warns_about_an_unread_line_beside_endpoint_windows(monkeypatch, capsys):
    five = {"five_hour": {"utilization": 11.0}, "seven_day": {"utilization": 12.0}}
    answers(monkeypatch, endpoint=five, text=UNREAD)
    assert budget.main(["all"]) == 1
    captured = capsys.readouterr()
    assert "11.0%" in captured.out and EXTRA in captured.out and "incomplete" in captured.err


SPENT = UNREAD.replace("4% used", "96% used")


@pytest.mark.parametrize(
    "text",
    [
        SPENT,
        without("Current week (all models)").replace("4% used", "96% used"),
        without("Current session").replace("25% used", "95% used"),
    ],
)
def test_a_spent_window_is_over_even_in_an_incomplete_reading(monkeypatch, capsys, text):
    from_claude(monkeypatch, text)
    assert budget.main(["check"]) == 3
    captured = capsys.readouterr()
    assert captured.out.startswith("over 95%")
    assert captured.err.strip()
    assert budget.main(["--json", "--ceiling", "95"]) == 3
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True and data["over_ceiling"] is True and data["reason"]


def test_the_unread_line_is_printed_beside_over(monkeypatch, capsys):
    from_claude(monkeypatch, SPENT)
    assert budget.main(["check"]) == 3
    assert EXTRA in capsys.readouterr().err


def test_the_hook_blocks_on_a_spent_window_of_an_incomplete_reading(monkeypatch, capsys, tmp_path):
    from_claude(monkeypatch, SPENT)
    budget.main(["--json", "--ceiling", "95"])
    answer = subprocess.CompletedProcess([], 3, capsys.readouterr().out, "")
    monkeypatch.setattr(hooks_budget, "USAGE_CACHE", tmp_path / "usage.json")
    monkeypatch.setattr(hooks_budget.subprocess, "run", lambda *a, **k: answer)
    assert "96%" in hooks_budget.budget_refusal()


def test_wait_and_live_answer_over_on_a_spent_incomplete_reading(monkeypatch, capsys):
    from_claude(monkeypatch, SPENT)
    ticks = iter([0.0, 10.0])
    monkeypatch.setattr(budget.time, "monotonic", lambda: next(ticks, 1000.0))
    monkeypatch.setattr(budget.time, "sleep", lambda nap: None)
    assert budget.main(["wait", "--timeout", "30"]) == 3
    assert EXTRA in capsys.readouterr().err
    assert usage_rate.main(["live"]) == 3
    assert EXTRA in capsys.readouterr().err
    assert usage_rate.main(["live", "--json"]) == 3
    assert EXTRA in json.loads(capsys.readouterr().out)["reason"]
