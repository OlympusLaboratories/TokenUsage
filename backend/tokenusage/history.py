from math import isfinite

from tokenusage.alert import RESET_SHIFT_SECONDS

WINDOW_MINUTES = 7 * 24 * 60
STEP_MINUTES = 2 * 60
FIVE_HOURS = 5 * 60 * 60
MOST_FIVE_HOUR_WINDOWS = 35


def timed_limit(usage, window_minutes):
    limits = usage.get("limits", [])
    first = next((limit for limit in limits if limit["window_minutes"] == window_minutes), {})
    return first if "resets_at" in first else None


def week(usage):
    return timed_limit(usage, WINDOW_MINUTES)


def start_of(limit):
    return limit["resets_at"] - limit["window_minutes"] * 60


def window_at(start, stored):
    if not stored:
        return {"start": start}
    if abs(start - stored["start"]) <= RESET_SHIFT_SECONDS:
        return {name: value for name, value in stored.items() if name != "next_start"}
    if abs(start - stored.get("next_start", 0)) <= RESET_SHIFT_SECONDS:
        return {"start": start}
    return stored | {"next_start": start}


def is_window_of(limit, stored):
    if not stored or "resets_at" not in limit:
        return False
    return abs(start_of(limit) - stored["start"]) <= STEP_MINUTES * 60


def readings_of(limit, window):
    if not is_window_of(limit, window) or "next_start" in window:
        return []
    return window["readings"]


def add(history, usage):
    limit = week(usage)
    if not limit:
        return history
    history = window_at(start_of(limit), history)
    if "next_start" in history:
        return history
    start, percents = history["start"], history.get("percents", [])
    age = usage["read_at"] - start
    if 0 <= age <= WINDOW_MINUTES * 60:
        point = round(age / (STEP_MINUTES * 60))
        percents = percents + [None] * (point + 1 - len(percents))
        percents[point] = max(percents[point] or 0, min(round(limit["percent"], 1), 100))
    return {"start": start, "percents": percents}


def add_reading(window, limit, read_at):
    window = window_at(start_of(limit), window)
    if "next_start" in window:
        return window
    readings = [each for each in window.get("readings", []) if each[0] < read_at]
    percent = limit["percent"]
    if len(readings) > 1:
        (_, before), (_, last) = readings[-2:]
        if last < before and percent < before:
            readings = readings[-1:]
        elif last < before or last == before == percent:
            readings = readings[:-1]
    return window | {"readings": [*readings, [read_at, percent]]}


def add_readings(windows, usage):
    for window_minutes in (FIVE_HOURS // 60, WINDOW_MINUTES):
        limit = timed_limit(usage, window_minutes)
        if limit and isfinite(limit["percent"]):
            name = str(window_minutes)
            windows = windows | {name: add_reading(windows.get(name), limit, usage["read_at"])}
    return windows


def add_five_hour(windows, usage):
    limit = timed_limit(usage, FIVE_HOURS // 60)
    percent = round(max(0, min(limit["percent"], 100))) if limit else 0
    if not percent:
        return windows
    start, percents = limit["resets_at"] - FIVE_HOURS, []
    if windows and abs(start - windows[-1][0]) <= RESET_SHIFT_SECONDS:
        *windows, (start, percents) = windows
    hour = min(max(usage["read_at"] - start, 0) // 3600, 4)
    percents = percents + [0] * (hour + 1 - len(percents))
    percents[hour] = max(percents[hour], percent)
    return [*windows, [start, percents]][-MOST_FIVE_HOUR_WINDOWS:]


def five_hour_fields(week_start, windows):
    return [
        [(start - week_start) // 60, *percents]
        for start, percents in windows
        if -FIVE_HOURS < start - week_start < WINDOW_MINUTES * 60
    ]


def with_history(usage, history, windows=()):
    limit = week(usage)
    if not limit or not is_window_of(limit, history):
        return usage
    fields = {
        "start": history["start"],
        "step_minutes": STEP_MINUTES,
        "percents": [
            each if each is None or each % 1 else int(each) for each in history["percents"]
        ],
    }
    has_five_hour = any(each["window_minutes"] == FIVE_HOURS // 60 for each in usage["limits"])
    if has_five_hour and (five_hour := five_hour_fields(history["start"], windows)):
        fields["five_hour"] = five_hour
    limits = [each | {"history": fields} if each is limit else each for each in usage["limits"]]
    return usage | {"limits": limits}
