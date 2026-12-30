import pytest

from tokenusage.pace import pace, with_paces

MINUTE = 60
HOUR = 60 * MINUTE
DAY = 24 * HOUR
WEEK = 7 * DAY
START = 1_798_171_200
NOW = START + 2 * DAY


def week(percent=30.0, start=START):
    return {"window_minutes": 10080, "percent": percent, "resets_at": start + WEEK}


def window(*readings, start=START):
    return {"start": start, "readings": [[time, percent] for time, percent in readings]}


def test_the_paces_of_a_7_day_window():
    fields = pace(week(), window((START + DAY, 20.0), (NOW, 30.0)), NOW)
    assert fields == {
        "recent": {"percent_per_day": 10.0, "covers_minutes": 1440, "percent_at_reset": 80.0},
        "average": {
            "percent_per_day": 15.0,
            "percent_at_reset": 105.0,
            "runs_out_at": NOW + 112 * HOUR,
        },
        "even": {"percent_per_day": 14.0},
    }


def test_the_recent_pace_of_a_5_hour_limit_covers_43_minutes():
    now = START + 2 * HOUR
    limit = {"window_minutes": 300, "percent": 40.0, "resets_at": START + 5 * HOUR}
    readings = [(now - 60 * MINUTE, 10.0), (now - 30 * MINUTE, 25.0), (now, 40.0)]
    recent = pace(limit, window(*readings), now)["recent"]
    assert recent == {
        "percent_per_day": 720.0,
        "covers_minutes": 43,
        "percent_at_reset": 130.0,
        "runs_out_at": now + 2 * HOUR,
    }


def test_the_percent_24_hours_ago_lies_between_the_two_readings_around_it():
    readings = [(NOW - 30 * HOUR, 10.0), (NOW - 18 * HOUR, 20.0), (NOW, 30.0)]
    recent = pace(week(), window(*readings), NOW)["recent"]
    assert (recent["percent_per_day"], recent["covers_minutes"]) == (15.0, 1440)


def test_too_few_readings_give_a_shorter_recent_pace_or_none():
    recent = pace(week(), window((NOW - 6 * HOUR, 28.0), (NOW, 30.0)), NOW)["recent"]
    assert (recent["percent_per_day"], recent["covers_minutes"]) == (8.0, 360)
    assert pace(week(), window((NOW, 30.0)), NOW).keys() == {"average", "even"}


def test_no_rise_is_a_recent_pace_of_0_that_never_runs_out():
    recent = pace(week(), window((START, 30.0), (NOW, 30.0)), NOW)["recent"]
    assert recent == {"percent_per_day": 0.0, "covers_minutes": 1440, "percent_at_reset": 30.0}


def test_a_fall_that_is_not_confirmed_changes_no_pace():
    before = window((START + DAY, 20.0), (NOW, 30.0))
    fallen = window((START + DAY, 20.0), (NOW, 30.0), (NOW + 5 * MINUTE, 0.0))
    assert pace(week(0.0), fallen, NOW + 5 * MINUTE) == pace(week(), before, NOW)


def test_an_unused_window_has_only_the_even_pace():
    unused = window((START, 0.0), (NOW, 0.0))
    assert pace(week(0.0), unused, NOW) == {"even": {"percent_per_day": 20.0}}


@pytest.mark.parametrize(("before", "percent"), [(90.0, 100.0), (90.0, 104.2), (100.0, 100.0)])
def test_a_full_limit_has_run_out_and_has_nothing_left(before, percent):
    fields = pace(week(percent), window((START + DAY, before), (NOW, percent)), NOW)
    assert fields["recent"]["runs_out_at"] == fields["average"]["runs_out_at"] == NOW
    assert fields["even"] == {"percent_per_day": 0.0}


def test_a_failed_check_keeps_the_paces_until_the_reset():
    readings = window((START + DAY, 20.0), (NOW, 30.0))
    assert pace(week(), readings, START + WEEK - 1) == pace(week(), readings, NOW)
    assert pace(week(), readings, START + WEEK) is None


def test_no_pace_without_a_reset_time_or_readings_of_the_same_window():
    readings = window((START + DAY, 20.0), (NOW, 30.0))
    assert pace({"window_minutes": 10080, "percent": 30.0}, readings, NOW) is None
    assert pace(week(), None, NOW) is None
    assert pace(week(start=START + 2 * HOUR), readings, NOW)
    assert pace(week(start=START + 2 * HOUR + 1), readings, NOW) is None


def test_a_clock_that_went_back_gives_only_the_even_pace():
    readings = window((NOW, 20.0), (START - HOUR, 30.0))
    assert pace(week(), readings, START - HOUR).keys() == {"even"}


def test_only_the_named_windows_get_a_pace():
    usage = {"limits": [{"window_minutes": 300, "percent": 5.0}, week()]}
    windows = {"10080": window((NOW, 30.0))}
    assert with_paces(usage, windows, (), NOW) == usage
    session, seven_day = with_paces(usage, windows, ("10080", "300"), NOW)["limits"]
    assert "pace" not in session
    assert seven_day["pace"].keys() == {"average", "even"}
    failed = {"failure": {"kind": "login", "reason": "Codex refused the login"}}
    assert with_paces(failed, windows, ("10080",), NOW) == failed
