import pytest

from tokenusage.history import add, add_five_hour, add_readings, with_history

MINUTE = 60
HOUR = 60 * MINUTE
WEEK = 7 * 24 * HOUR
START = 1_798_171_200


def usage(read_at, percent, start=START, **limit):
    week = {"window_minutes": 10080, "percent": percent, "resets_at": start + WEEK} | limit
    return {"read_at": read_at, "limits": [{"window_minutes": 300, "percent": 99.0}, week]}


def after(*usages, history=None):
    for each in usages:
        history = add(history, each)
    return history


def test_each_point_keeps_the_highest_percent_near_it():
    readings = [
        usage(START + 5 * MINUTE, 0.0),
        usage(START + 59 * MINUTE, 1.04),
        usage(START + 61 * MINUTE, 1.5),
        usage(START + 2 * HOUR, 7.0),
        usage(START + 2 * HOUR + 5 * MINUTE, 0.0),
        usage(START + 2 * HOUR + 10 * MINUTE, 7.0),
        usage(START + 2 * HOUR + 15 * MINUTE, 0.0),
    ]
    assert after(*readings) == {"start": START, "percents": [1.0, 7.0]}


def test_a_percent_that_is_no_number_never_stays_in_the_history():
    readings = [usage(START, float("nan")), usage(START + 2 * HOUR, float("inf"))]
    assert after(*readings)["percents"] == [0, 100]


def test_a_gap_and_the_time_before_the_first_reading_have_no_percent():
    readings = [usage(START + 4 * HOUR, 3.0), usage(START + 10 * HOUR, 5.0)]
    assert after(*readings)["percents"] == [None, None, 3.0, None, None, 5.0]


def test_a_reset_time_that_shifts_by_minutes_keeps_the_history():
    readings = [usage(START + HOUR * 2, 3.0), usage(START + HOUR * 4, 4.0, START + 10 * MINUTE)]
    assert after(*readings) == {"start": START, "percents": [None, 3.0, 4.0]}


def test_one_reading_with_another_reset_time_changes_nothing():
    now = START + 2 * HOUR
    before = after(usage(now, 7.0))
    wrong = after(usage(now + 5 * MINUTE, 0.0, now), history=before)
    assert with_history(usage(now, 0.0), wrong) == with_history(usage(now, 0.0), before)
    assert after(usage(now + 10 * MINUTE, 7.0), history=wrong) == before


def test_a_second_reading_with_the_new_reset_time_starts_a_new_history():
    new = START + WEEK
    readings = [usage(new - HOUR, 80.0), usage(new + 5 * MINUTE, 0.0, new)]
    assert after(*readings)["start"] == START
    readings.append(usage(new + 10 * MINUTE, 1.0, new))
    assert after(*readings) == {"start": new, "percents": [1.0]}


def test_an_unused_window_that_moves_with_the_clock_stays_at_its_start():
    times = [START + minutes * MINUTE for minutes in range(0, 24 * 60, 5)]
    history = after(*(usage(time, 0.0, time) for time in times))
    assert history["percents"] == [0]
    assert times[-1] - history["start"] <= 20 * MINUTE


def test_a_reading_without_a_reset_time_or_without_the_limit_adds_nothing():
    history = after(usage(START, 3.0))
    without = {"read_at": START, "limits": [{"window_minutes": 10080, "percent": 9.0}]}
    assert add(history, without) == history
    assert add(history, {"read_at": START, "limits": []}) == history
    assert with_history(without, history) == without


def test_a_reading_outside_the_window_adds_nothing():
    history = after(usage(START, 3.0), usage(START + WEEK, 4.0))
    assert (history["percents"][0], history["percents"][-1]) == (3.0, 4.0)
    assert add(history, usage(START - 1, 9.0)) == history
    assert add(history, usage(START + WEEK + 1, 9.0)) == history


def test_an_earlier_history_is_never_changed():
    first = after(usage(START, 3.0))
    after(usage(START + 5 * MINUTE, 4.0), usage(START + 4 * HOUR, 5.0), history=first)
    assert first == {"start": START, "percents": [3.0]}


def test_a_whole_percent_is_sent_without_a_fraction():
    history = {"start": START, "percents": [100.0, None, 0, 1.5]}
    _, week = with_history(usage(START, 3.0), history)["limits"]
    assert str(week["history"]["percents"]) == "[100, None, 0, 1.5]"


def test_only_the_7_day_limit_gets_the_history():
    history = after(usage(START, 3.0))
    session, week = with_history(usage(START, 3.0), history)["limits"]
    assert "history" not in session
    assert week["history"] == {"start": START, "step_minutes": 120, "percents": [3.0]}


def test_only_the_first_of_two_7_day_limits_gets_the_history():
    both = usage(START, 3.0)
    both["limits"].append(both["limits"][1] | {"percent": 9.0})
    _, first, second = with_history(both, after(both))["limits"]
    assert first["history"]["percents"] == [3.0]
    assert "history" not in second


def test_a_new_window_gets_no_history_of_the_old_one():
    new = START + WEEK
    reset = usage(new + 5 * MINUTE, 0.0, new)
    history = after(usage(new - HOUR, 80.0), reset)
    assert with_history(reset, history) == reset
    shifted = usage(new - HOUR, 80.0, START + 2 * HOUR)
    assert "history" in with_history(shifted, history)["limits"][1]
    too_far = usage(new - HOUR, 80.0, START + 2 * HOUR + 1)
    assert with_history(too_far, history) == too_far


def test_a_reset_time_that_creeps_with_the_clock_keeps_the_history():
    history = None
    for time in range(START, START + 24 * HOUR, 5 * MINUTE):
        reading = usage(time, 0.0, time)
        history = add(history, reading)
        assert with_history(reading, history)["limits"][1]["history"]["percents"] == [0]


def test_a_provider_without_numbers_has_no_history():
    failed = {"failure": {"kind": "login", "reason": "Codex refused the login"}}
    assert with_history(failed, None) == failed
    assert with_history(failed, after(usage(START, 3.0))) == failed


def session(read_at, percent, start=START):
    five_hour = {"window_minutes": 300, "percent": percent, "resets_at": start + 5 * HOUR}
    return {"read_at": read_at, "limits": [five_hour]}


def windows_after(*usages, windows=()):
    windows = list(windows)
    for each in usages:
        windows = add_five_hour(windows, each)
    return windows


def test_each_hour_of_a_5_hour_window_keeps_its_highest_percent():
    readings = [
        session(START, 0.4),
        session(START + 5 * MINUTE, 3.0),
        session(START + 59 * MINUTE, 20.4),
        session(START + HOUR, 21.0),
        session(START + 4 * HOUR, 90.0),
        session(START + 5 * HOUR - 1, 97.6),
        session(START + 5 * HOUR + 5 * MINUTE, 97.0),
    ]
    assert windows_after(*readings) == [[START, [20, 21, 0, 0, 98]]]


def test_a_reset_starts_a_new_window_also_within_the_same_hour():
    new = START + 5 * HOUR + 20 * MINUTE
    readings = [session(new - 25 * MINUTE, 90.0), session(new + 5 * MINUTE, 3.0, new)]
    assert windows_after(*readings) == [[START, [0, 0, 0, 0, 90]], [new, [3]]]


@pytest.mark.parametrize("percent", [0.0, 0.5, -5.0, float("nan")])
@pytest.mark.parametrize("start", [START, START + 3 * HOUR])
def test_a_reading_without_5_hour_use_adds_nothing(percent, start):
    before = windows_after(session(START, 40.0))
    assert add_five_hour(before, session(START + 3 * HOUR, percent, start)) == before


def test_a_5_hour_limit_without_a_reset_time_or_a_missing_one_adds_nothing():
    before = windows_after(session(START, 40.0))
    timeless = {"read_at": START, "limits": [{"window_minutes": 300, "percent": 41.0}]}
    assert add_five_hour(before, timeless) == before
    absent = {"read_at": START, "limits": usage(START, 3.0)["limits"][1:]}
    assert add_five_hour(before, absent) == before
    assert add_five_hour([], absent) == []


def test_an_infinite_percent_counts_as_100():
    assert windows_after(session(START, float("inf"))) == [[START, [100]]]


def test_a_5_hour_reset_time_that_shifts_by_minutes_keeps_the_window():
    readings = [
        session(START + HOUR, 10.0),
        session(START + 2 * HOUR, 20.0, START + 10 * MINUTE),
        session(START + 3 * HOUR, 30.0, START - 10 * MINUTE),
    ]
    assert windows_after(*readings) == [[START, [0, 10, 20, 30]]]


def test_only_the_newest_35_windows_are_kept():
    starts = [START + number * 5 * HOUR for number in range(40)]
    windows = windows_after(*(session(start, 5.0, start) for start in starts))
    assert [start for start, _ in windows] == starts[5:]


def test_an_earlier_list_of_windows_is_never_changed():
    first = windows_after(session(START, 3.0))
    windows_after(session(START, 9.0), session(START + HOUR, 10.0), windows=first)
    assert first == [[START, [3]]]


def test_the_history_has_the_5_hour_windows_that_overlap_the_week():
    windows = [
        [START - 5 * HOUR, [9]],
        [START - 5 * HOUR + 1, [8]],
        [START + 90, [7, 0, 6]],
        [START + WEEK - MINUTE, [5]],
        [START + WEEK, [4]],
    ]
    history = after(usage(START, 3.0))
    _, week = with_history(usage(START, 3.0), history, windows)["limits"]
    assert week["history"] == {
        "start": START,
        "step_minutes": 120,
        "percents": [3.0],
        "five_hour": [[-300, 8], [1, 7, 0, 6], [10079, 5]],
    }
    _, without = with_history(usage(START, 3.0), history, windows[:1])["limits"]
    assert "five_hour" not in without["history"]


def readings_after(*usages, windows=None):
    windows = windows or {}
    for each in usages:
        windows = add_readings(windows, each)
    return windows


def every_5_minutes(*percents, start=START):
    return [usage(start + n * 5 * MINUTE, percent, start) for n, percent in enumerate(percents)]


def percents_of(windows):
    return [percent for _, percent in windows["10080"]["readings"]]


def test_the_readings_of_both_limits_are_kept_with_their_times():
    both = usage(START + HOUR, 7.5)
    both["limits"][0]["resets_at"] = START + 4 * HOUR
    assert readings_after(both) == {
        "300": {"start": START - HOUR, "readings": [[START + HOUR, 99.0]]},
        "10080": {"start": START, "readings": [[START + HOUR, 7.5]]},
    }


def test_a_reading_between_two_equal_ones_is_not_kept():
    windows = readings_after(*every_5_minutes(5.0, 5.0, 5.0, 5.0, 6.0, 6.0))
    assert windows["10080"]["readings"] == [
        [START, 5.0],
        [START + 15 * MINUTE, 5.0],
        [START + 20 * MINUTE, 6.0],
        [START + 25 * MINUTE, 6.0],
    ]
    week = [usage(time, 0.0) for time in range(START, START + WEEK, 5 * MINUTE)]
    assert len(readings_after(*week)["10080"]["readings"]) == 2


@pytest.mark.parametrize(
    ("read", "kept"),
    [
        ([7.0, 0.0], [7.0, 0.0]),
        ([7.0, 0.0, 7.0], [7.0, 7.0]),
        ([7.0, 0.0, 8.0], [7.0, 8.0]),
        ([7.0, 0.0, 7.0, 0.0, 7.0], [7.0, 7.0, 7.0]),
        ([5.0, 7.0, 0.0, 0.0], [0.0, 0.0]),
        ([5.0, 7.0, 0.0, 3.0], [0.0, 3.0]),
        ([7.0, 5.0, 3.0], [5.0, 3.0]),
        ([7.0, 5.0, 3.0, 5.0], [5.0, 5.0]),
    ],
)
def test_a_fall_counts_only_when_the_next_reading_confirms_it(read, kept):
    assert percents_of(readings_after(*every_5_minutes(*read))) == kept


def test_the_readings_start_again_only_at_a_confirmed_reset():
    before = readings_after(usage(START, 7.0))
    wrong = readings_after(usage(START + 5 * MINUTE, 0.0, START + 5 * HOUR), windows=before)
    assert percents_of(wrong) == [7.0]
    back = readings_after(usage(START + 10 * MINUTE, 7.0), windows=wrong)
    assert back["10080"].keys() == {"start", "readings"}
    new = START + WEEK
    reset = readings_after(*every_5_minutes(0.0, 1.0, 2.0, start=new), windows=before)
    assert reset["10080"] == {
        "start": new,
        "readings": [[new + 5 * MINUTE, 1.0], [new + 10 * MINUTE, 2.0]],
    }


def test_a_clock_that_went_back_removes_the_readings_that_are_not_earlier():
    windows = readings_after(*every_5_minutes(10.0, 20.0, 30.0), usage(START + 5 * MINUTE, 25.0))
    assert windows["10080"]["readings"] == [[START, 10.0], [START + 5 * MINUTE, 25.0]]


def test_readings_without_a_reset_time_are_not_kept():
    before = readings_after(usage(START, 7.0))
    timeless = {"read_at": START, "limits": [{"window_minutes": 10080, "percent": 9.0}]}
    assert readings_after(timeless, {"read_at": START, "limits": []}, windows=before) == before


@pytest.mark.parametrize("percent", [float("nan"), float("inf")])
def test_a_percent_that_is_not_finite_is_no_reading(percent):
    assert readings_after(usage(START, percent)) == {}
    before = readings_after(usage(START, 7.0))
    assert readings_after(usage(START + 5 * MINUTE, percent), windows=before) == before


def test_earlier_readings_are_never_changed():
    first = readings_after(*every_5_minutes(3.0, 3.0))
    readings_after(usage(START + HOUR, 3.0), usage(START + 2 * HOUR, 4.0), windows=first)
    assert first["10080"]["readings"] == [[START, 3.0], [START + 5 * MINUTE, 3.0]]
