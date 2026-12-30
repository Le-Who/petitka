"""Игровые сутки меняются в 06:00 по серверу, а не в полночь на компьютере."""

from datetime import UTC, datetime, timedelta

import pytest

from petitka.clock import GameClock


def at(server, *moment):
    return GameClock(server, datetime(*moment, tzinfo=UTC))


@pytest.mark.parametrize(
    ("server", "before", "after"),
    [
        ("europe", (2026, 12, 31, 4, 59), (2026, 12, 31, 5, 0)),
        ("america", (2026, 12, 31, 10, 59), (2026, 12, 31, 11, 0)),
        ("asia", (2026, 12, 30, 21, 59), (2026, 12, 30, 22, 0)),
    ],
)
def test_day_changes_at_six_server_time(server, before, after):
    assert at(server, *before).game_day.isoformat() == "2026-12-30"
    assert at(server, *after).game_day.isoformat() == "2026-12-31"


def test_next_reset_is_always_ahead():
    clock = at("europe", 2026, 12, 31, 5, 0)
    assert clock.next_reset == datetime(2027, 1, 1, 5, 0, tzinfo=UTC)


def test_market_changes_at_noon_and_at_eight():
    assert at("europe", 2026, 12, 30, 10, 0).next_market.hour == 11
    assert at("europe", 2026, 12, 30, 11, 0).next_market.hour == 19
    assert at("europe", 2026, 12, 30, 20, 0).next_market == datetime(2026, 12, 31, 11, 0, tzinfo=UTC)


def test_day_creatures_leave_at_six_in_the_evening():
    assert at("europe", 2026, 12, 30, 16, 59).is_day
    assert not at("europe", 2026, 12, 30, 17, 0).is_day


def test_season_comes_from_the_catalogue(app):
    assert app.clock().season == "winter"


def test_seasons_follow_each_other_without_a_gap(app):
    clock = app.clock()
    end = datetime.fromisoformat(clock.season_ends).replace(tzinfo=clock.zone)
    moments = [end, end + timedelta(milliseconds=500), end + timedelta(seconds=1)]
    assert [GameClock("europe", moment.astimezone(UTC), clock.seasons).season for moment in moments] == [
        "winter",
        "winter",
        "spring",
    ]
