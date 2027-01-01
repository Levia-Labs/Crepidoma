import io
import json
import sys
from datetime import UTC, datetime, timedelta

import budget
import budget_log
import budget_source
import budget_usage
import pytest
from budget_samples import NOTE, REPORT, SECTION

NOW = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
ENDPOINT = {"five_hour": {"utilization": 11.0, "resets_at": None}}


def answers(monkeypatch, endpoint=None, text=REPORT):
    first = (endpoint, "") if endpoint else (None, "429: limited")
    report = (budget_usage.parse(text, NOW), "") if text is not None else (None, "no claude")
    monkeypatch.setattr(budget_source, "endpoint", lambda timeout=0: first)
    monkeypatch.setattr(budget_source, "from_claude", lambda timeout: report)


def test_all_prints_windows_then_the_report_as_is(monkeypatch, capsys):
    answers(monkeypatch)
    assert budget.main(["all"]) == 0
    out = capsys.readouterr().out
    assert "claude -p" in out and "seven_day_fable" in out
    assert out.index("seven_day_fable") < out.index("What's contributing")
    assert SECTION in out
    assert [entry["source"] for entry in budget_log.samples()] == ["claude"] * 3


def test_all_takes_windows_from_the_endpoint_when_it_answers(monkeypatch, capsys):
    answers(monkeypatch, endpoint=ENDPOINT)
    assert budget.main(["all"]) == 0
    out = capsys.readouterr().out
    assert "11.0%" in out and "usage endpoint" in out and SECTION in out


def test_all_keeps_unknown_lines(monkeypatch, capsys):
    answers(monkeypatch, text="A new banner\n" + REPORT)
    assert budget.main(["all"]) == 0
    assert "A new banner" in capsys.readouterr().out


def test_all_json(monkeypatch, capsys):
    answers(monkeypatch)
    assert budget.main(["all", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] and data["source"] == "claude"
    assert data["contributing"]["note"] == NOTE
    assert data["contributing"]["periods"][0]["plugins"][0] == {"name": "demo", "percent": 51.0}
    assert data["windows"][1]["utilization"] == 25.0


@pytest.mark.parametrize("text", ["", "Usage is unavailable", REPORT.split("What's")[0]])
def test_all_with_empty_or_changed_report_is_an_error(monkeypatch, capsys, text):
    answers(monkeypatch, endpoint=ENDPOINT, text=text)
    assert budget.main(["all"]) == 1
    captured = capsys.readouterr()
    assert "report" in captured.err
    assert " 0.0%" not in captured.out
    assert budget.main(["all", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_all_without_claude_still_shows_the_endpoint_windows(monkeypatch, capsys):
    answers(monkeypatch, endpoint=ENDPOINT, text=None)
    assert budget.main(["all"]) == 1
    captured = capsys.readouterr()
    assert "11.0%" in captured.out and "no claude" in captured.err


def log_old(minutes=90, reset=timedelta(hours=3)):
    now = datetime.now(UTC)
    row = {"window": "five_hour", "utilization": 99.0, "source": "endpoint"}
    row["resets_at"] = None if reset is None else (now + reset).isoformat()
    budget_log.record([row], now - timedelta(minutes=minutes))


@pytest.mark.parametrize("reset", [timedelta(hours=3), timedelta(hours=-1), None])
def test_show_marks_the_last_reading_as_old(monkeypatch, capsys, reset):
    log_old(reset=reset)
    monkeypatch.setattr(budget, "fetch", lambda: (None, "429: limited"))
    assert budget.main(["show"]) == 1
    captured = capsys.readouterr()
    assert "429" in captured.err
    assert "OLD" in captured.out and "1h 30m" in captured.out and "99.0%" in captured.out
    assert budget.main(["show", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False and "windows" not in data
    assert data["stale"]["age_seconds"] >= 5400
    assert data["stale"]["windows"][0]["utilization"] == 99.0
    # The old reading is shown, never logged again as a new one.
    assert len(budget_log.samples()) <= 1


def test_show_with_nothing_logged_just_says_why(monkeypatch, capsys):
    monkeypatch.setattr(budget, "fetch", lambda: (None, "429: limited"))
    assert budget.main(["show"]) == 1
    assert capsys.readouterr().out == ""


def test_check_never_treats_an_old_reading_as_current(monkeypatch, capsys):
    log_old()
    monkeypatch.setattr(budget, "fetch", lambda: (None, "429: limited"))
    assert budget.main(["check"]) == 1
    assert "99" not in capsys.readouterr().out


def test_output_survives_a_narrow_console(monkeypatch):
    answers(monkeypatch, text=REPORT.replace("demo", "de\U0001f600o"))
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="ascii"))
    assert budget.main(["all"]) == 0
    sys.stdout.flush()
    assert b"de?o" in raw.getvalue()
