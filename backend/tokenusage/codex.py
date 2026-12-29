import asyncio
import json
import re
from asyncio.subprocess import DEVNULL, PIPE
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal

from tokenusage.reading import Amount, Credits, Failure, Limit, Reading

PROGRAM = ("codex", "app-server", "--disable", "plugins")
REQUESTS = (
    {
        "id": 1,
        "method": "initialize",
        "params": {"clientInfo": {"name": "tokenusage", "version": "1"}},
    },
    {"method": "initialized"},
    {
        "id": 2,
        "method": "account/rateLimits/read",
        "params": {"excludeResetCreditDetails": True},
    },
)
WINDOW_MINUTES = (5 * 60, 7 * 24 * 60)
PLANS = {
    "free": "Free",
    "go": "Go",
    "plus": "Plus",
    "pro": "Pro 200",
    "prolite": "Pro 100",
    "promax": "Pro 500",
    "team": "Business",
    "self_serve_business_usage_based": "Business",
    "self_serve_business_prolite": "Business Premium",
    "business": "Enterprise",
    "enterprise": "Enterprise",
    "edu": "Edu",
}
UNITS = {"credit": "credits", "usd": "USD"}
INVALID_REQUEST = -32600
ANSWER_SECONDS = 60
STOP_SECONDS = 60
LONGEST_LINE = 4 * 1024 * 1024
UNREADABLE = (ArithmeticError, AttributeError, LookupError, TypeError, ValueError)
UNREADABLE_FAILURE = Failure("unavailable", "Codex sent an answer that cannot be read")


async def answer(process):
    process.stdin.writelines(json.dumps(request).encode() + b"\n" for request in REQUESTS)
    async for line in process.stdout:
        message = json.loads(line)
        if message.get("id") == 2 and "method" not in message:
            return message
    raise EOFError


async def stop(process):
    try:
        async with asyncio.timeout(STOP_SECONDS):
            await process.communicate()
    except TimeoutError:
        process.kill()
        await process.wait()


async def ask():
    process = await asyncio.create_subprocess_exec(
        *PROGRAM, stdin=PIPE, stdout=PIPE, stderr=DEVNULL, limit=LONGEST_LINE
    )
    try:
        async with asyncio.timeout(ANSWER_SECONDS):
            return await answer(process), datetime.now(UTC)
    finally:
        await stop(process)


def parse_failure(error):
    if error["code"] == INVALID_REQUEST and "authentication required" in error["message"]:
        return Failure("login", "No ChatGPT login for Codex was found")
    status = re.search(r" failed: (\d{3}) ", error["message"])
    if not status:
        return Failure("unavailable", "Codex could not read the usage")
    if status[1] == "401":
        return Failure("login", "Codex refused the login")
    if status[1] == "429":
        return Failure("rate_limited", "Codex limits how often usage can be read")
    return Failure("unavailable", f"Codex answered HTTP {status[1]}")


def parse_limits(snapshot):
    windows = [window for window in (snapshot["primary"], snapshot["secondary"]) if window]
    limits = tuple(
        Limit(
            window["windowDurationMins"],
            float(window["usedPercent"]),
            datetime.fromtimestamp(window["resetsAt"], UTC) if window["resetsAt"] else None,
        )
        for window in windows
        if window["windowDurationMins"] in WINDOW_MINUTES
    )
    if not limits:
        raise LookupError
    return limits


def amount(text, unit):
    value = Decimal(text)
    if not value.is_finite():
        raise ValueError
    return Amount(value, unit)


def parse_credits(snapshot):
    credits = snapshot["credits"] or {"hasCredits": False, "unlimited": False}
    spending = snapshot["individualLimit"]
    if not (credits["hasCredits"] or credits["unlimited"] or spending):
        return None
    left = spent = cap = None
    if credits["hasCredits"] and not credits["unlimited"] and credits["balance"]:
        left = amount(credits["balance"], "credits")
    if spending:
        unit = UNITS[spending["unit"]]
        spent = amount(spending["used"], unit)
        cap = None if spending["limit"] == "unlimited" else amount(spending["limit"], unit)
    return Credits(spent=spent, cap=cap, left=left, unlimited=credits["unlimited"])


def read_credits(snapshot):
    try:
        return parse_credits(snapshot)
    except UNREADABLE:
        return Credits(failure=UNREADABLE_FAILURE)


def read():
    read_at, limits, credits, failure, plan = None, (), None, None, None
    try:
        message, read_at = asyncio.run(ask())
        if "error" in message:
            failure = parse_failure(message["error"])
        else:
            snapshot = message["result"]["rateLimits"]
            limits, credits = parse_limits(snapshot), read_credits(snapshot)
            plan = PLANS.get(str(snapshot.get("planType")))
    except OSError, EOFError:
        failure = Failure("unavailable", "Codex did not answer")
    except UNREADABLE:
        failure = UNREADABLE_FAILURE
    return Reading("codex", read_at or datetime.now(UTC), limits, credits, failure, plan)


if __name__ == "__main__":
    print(json.dumps(asdict(read()), default=str, indent=2))
