import json
from datetime import UTC, datetime, timedelta

import budget
import budget_chart
import budget_log
import pytest

# Naive local times made aware: the table is cut at local midnights, whatever zone runs the test.
RESET = datetime(2026, 1, 15, 12).astimezone()
NOW = datetime(2026, 1, 12, 12).astimezone()
WEEK = timedelta(days=7)


@pytest.fixture(autouse=True)
def state(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    return tmp_path


def reading(used=40.0, window="seven_day", reset=RESET):
    return {"window": window, "utilization": used, "resets_at": reset.isoformat()}


def sample(at, used, reset=RESET, window="seven_day"):
    return {"at": at.isoformat(), **reading(used, window, reset)}


def live(monkeypatch, five=10.0, seven=20.0):
    reset = (datetime.now(UTC) + timedelta(hours=60)).isoformat()
    five_reset = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    payload = {
        "five_hour": {"utilization": five, "resets_at": five_reset},
        "seven_day": {"utilization": seven, "resets_at": reset},
    }
    monkeypatch.setattr(budget, "fetch", lambda: (payload, ""))


def test_log_is_one_user_file_outside_any_project(state):
    assert budget_log.log_path() == state / "crepidoma" / "budget.jsonl"


def test_every_show_appends_one_line_per_window(monkeypatch, capsys):
    live(monkeypatch)
    budget.main(["show"])
    budget.main(["show", "--json"])
    text = budget_log.log_path().read_text(encoding="utf-8")
    entries = [json.loads(line) for line in text.splitlines()]
    assert [entry["window"] for entry in entries] == ["five_hour", "seven_day"] * 2
    assert entries[1]["utilization"] == 20.0
    assert datetime.fromisoformat(entries[0]["at"]).tzinfo


def test_show_starts_with_local_timestamp(monkeypatch, capsys):
    live(monkeypatch)
    budget.main(["show"])
    first, _, source = capsys.readouterr().out.splitlines()[0].partition(" (")
    assert source == "source: usage endpoint)"
    age = datetime.now() - datetime.strptime(first, "%Y-%m-%d %H:%M")
    assert timedelta(0) <= age < timedelta(minutes=2)


def test_show_json_stays_json_and_carries_the_time(monkeypatch, capsys):
    live(monkeypatch)
    budget.main(["show", "--json"])
    assert datetime.fromisoformat(json.loads(capsys.readouterr().out)["at"]).tzinfo


def test_unwritable_log_warns_but_still_shows(monkeypatch, capsys, tmp_path):
    live(monkeypatch)
    blocker = tmp_path / "file"
    blocker.write_text("", encoding="utf-8")
    monkeypatch.setenv("XDG_STATE_HOME", str(blocker))
    assert budget.main(["show"]) == 0
    captured = capsys.readouterr()
    assert "7d" in captured.out
    assert "not saved" in captured.err


def test_samples_skip_malformed_lines():
    path = budget_log.log_path()
    path.parent.mkdir(parents=True)
    good = json.dumps(sample(NOW, 40.0))
    path.write_text(f'{good}\n{{"at": "x"}}\nnot json\n[]\n{good[:20]}\n', encoding="utf-8")
    assert len(budget_log.samples()) == 1


def test_forecast_continues_the_average_burn_to_the_reset():
    # 40% over the 4 days since the window opened: 10% a day.
    points = budget_chart.burnout(reading(), NOW, [])
    ahead = [(moment, used) for moment, used in points if moment > NOW]
    assert [moment.day for moment, _ in ahead] == [13, 14, 15, 15]
    assert [used for _, used in ahead] == pytest.approx([45, 55, 65, 70])
    assert ahead[-1][0] == RESET


def test_past_days_show_the_last_reading_and_leave_gaps_blank():
    log = [
        sample(NOW - timedelta(days=4) + timedelta(hours=2), 3.0),
        sample(NOW - timedelta(days=4) + timedelta(hours=8), 5.0),
        sample(NOW - timedelta(days=3), 12.0),
        sample(NOW - timedelta(days=1), 30.0),
    ]
    points = budget_chart.burnout(reading(), NOW, log)
    assert [used for moment, used in points if moment <= NOW] == [5.0, 12.0, None, 30.0, 40.0]


def test_other_windows_and_earlier_weeks_are_ignored():
    log = [
        sample(NOW - timedelta(days=1), 88.0, reset=RESET - WEEK),
        sample(NOW - timedelta(days=1), 77.0, window="seven_day_opus"),
        # The endpoint's reset time jitters by fractions of a second between reads.
        sample(NOW - timedelta(days=1), 30.0, reset=RESET + timedelta(milliseconds=400)),
    ]
    points = budget_chart.burnout(reading(), NOW, log)
    assert [used for moment, used in points if moment <= NOW] == [None, None, None, 30.0, 40.0]


def test_fresh_window_has_no_forecast():
    opened = RESET - WEEK + timedelta(minutes=5)
    points = budget_chart.burnout(reading(1.0), opened, [])
    assert {used for moment, used in points if moment > opened} == {None}


def test_table_is_date_and_used_only():
    assert budget_chart.lines([reading()], NOW, []) == [
        "date             |  used",
        "2026-01-08 23:59 |     -",
        "2026-01-09 23:59 |     -",
        "2026-01-10 23:59 |     -",
        "2026-01-11 23:59 |     -",
        "2026-01-12 12:00 | 40.0%",
        "2026-01-12 23:59 | 45.0%",
        "2026-01-13 23:59 | 55.0%",
        "2026-01-14 23:59 | 65.0%",
        "2026-01-15 12:00 | 70.0%",
    ]


def test_tables_are_named_only_when_there_are_several():
    rows = [reading(), reading(window="seven_day_opus")]
    text = budget_chart.lines(rows, NOW, [])
    assert [line for line in text if line and "|" not in line] == ["7d", "seven_day_opus"]


@pytest.mark.parametrize(
    ("used", "tint"),
    [
        (89.9, budget_chart.GREEN),
        (90.0, budget_chart.ORANGE),
        (100.0, budget_chart.ORANGE),
        # Judged as printed: 100.04 reads "100.0%", which is not above 100.
        (100.04, budget_chart.ORANGE),
        (100.1, budget_chart.RED),
    ],
)
def test_used_is_coloured_by_level(used, tint):
    line = next(
        line
        for line in budget_chart.lines([reading(used)], NOW, [], colour=True)
        if "12:00" in line
    )
    assert line == f"2026-01-12 12:00 | {tint}{f'{used:.1f}%'.rjust(6)}{budget_chart.PLAIN}"


def test_unknown_usage_and_header_stay_uncoloured():
    text = budget_chart.lines([reading()], NOW, [], colour=True)
    assert not any("\x1b" in line for line in text[:5])


def test_chart_prints_timestamp_and_only_weekly_windows(monkeypatch, capsys):
    live(monkeypatch)
    assert budget.main(["chart"]) == 0
    out = capsys.readouterr().out
    datetime.strptime(out.splitlines()[0], "%Y-%m-%d %H:%M (source: usage endpoint)")
    assert out.count("date") == 1
    assert "20.0%" in out
    assert "\x1b" not in out
    assert len(budget_log.samples()) == 2


def test_chart_falls_back_to_the_last_logged_reading(monkeypatch, capsys):
    live(monkeypatch, seven=33.0)
    budget.main(["show"])
    capsys.readouterr()
    monkeypatch.setattr(budget, "fetch", lambda: (None, "HTTP 429"))
    assert budget.main(["chart"]) == 0
    captured = capsys.readouterr()
    assert "33.0%" in captured.out
    assert "HTTP 429" in captured.err


def test_chart_marks_the_last_reading_as_old_with_its_age(monkeypatch, capsys):
    now = datetime.now(UTC)
    row = {"window": "seven_day", "utilization": 33.0, "source": "endpoint"}
    row["resets_at"] = (now + timedelta(days=3)).isoformat()
    budget_log.record([row], now - timedelta(minutes=90))
    monkeypatch.setattr(budget, "fetch", lambda: (None, "HTTP 429"))
    assert budget.main(["chart"]) == 0
    first = capsys.readouterr().out.splitlines()[0]
    assert first.startswith("OLD reading from ") and "1h 30m ago" in first
    assert "Not the current usage" in first


def test_chart_without_any_reading_is_unknown(monkeypatch, capsys):
    monkeypatch.setattr(budget, "fetch", lambda: (None, "no token"))
    assert budget.main(["chart"]) == 1
    assert "no token" in capsys.readouterr().err
