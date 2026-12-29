from tokenusage.alert import RESET_SHIFT_SECONDS

WINDOW_MINUTES = 7 * 24 * 60
STEP_MINUTES = 2 * 60


def week(usage):
    limits = usage.get("limits", [])
    first = next((limit for limit in limits if limit["window_minutes"] == WINDOW_MINUTES), {})
    return first if "resets_at" in first else None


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


def with_history(usage, history):
    limit = week(usage)
    if not history or not limit:
        return usage
    if abs(start_of(limit) - history["start"]) > STEP_MINUTES * 60:
        return usage
    fields = {
        "start": history["start"],
        "step_minutes": STEP_MINUTES,
        "percents": history["percents"],
    }
    limits = [each | {"history": fields} if each is limit else each for each in usage["limits"]]
    return usage | {"limits": limits}
