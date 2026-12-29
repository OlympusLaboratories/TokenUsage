import json
import os
import re
import signal
import subprocess
import time
import urllib.error
import urllib.request
from contextlib import suppress
from dataclasses import asdict, replace
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from math import ceil
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote

from tokenusage.reading import Amount, Credits, Failure, Limit, Reading

API = "https://api.anthropic.com/api/oauth"
PLANS = {
    "free": "Free",
    "pro": "Pro",
    "max": "Max",
    "team": "Team",
    "enterprise": "Enterprise",
}
WINDOW_MINUTES = {"session": 5 * 60, "weekly_all": 7 * 24 * 60}
ANSWER_SECONDS = 20
RENEWAL_SECONDS = 120
LONGEST_RETRY_AFTER_SECONDS = 24 * 60 * 60


class ReadError(Exception):
    def __init__(self, *failure):
        self.failure = Failure(*failure)


class Login(NamedTuple):
    token: str
    ends_at: float

    def ended(self):
        return self.ends_at <= time.time()


def credentials():
    text = Path(os.environ["CLAUDE_CONFIG_DIR"], ".credentials.json").read_text()
    return json.loads(text)["claudeAiOauth"]


def stored_login():
    try:
        login = credentials()
        return Login(login["accessToken"], login["expiresAt"] / 1000)
    except OSError, LookupError, TypeError, ValueError:
        raise ReadError("login", "No Claude login was found") from None


def sign_in_ends_at():
    try:
        return credentials()["refreshTokenExpiresAt"] / 1000
    except OSError, LookupError, TypeError, ValueError:
        return None


def plan():
    try:
        login = credentials()
        name = PLANS[login["subscriptionType"]]
    except OSError, LookupError, TypeError, ValueError:
        return None
    size = re.search(r"_(5x|20x)$", str(login.get("rateLimitTier")))
    return f"{name} {size[1]}" if size else name


def renewed_login():
    login = stored_login()
    if not login.ended():
        return login
    with suppress(OSError, subprocess.SubprocessError):
        subprocess.run(
            ["claude", "doctor"],
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=RENEWAL_SECONDS,
        )
    return stored_login()


def seconds_until(date):
    moment = parsedate_to_datetime(date)
    left = moment.replace(tzinfo=moment.tzinfo or UTC) - datetime.now(UTC)
    return max(ceil(left.total_seconds()), 0)


def retry_after_seconds(value):
    try:
        seconds = int(value) if value.isdecimal() else seconds_until(value)
    except ValueError:
        return None
    return seconds if seconds <= LONGEST_RETRY_AFTER_SECONDS else None


def http_failure(error, login):
    if error.code in (401, 403):
        if login.ended():
            return "login", "The Claude login ended and was not renewed"
        return "login", "Claude refused the login"
    wait = retry_after_seconds(error.headers.get("Retry-After", ""))
    if error.code == 429:
        return "rate_limited", "Claude limits how often usage can be read", wait
    return "unavailable", f"Claude answered HTTP {error.code}", wait


def parsed(parse, body):
    try:
        return parse(body)
    except ArithmeticError, AttributeError, LookupError, TypeError, ValueError:
        raise ReadError("unavailable", "Claude sent an answer that cannot be read") from None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def give_up(*_):
    raise ReadError("unavailable", "Claude did not answer")


def ask(path, login, parse):
    headers = {"Authorization": f"Bearer {login.token}", "anthropic-beta": "oauth-2025-04-20"}
    request = urllib.request.Request(f"{API}/{path}", headers=headers)
    signal.signal(signal.SIGALRM, give_up)
    signal.alarm(ANSWER_SECONDS)
    try:
        opener = urllib.request.build_opener(NoRedirect)
        with opener.open(request, timeout=ANSWER_SECONDS) as answer:
            body = answer.read()
    except urllib.error.HTTPError as error:
        with error:
            raise ReadError(*http_failure(error, login)) from None
    except OSError, HTTPException, ValueError:
        raise ReadError("unavailable", "Claude did not answer") from None
    finally:
        signal.alarm(0)
    return parsed(parse, parsed(json.loads, body))


def amount(minor, exponent, currency):
    return Amount(Decimal(minor).scaleb(-exponent), currency)


def money(entry):
    return entry and amount(entry["amount_minor"], entry["exponent"], entry["currency"])


def parse_usage(body):
    limits = tuple(
        Limit(
            WINDOW_MINUTES[limit["kind"]],
            float(limit["percent"]),
            limit["resets_at"] and datetime.fromisoformat(limit["resets_at"]),
        )
        for limit in body["limits"]
        if limit["kind"] in WINDOW_MINUTES
    )
    if not limits:
        raise LookupError
    spend = body.get("spend") or {}
    return limits, spend if spend.get("enabled") else None


def parse_spend(spend):
    return Credits(spent=money(spend["used"]), cap=money(spend["limit"]))


def parse_organization(body):
    return quote(body["organization"]["uuid"], safe="")


def parse_balance(body):
    left, currency = body["amount"], body["currency"]
    exponent = (body["balance"]["credits"] or body["balance"]["money"])["exponent"]
    granted = [
        tranche["granted_amount_minor_units"]
        for tranche in body["tranches"]
        if tranche["remaining_amount_minor_units"]
    ]
    total = None if None in granted else sum(granted)
    return {
        "left": amount(left, exponent, currency),
        "total": amount(total, exponent, currency) if total and total >= left else None,
    }


def read_credits(spend, login):
    credits = Credits()
    try:
        credits = parsed(parse_spend, spend)
        organization = ask("profile", login, parse_organization)
        path = f"organizations/{organization}/prepaid/credits"
        return replace(credits, **ask(path, login, parse_balance))
    except ReadError as error:
        return replace(credits, failure=error.failure)


def read():
    try:
        login = renewed_login()
        limits, spend = ask("usage", login, parse_usage)
    except ReadError as error:
        return Reading("claude", datetime.now(UTC), failure=error.failure)
    read_at = datetime.now(UTC)
    credits = spend and read_credits(spend, login)
    return Reading("claude", read_at, limits, credits, plan=plan())


if __name__ == "__main__":
    print(json.dumps(asdict(read()), default=str, indent=2))
