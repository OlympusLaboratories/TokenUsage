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
    return limit["resets_at"] - WINDOW_MINUTES * 60


def add(history, usage):
    limit = week(usage)
    if not limit:
        return history
    start = start_of(limit)
    if history and abs(start - history["start"]) > RESET_SHIFT_SECONDS:
        if abs(start - history.get("next_start", 0)) > RESET_SHIFT_SECONDS:
            return history | {"next_start": start}
        history = None
    start, percents = (history["start"], history["percents"]) if history else (start, [])
    age = usage["read_at"] - start
    if 0 <= age <= WINDOW_MINUTES * 60:
        point = round(age / (STEP_MINUTES * 60))
        percents = percents + [None] * (point + 1 - len(percents))
        percents[point] = max(percents[point] or 0, min(round(limit["percent"], 1), 100))
    return {"start": start, "percents": percents}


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
    if not history or not limit:
        return usage
    if abs(start_of(limit) - history["start"]) > STEP_MINUTES * 60:
        return usage
    fields = {
        "start": history["start"],
        "step_minutes": STEP_MINUTES,
        "percents": [
            each if each is None or each % 1 else int(each) for each in history["percents"]
        ],
    }
    if five_hour := five_hour_fields(history["start"], windows):
        fields["five_hour"] = five_hour
    limits = [each | {"history": fields} if each is limit else each for each in usage["limits"]]
    return usage | {"limits": limits}
