import json
import subprocess
import time
import urllib.error
import urllib.request

MINUTE = 60
HOUR = 60 * MINUTE
DAY = 24 * HOUR


def five_hour_windows(percent, resets_at, week_start):
    hours = (int(time.time()) - resets_at) // HOUR + 6
    open_since = (resets_at - 5 * HOUR - week_start) // MINUTE
    windows = [[open_since, *(percent * hour // hours for hour in range(1, hours + 1))]]
    for number, start in enumerate(range(open_since - 300, -300, -300)):
        peak = 100 - number * 17 % 60
        windows.insert(0, [start, *(peak * hour // 5 for hour in range(1, 6))])
    return windows


def history(percent, resets_at, five_hour, five_hour_resets_at):
    points = (int(time.time()) - resets_at) // (2 * HOUR) + 84
    start = resets_at - 7 * DAY
    fields = {
        "start": start,
        "step_minutes": 120,
        "percents": [round(percent * point / points, 1) for point in range(points + 1)],
    }
    if five_hour is not None:
        fields["five_hour"] = five_hour_windows(five_hour, five_hour_resets_at, start)
    return fields


def pace(percent, resets_in):
    days_left = resets_in / DAY
    per_day = percent / (7 - days_left)
    return {
        "recent": {
            "percent_per_day": round(per_day, 1),
            "covers_minutes": 1440,
            "percent_at_reset": round(percent + per_day * days_left, 1),
        },
        "even": {"percent_per_day": round((100 - percent) / days_left, 1)},
    }


def reading(plan, five_hour, seven_day, minutes_ago=0, five_hour_reset=2 * HOUR + 33 * MINUTE):
    now = int(time.time())
    seven_day_reset = now + 3 * DAY + 19 * HOUR + 30 * MINUTE
    limits = [
        {"window_minutes": 300, "percent": five_hour, "resets_at": now + five_hour_reset},
        {
            "window_minutes": 10080,
            "percent": seven_day,
            "resets_at": seven_day_reset,
            "history": history(seven_day, seven_day_reset, five_hour, now + five_hour_reset),
            "pace": pace(seven_day, seven_day_reset - now),
        },
    ]
    return {
        "read_at": now - minutes_ago * MINUTE,
        "plan": plan,
        "limits": [limit for limit in limits if limit["percent"] is not None],
    }


def failure(kind, reason):
    return {
        "failure": {"kind": kind, "reason": reason},
        "next_try_at": int(time.time()) + 4 * MINUTE,
    }


def amount(value, unit="USD"):
    return {"value": value, "unit": unit}


CLAUDE_BALANCE = {"spent": amount("65.06"), "left": amount("34.94")}
CODEX_BALANCE = {"left": amount("1250", "credits")}
CODEX_CAP = {"spent": amount("8000", "credits"), "cap": amount("25000", "credits")}


CASES = (
    (
        "Both providers work",
        lambda: {"claude": reading("Max 5x", 42, 31), "codex": reading("Plus", 8, 63)},
        (
            "Claude Max 5x: 5-hour 42% and 7-day 31%. Codex Plus: 5-hour 8% and 7-day 63%.\n"
            "Below Resets in: 2h 30m for 5-hour and 3d 19h for 7-day.\n"
            "At the bottom: Updated, with the time of now. No text changes every second.\n"
            "Tap the widget. The app shows the same numbers and a graph for each provider.\n"
            "In each graph, a thin line for the 5-hour limit rises and drops to 0% at each reset.\n"
            "The dotted line of Claude ends at 68% on the right side. Below the graph are a recent\n"
            "pace of 10% a day, and 18% a day to use the rest.\n"
            "The dotted line of Codex leaves the graph at 100%, because it leads to 138%. Below the\n"
            "graph are 20% and 10% a day."
        ),
    ),
    (
        "Codex has no 5-hour limit",
        lambda: {"claude": reading("Max 5x", 42, 31), "codex": reading("Plus", None, 63)},
        (
            "Codex has only the 7-day bar. Claude still has two bars.\n"
            "In the app, the Codex graph has no thin line."
        ),
    ),
    (
        "The Codex 5-hour limit is back",
        lambda: {"claude": reading("Max 5x", 42, 31), "codex": reading("Plus", 9, 63)},
        "Four bars again. Codex 5-hour shows 9%.",
    ),
    (
        "Claude is rate limited",
        lambda: {
            "claude": reading("Max 5x", 42, 31, minutes_ago=5)
            | failure("rate_limited", "Too many reads"),
            "codex": reading("Plus", 10, 64),
        },
        (
            "Claude keeps 42% and 31%.\n"
            "Below its name are the words Rate limited, and Next try with a time 4 minutes from now.\n"
            "Codex shows the new numbers 10% and 64%."
        ),
    ),
    (
        "The Codex read failed, and the message has no numbers for it",
        lambda: {
            "claude": reading("Max 5x", 43, 32),
            "codex": failure("login", "Codex refused the login"),
        },
        (
            "Codex keeps 10% and 64%. Below its name is Codex refused the login.\n"
            "Claude shows 43% and 32%, and Rate limited is gone."
        ),
    ),
    (
        "Credits pay for both providers",
        lambda: {
            "claude": reading("Max 5x", 100, 62)
            | {"credits": CLAUDE_BALANCE | {"total": amount("100.00")}},
            "codex": reading("Plus", 12, 100) | {"credits": CODEX_BALANCE},
        },
        (
            "All four bars, and a Credit line below the two bars of each provider.\n"
            "Claude: a bar and 65% ($34.94 left of $100.00).\n"
            "Codex: 1,250 credits left, with no bar."
        ),
    ),
    (
        "Claude has no total, and Codex has a spending cap",
        lambda: {
            "claude": reading("Max 5x", 100, 62) | {"credits": CLAUDE_BALANCE},
            "codex": reading("Plus", 12, 100) | {"credits": CODEX_BALANCE | CODEX_CAP},
        },
        (
            "Claude: $34.94 left, with no bar.\n"
            "Codex: 1,250 credits left, with a bar that is about one third full."
        ),
    ),
    (
        "The Claude balance cannot be read, and both providers fail",
        lambda: {
            "claude": reading("Max 5x", 100, 62, minutes_ago=5)
            | {"credits": {"spent": amount("65.06")}}
            | failure("rate_limited", "Too many reads"),
            "codex": reading("Plus", 12, 100, minutes_ago=5)
            | {"credits": CODEX_BALANCE | CODEX_CAP}
            | failure("login", "Codex refused the login"),
        },
        (
            "Claude: Rate limited below its name, and $65.06 spent with no bar.\n"
            "Codex: Codex refused the login below its name, and the same Credit line as before.\n"
            "No line is cut off. If one is, make the widget larger."
        ),
    ),
    (
        "Both providers are below 100% again",
        lambda: {
            "claude": reading("Max 5x", 42, 62) | {"credits": CLAUDE_BALANCE},
            "codex": reading("Plus", 12, 63) | {"credits": CODEX_BALANCE},
        },
        "Four bars and no Credit line.",
    ),
    (
        "Old readings, in airplane mode",
        lambda: {
            "claude": reading("Max 5x", 95, 33, minutes_ago=11, five_hour_reset=2 * MINUTE),
            "codex": reading("Plus", 11, 65, minutes_ago=11),
        },
        (
            "Claude 5-hour shows 95% and <5m. Now turn on airplane mode.\n"
            "After about 1 minute, both providers show Old, from the time of the reading.\n"
            "After about 2 minutes, Claude 5-hour shows Reset passed.\n"
            "Then turn off airplane mode."
        ),
    ),
)


def access_token():
    command = ["gcloud", "auth", "print-access-token"]
    try:
        return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()
    except FileNotFoundError:
        raise SystemExit("Install the Google Cloud CLI first.") from None
    except subprocess.CalledProcessError:
        raise SystemExit("Run this command first: gcloud auth login") from None


def send(project, push_id, token, data, android):
    message = {"fid": push_id, "data": data, "android": android}
    request = urllib.request.Request(
        f"https://fcm.googleapis.com/v1/projects/{project}/messages:send",
        data=json.dumps({"message": message}).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "x-goog-user-project": project,
        },
    )
    try:
        urllib.request.urlopen(request, timeout=20).close()
    except urllib.error.HTTPError as error:
        raise SystemExit(f"Google refused the message:\n{error.read().decode()}") from None
    except OSError as error:
        raise SystemExit(f"Google did not answer: {error}") from None


def main():
    token = access_token()
    project = input("Firebase project ID: ").strip()
    push_id = input("Push ID from the app: ").strip()
    for number, (title, usage, expected) in enumerate(CASES, 1):
        input(f"\n{number} of {len(CASES)}: {title}. Press Enter to send.")
        data = {"usage": json.dumps(usage(), separators=(",", ":"))}
        send(project, push_id, token, data, {"priority": "normal", "collapse_key": "usage"})
        print(f"Sent. The widget must show this:\n{expected}")


if __name__ == "__main__":
    main()
