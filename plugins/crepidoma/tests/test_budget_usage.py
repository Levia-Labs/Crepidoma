import random
from datetime import UTC, datetime, timedelta, timezone

import budget_usage
import budget_zone
import pytest
from budget_samples import NOTE, REPORT

NOW = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
PLUS_ONE = timezone(timedelta(hours=1))


def zones(name):
    if name == "Test/Plus":
        return PLUS_ONE
    raise KeyError(name)


def reset(text, now=NOW, local=False):
    return budget_zone.reset_time(text, now, zones, lambda name: local)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Jan 6, 6am (Test/Plus)", datetime(2027, 1, 6, 5, 0, tzinfo=UTC)),
        ("Jan 1, 9:50pm (Test/Plus)", datetime(2027, 1, 1, 20, 50, tzinfo=UTC)),
        ("Jan 6 at 6am (Test/Plus)", datetime(2027, 1, 6, 5, 0, tzinfo=UTC)),
        ("Jan 6, 12am (Test/Plus)", datetime(2027, 1, 5, 23, 0, tzinfo=UTC)),
        ("Jan 6, 12pm (Test/Plus)", datetime(2027, 1, 6, 11, 0, tzinfo=UTC)),
        # No time: the start of that day. No date: the next such time.
        ("Jan 6 (Test/Plus)", datetime(2027, 1, 5, 23, 0, tzinfo=UTC)),
        ("9:50pm (Test/Plus)", datetime(2027, 1, 1, 20, 50, tzinfo=UTC)),
        ("6am (Test/Plus)", datetime(2027, 1, 2, 5, 0, tzinfo=UTC)),
        ("Jan 6, 6am (UTC)", datetime(2027, 1, 6, 6, 0, tzinfo=UTC)),
    ],
)
def test_reset_picks_the_next_matching_date(text, expected):
    assert reset(text) == expected


def test_reset_crosses_new_year():
    late = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    assert reset("Jan 4, 6am (UTC)", late) == datetime(2027, 1, 4, 6, 0, tzinfo=UTC)
    assert reset("1am (UTC)", late.replace(day=31, hour=23)) == datetime(2027, 1, 1, 1, tzinfo=UTC)


def test_reset_just_passed_is_not_next_year():
    assert reset("Jan 1, 11:50am (UTC)") == datetime(2027, 1, 1, 11, 50, tzinfo=UTC)


def test_unknown_zone_is_local_only_when_the_machine_is_in_it():
    assert reset("Jan 6, 6am (Nowhere/Town)") is None
    assert reset("Jan 6, 6am (Nowhere/Town)", local=True) == datetime(2027, 1, 6, 6).astimezone()


@pytest.mark.parametrize(
    "text",
    ["", "soon", "in 3h (UTC)", "Jan 6, 6am", "Foo 6, 6am (UTC)", "Feb 30 (UTC)", "13pm (UTC)"],
)
def test_unreadable_reset_is_unknown_not_guessed(text):
    assert reset(text) is None


def test_local_zone_match_uses_windows_ids():
    ids = {"Europe/Paris": "Central", "Europe/Berlin": "West"}
    assert budget_zone.windows_matches("Europe/Paris", "Central", ids.get)
    assert not budget_zone.windows_matches("Europe/Berlin", "Central", ids.get)
    assert not budget_zone.windows_matches("Nowhere/Town", None, ids.get)


def test_report_yields_the_windows():
    report = budget_usage.parse(REPORT, NOW)
    assert [(w["window"], w["utilization"]) for w in report["windows"]] == [
        ("five_hour", 4.0),
        ("seven_day", 25.0),
        ("seven_day_fable", 0.0),
    ]
    assert report["windows"][0]["resets_at"] == "2027-01-01T21:50:00+00:00"
    assert report["windows"][2]["label"] == "Weekly Fable"
    assert budget_usage.problem(report) == ""


def test_report_yields_the_contributions():
    report = budget_usage.parse(REPORT, NOW)
    day, week = report["periods"]
    assert report["note"] == NOTE
    assert (day["period"], day["requests"], day["sessions"]) == ("Last 24h", 120, 2)
    assert day["behaviours"][0] == {"percent": 51.0, "text": 'Review the "demo" plugin'}
    assert day["skills"][0] == {"name": "/demo-skill", "percent": 3.0}
    assert day["subagents"][1] == {"name": "demo:reviewer", "percent": 7.0}
    assert day["more"] == {"subagents": 2}
    assert week["sessions"] == 1
    assert week["other"] == ["  A line nobody has seen before"]


@pytest.mark.parametrize(
    "text",
    ["", "Nothing to see", "Current session: four percent", "Current session: 4% left"],
)
def test_empty_or_changed_report_is_an_error_not_zero(text):
    report = budget_usage.parse(text, NOW)
    assert report["windows"] == []
    assert budget_usage.problem(report)


def test_one_changed_window_line_fails_the_whole_reading():
    report = budget_usage.parse(REPORT.replace("4% used", "4 % used"), NOW)
    assert "Current session" in budget_usage.problem(report)


def test_any_percentages_and_model_names_round_trip():
    rng = random.Random(7)  # noqa: S311 - repeatable cases
    for _ in range(300):
        used = rng.randrange(0, 1500) / 10
        name = "".join(rng.choice("ABCdef") for _ in range(rng.randrange(1, 9)))
        line = f"Current week ({name}): {used:g}% used · resets Jan 6, 6am (UTC)"
        (window,) = budget_usage.parse(line, NOW)["windows"]
        assert window["utilization"] == used
        assert window["window"] == f"seven_day_{name.lower()}"


def test_arbitrary_text_never_raises():
    rng = random.Random(11)  # noqa: S311 - repeatable cases
    parts = ["Current ", "week", " (", ")", ": ", "5%", " used", " · ", "resets ", "Top ", "Last "]
    for _ in range(500):
        text = "".join(rng.choice([*parts, "\n", "  ", "What's contributing"]) for _ in range(20))
        budget_usage.parse(text, NOW)
