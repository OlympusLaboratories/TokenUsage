ALERT_PERCENT = 90
RESET_SHIFT_SECONDS = 10 * 60


def due(provider, checks, now):
    usage = checks["usage"]
    if "failure" in usage:
        return
    for limit in usage["limits"]:
        window = str(limit["window_minutes"])
        resets_at = limit.get("resets_at")
        ends_at = resets_at or now + limit["window_minutes"] * 60
        alerted_until = checks["alerted"].get(window, 0) + RESET_SHIFT_SECONDS
        if (
            limit["percent"] >= ALERT_PERCENT
            and ends_at > now
            and (resets_at or now) > alerted_until
        ):
            yield window, ends_at, {"provider": provider} | limit
