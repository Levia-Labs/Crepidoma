import random
from datetime import UTC, datetime, timedelta

import budget_zone
import pytest

NOW = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)


def reset(text, now=NOW):
    return budget_zone.reset_time(text, now)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 23 to 24 hours ahead stays ahead: not yesterday's occurrence.
        ("11am (UTC)", datetime(2027, 1, 2, 11, 0, tzinfo=UTC)),
        ("11:30am (UTC)", datetime(2027, 1, 2, 11, 30, tzinfo=UTC)),
        ("11:40am (UTC)", datetime(2027, 1, 2, 11, 40, tzinfo=UTC)),
        # A few minutes ago is the reset the report meant, not tomorrow's.
        ("11:55am (UTC)", datetime(2027, 1, 1, 11, 55, tzinfo=UTC)),
        ("12pm (UTC)", NOW),
        ("12:01pm (UTC)", datetime(2027, 1, 1, 12, 1, tzinfo=UTC)),
    ],
)
def test_time_without_a_date_is_the_next_such_time(text, expected):
    assert reset(text) == expected


def test_time_without_a_date_is_never_long_past():
    rng = random.Random(3)  # noqa: S311 - repeatable cases
    for _ in range(500):
        now = NOW + timedelta(minutes=rng.randrange(0, 48 * 60))
        text = f"{rng.randrange(1, 13)}:{rng.randrange(0, 60):02d}{rng.choice(['am', 'pm'])} (UTC)"
        assert -budget_zone.GRACE <= reset(text, now) - now <= timedelta(days=1)
