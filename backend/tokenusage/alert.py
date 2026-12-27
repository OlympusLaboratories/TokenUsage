ALERT_PERCENT = 90
RESET_SHIFT_SECONDS = 10 * 60


def due(provider, checks, clock):
    usage = checks["usage"]
    if "failure" in usage:
        return
    for limit in usage["limits"]:
        now = int(clock())
        window = str(limit["window_minutes"])
        resets_at = limit.get("resets_at")
        ends_at = resets_at or now + limit["window_minutes"] * 60
        quiet_until = resets_at + RESET_SHIFT_SECONDS if resets_at else ends_at
        if (
            limit["percent"] >= ALERT_PERCENT
            and ends_at > now
            and (resets_at or now) > checks["alerted"].get(window, 0)
        ):
            yield window, quiet_until, ends_at - now, {"provider": provider} | limit
