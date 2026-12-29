from tokenusage.alert import RESET_SHIFT_SECONDS

WINDOW_MINUTES = 7 * 24 * 60
STEP_MINUTES = 2 * 60


def add(history, usage):
    limits = [limit for limit in usage["limits"] if limit["window_minutes"] == WINDOW_MINUTES]
    if not limits or "resets_at" not in limits[0]:
        return history
    start = limits[0]["resets_at"] - WINDOW_MINUTES * 60
    if history and abs(start - history["start"]) > RESET_SHIFT_SECONDS:
        if abs(start - history.get("next_start", 0)) > RESET_SHIFT_SECONDS:
            return history | {"next_start": start}
        history = None
    start, percents = (history["start"], history["percents"]) if history else (start, [])
    point = round((usage["read_at"] - start) / (STEP_MINUTES * 60))
    if 0 <= point <= WINDOW_MINUTES // STEP_MINUTES:
        percents = percents + [None] * (point + 1 - len(percents))
        percents[point] = max(percents[point] or 0, min(round(limits[0]["percent"], 1), 100))
    return {"start": start, "percents": percents}


def with_history(usage, history):
    if not history or "limits" not in usage:
        return usage
    fields = {
        "start": history["start"],
        "step_minutes": STEP_MINUTES,
        "percents": history["percents"],
    }
    limits = [
        limit | {"history": fields}
        if limit["window_minutes"] == WINDOW_MINUTES and "resets_at" in limit
        else limit
        for limit in usage["limits"]
    ]
    return usage | {"limits": limits}
