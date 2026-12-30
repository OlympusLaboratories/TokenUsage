from itertools import pairwise

from tokenusage.history import readings_of, start_of

DAY = 24 * 60 * 60
RECENT_PART = 7


def point_at(time, readings):
    for (earlier, percent), (later, next_percent) in pairwise(readings):
        if earlier <= time < later:
            passed = (time - earlier) / (later - earlier)
            return time, percent + (next_percent - percent) * passed
    return readings[0]


def pace_fields(rise, seconds, reading, resets_at):
    read_at, percent = reading
    per_second = rise / seconds
    fields = {
        "percent_per_day": round(per_second * DAY, 1),
        "percent_at_reset": round(percent + per_second * (resets_at - read_at), 1),
    }
    runs_out_at = resets_at
    if percent >= 100:
        runs_out_at = read_at
    elif per_second > 0:
        runs_out_at = read_at + (100 - percent) / per_second
    return fields | ({"runs_out_at": round(runs_out_at)} if runs_out_at < resets_at else {})


def pace(limit, window, now):
    readings = readings_of(limit, window)
    if not readings:
        return None
    if len(readings) > 1 and readings[-1][1] < readings[-2][1]:
        readings = readings[:-1]
    read_at, percent = readings[-1]
    start, resets_at = start_of(limit), limit["resets_at"]
    if max(now, read_at) >= resets_at:
        return None
    fields = {}
    since, percent_then = point_at(read_at - (resets_at - start) / RECENT_PART, readings)
    if percent > 0 and since < read_at:
        covered = read_at - since
        recent = pace_fields(percent - percent_then, covered, readings[-1], resets_at)
        fields["recent"] = recent | {"covers_minutes": round(covered / 60)}
    if percent > 0 and start < read_at:
        fields["average"] = pace_fields(percent, read_at - start, readings[-1], resets_at)
    even = max(100 - percent, 0) / (resets_at - read_at) * DAY
    return fields | {"even": {"percent_per_day": round(even, 1)}}


def with_paces(usage, windows, window_lengths, now):
    if "limits" not in usage:
        return usage
    limits = []
    for limit in usage["limits"]:
        name = str(limit["window_minutes"])
        window = windows.get(name)
        if limit["percent"] == 0 and "resets_at" in limit and not readings_of(limit, window):
            window = {"start": start_of(limit), "readings": [[usage["read_at"], 0]]}
        fields = pace(limit, window, now) if name in window_lengths else None
        limits.append(limit | {"pace": fields} if fields else limit)
    return usage | {"limits": limits}
