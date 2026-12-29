import json
import signal
import time
from collections import Counter
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from tokenusage import claude
from tokenusage.reading import Amount, Credits, Failure, Limit

BALANCE = "/organizations/00000000-0000-0000-0000-000000000000/prepaid/credits"
WEEK = {
    "kind": "weekly_all",
    "group": "weekly",
    "percent": 42,
    "severity": "normal",
    "resets_at": "2026-01-08T00:00:00.123456+00:00",
    "scope": None,
}
SESSION = {**WEEK, "kind": "session", "group": "session", "percent": 7, "resets_at": None}
ONE_MODEL = {
    **WEEK,
    "kind": "weekly_scoped",
    "percent": 100,
    "scope": {"model": {"id": None, "display_name": "Example"}, "surface": None},
}
SPEND = {
    "used": {"amount_minor": 6506, "currency": "USD", "exponent": 2},
    "limit": None,
    "cap": None,
    "percent": 0,
    "severity": "normal",
    "enabled": True,
}
USAGE = {
    "five_hour": None,
    "seven_day": {"utilization": 42.0, "resets_at": WEEK["resets_at"]},
    "limits": [SESSION, WEEK, ONE_MODEL],
    "spend": SPEND,
}
PROFILE = {
    "account": {"uuid": "00000000-0000-0000-0000-000000000001", "email": "person@example.com"},
    "organization": {"uuid": "00000000-0000-0000-0000-000000000000", "name": "Example"},
}
PREPAID = {
    "amount": 3494,
    "currency": "USD",
    "balance": {"money": None, "credits": {"amount_minor": 3494, "exponent": 2}},
    "tranches": [
        {"remaining_amount_minor_units": 0, "granted_amount_minor_units": 5000},
        {"remaining_amount_minor_units": 3494, "granted_amount_minor_units": 10000},
    ],
}
WEEK_LIMIT = Limit(10080, 42.0, datetime(2026, 1, 8, 0, 0, 0, 123456, UTC))
SPENT = Amount(Decimal("65.06"), "USD")


class Claude:
    def __init__(self, folder):
        self.folder = folder
        self.answers = {"/usage": (200, USAGE), "/profile": (200, PROFILE), BALANCE: (200, PREPAID)}
        self.headers = {}
        self.slow_answer = None
        self.calls = Counter()
        self.token = "current"

    def sign_in(self, token, ends_in, **fields):
        ends_at = int((time.time() + ends_in) * 1000)
        login = {"claudeAiOauth": {"accessToken": token, "expiresAt": ends_at} | fields}
        (self.folder / ".credentials.json").write_text(json.dumps(login))

    def install_program(self, script):
        program = self.folder / "claude"
        program.write_text(f"#!/bin/sh\n{script}\n")
        program.chmod(0o755)


@pytest.fixture
def service(tmp_path, monkeypatch):
    service = Claude(tmp_path)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            service.calls[self.path] += 1
            if service.slow_answer:
                return self.send_slowly(service.slow_answer)
            status, body = service.answers[self.path]
            if self.headers["Authorization"] != f"Bearer {service.token}":
                status = 401
            self.send_response(status)
            for header in service.headers.items():
                self.send_header(*header)
            self.end_headers()
            self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

        def send_slowly(self, start):
            self.wfile.write(start)
            with suppress(OSError):
                for _ in range(30):
                    self.wfile.write(b"x")
                    time.sleep(0.1)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setattr(claude, "API", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    service.install_program("exit 1")
    service.sign_in("current", 3600)
    yield service
    server.shutdown()
    server.server_close()


def test_reads_limits_and_credits_with_one_call_to_each_address(service):
    reading = claude.read()
    assert reading.limits == (Limit(300, 7.0, None), WEEK_LIMIT)
    assert reading.credits == Credits(
        spent=SPENT, left=Amount(Decimal("34.94"), "USD"), total=Amount(Decimal("100.00"), "USD")
    )
    assert reading.failure is None
    assert datetime.now(UTC) >= reading.read_at
    assert service.calls == {"/usage": 1, "/profile": 1, BALANCE: 1}


@pytest.mark.parametrize(
    ("fields", "plan"),
    [
        ({"subscriptionType": "pro", "rateLimitTier": "default_claude_ai"}, "Pro"),
        ({"subscriptionType": "max", "rateLimitTier": "default_claude_max_5x"}, "Max 5x"),
        ({"subscriptionType": "max", "rateLimitTier": "default_claude_max_20x"}, "Max 20x"),
        ({"subscriptionType": "max", "rateLimitTier": None}, "Max"),
        ({"subscriptionType": "max"}, "Max"),
        ({"subscriptionType": "new"}, None),
        ({"subscriptionType": None}, None),
        ({"subscriptionType": ["max"]}, None),
        ({}, None),
    ],
)
def test_the_plan_comes_from_the_login_file(service, fields, plan):
    service.sign_in("current", 3600, **fields)
    reading = claude.read()
    assert reading.plan == plan
    assert reading.failure is None


def test_a_limit_that_claude_does_not_return_is_absent(service):
    service.answers["/usage"] = (200, {**USAGE, "limits": [WEEK]})
    assert claude.read().limits == (WEEK_LIMIT,)


def test_no_extra_usage_has_no_credits_and_asks_for_no_balance(service):
    service.answers["/usage"] = (200, {**USAGE, "spend": {**SPEND, "enabled": False}})
    reading = claude.read()
    assert reading.limits
    assert reading.credits is None
    assert service.calls == {"/usage": 1}


def test_a_spending_cap_is_returned(service):
    cap = {"amount_minor": 20000, "currency": "USD", "exponent": 2}
    service.answers["/usage"] = (200, {**USAGE, "spend": {**SPEND, "limit": cap}})
    assert claude.read().credits.cap == Amount(Decimal("200.00"), "USD")


@pytest.mark.parametrize("granted", [None, 100])
def test_an_unknown_total_leaves_the_balance(service, granted):
    tranche = {"remaining_amount_minor_units": 3494, "granted_amount_minor_units": granted}
    service.answers[BALANCE] = (200, {**PREPAID, "tranches": [tranche]})
    credits = claude.read().credits
    assert credits == Credits(spent=SPENT, left=Amount(Decimal("34.94"), "USD"))


def test_an_unreadable_amount_spent_keeps_the_limits(service):
    service.answers["/usage"] = (200, {**USAGE, "spend": {"enabled": True}})
    reading = claude.read()
    assert reading.limits
    assert reading.credits == Credits(
        failure=Failure("unavailable", "Claude sent an answer that cannot be read")
    )


def test_a_money_balance_gives_the_amount_left(service):
    balance = {"money": {"amount_minor": 3494, "exponent": 2}, "credits": None}
    service.answers[BALANCE] = (200, {**PREPAID, "balance": balance})
    assert claude.read().credits.left == Amount(Decimal("34.94"), "USD")


@pytest.mark.parametrize("path", ["/profile", BALANCE])
@pytest.mark.parametrize(
    ("answer", "failure"),
    [
        ((200, {}), Failure("unavailable", "Claude sent an answer that cannot be read")),
        ((500, {}), Failure("unavailable", "Claude answered HTTP 500", 600)),
        ((429, {}), Failure("rate_limited", "Claude limits how often usage can be read", 600)),
    ],
)
def test_an_unreadable_balance_keeps_the_limits_and_the_amount_spent(
    service, path, answer, failure
):
    service.headers = {"Retry-After": "600"}
    service.answers[path] = answer
    reading = claude.read()
    assert reading.limits
    assert reading.failure is None
    assert reading.credits == Credits(spent=SPENT, failure=failure)
    assert service.calls[path] == 1


@pytest.mark.parametrize(
    ("answer", "retry_after", "failure"),
    [
        ((401, {}), None, Failure("login", "Claude refused the login")),
        (
            (429, {}),
            "900",
            Failure("rate_limited", "Claude limits how often usage can be read", 900),
        ),
        ((429, {}), None, Failure("rate_limited", "Claude limits how often usage can be read")),
        (
            (429, {}),
            "9" * 4301,
            Failure("rate_limited", "Claude limits how often usage can be read"),
        ),
        ((503, {}), None, Failure("unavailable", "Claude answered HTTP 503")),
        ((503, {}), "3600", Failure("unavailable", "Claude answered HTTP 503", 3600)),
        (
            (200, b"<html>"),
            None,
            Failure("unavailable", "Claude sent an answer that cannot be read"),
        ),
        (
            (200, {"limits": [ONE_MODEL]}),
            None,
            Failure("unavailable", "Claude sent an answer that cannot be read"),
        ),
        (
            (200, {"limits": [{**WEEK, "percent": None}]}),
            None,
            Failure("unavailable", "Claude sent an answer that cannot be read"),
        ),
    ],
)
def test_a_failed_read_returns_a_reason_and_no_numbers(service, answer, retry_after, failure):
    service.headers = {"Retry-After": retry_after} if retry_after else {}
    service.answers["/usage"] = answer
    reading = claude.read()
    assert reading.failure == failure
    assert reading.limits == ()
    assert reading.credits is None
    assert service.calls == {"/usage": 1}


@pytest.mark.parametrize(
    "date_format",
    [
        "%a, %d %b %Y %H:%M:%S GMT",
        "%a, %d %b %Y %H:%M:%S -0000",
        "%A, %d-%b-%y %H:%M:%S GMT",
        "%a %b %e %H:%M:%S %Y",
    ],
)
def test_a_retry_after_date_becomes_seconds_from_now(service, date_format):
    date = datetime.now(UTC) + timedelta(minutes=20)
    service.headers = {"Retry-After": date.strftime(date_format)}
    service.answers["/usage"] = (429, {})
    assert 1190 <= claude.read().failure.retry_after_seconds <= 1200


def test_a_retry_after_date_more_than_a_day_away_is_not_used(service):
    date = datetime.now(UTC) + timedelta(hours=25)
    service.headers = {"Retry-After": date.strftime("%a, %d %b %Y %H:%M:%S GMT")}
    service.answers["/usage"] = (429, {})
    assert claude.read().failure.retry_after_seconds is None


@pytest.mark.parametrize(
    ("retry_after", "seconds"),
    [
        ("86400", 86400),
        ("86401", None),
        ("999999999", None),
        ("Thu, 01 Jan 1970 00:00:00 GMT", 0),
        ("Fri, 31 Dec 9999 23:59:59 GMT", None),
        ("Fri, 31 Dec 10000 23:59:59 GMT", None),
        ("Tue, 30 Feb 2027 10:00:00 GMT", None),
        ("Fri, 31 Dec 2027 23:59:59 +9999", None),
        ("soon", None),
    ],
)
def test_an_unusual_retry_after_is_safe(service, retry_after, seconds):
    service.headers = {"Retry-After": retry_after}
    service.answers["/usage"] = (429, {})
    failure = Failure("rate_limited", "Claude limits how often usage can be read", seconds)
    assert claude.read().failure == failure


def test_no_answer_is_a_failure(service, monkeypatch):
    monkeypatch.setattr(claude, "API", "http://127.0.0.1:1")
    assert claude.read().failure == Failure("unavailable", "Claude did not answer")


@pytest.mark.parametrize("start", [b"HTTP/1.0 200 OK\r\nX: ", b"HTTP/1.0 200 OK\r\n\r\n"])
def test_a_slow_answer_is_stopped_at_the_limit(service, monkeypatch, start):
    service.slow_answer = start
    monkeypatch.setattr(claude, "ANSWER_SECONDS", 1)
    started = time.monotonic()
    assert claude.read().failure == Failure("unavailable", "Claude did not answer")
    assert time.monotonic() - started < 2


def test_the_time_limit_ends_with_the_answer(service):
    assert claude.read().failure is None
    assert signal.alarm(0) == 0


def test_a_redirect_is_a_failure_and_is_not_followed(service):
    service.answers |= {"/usage": (302, {}), "/elsewhere": (200, USAGE)}
    service.headers = {"Location": "/elsewhere"}
    assert claude.read().failure == Failure("unavailable", "Claude answered HTTP 302")
    assert service.calls == {"/usage": 1}


def test_no_login_is_a_failure(service):
    (service.folder / ".credentials.json").unlink()
    assert claude.read().failure == Failure("login", "No Claude login was found")
    assert not service.calls


@pytest.mark.parametrize(
    ("text", "ends_at"),
    [
        ('{"claudeAiOauth": {"refreshTokenExpiresAt": 1800000000500}}', 1_800_000_000.5),
        ('{"claudeAiOauth": {"refreshTokenExpiresAt": null}}', None),
        ('{"claudeAiOauth": {}}', None),
        ("", None),
    ],
)
def test_the_end_of_the_sign_in_is_read_when_it_is_known(service, text, ends_at):
    (service.folder / ".credentials.json").write_text(text)
    assert claude.sign_in_ends_at() == ends_at


def test_an_ended_login_is_renewed_before_the_one_call(service):
    service.sign_in("current", 3600)
    renewed = service.folder / "renewed.json"
    (service.folder / ".credentials.json").rename(renewed)
    service.sign_in("old", -1)
    service.install_program(f'[ "$1" = doctor ] && cp {renewed} {service.folder}/.credentials.json')
    reading = claude.read()
    assert reading.failure is None
    assert service.calls["/usage"] == 1


def test_an_ended_login_that_is_not_renewed_is_a_login_failure(service):
    service.sign_in("old", -1)
    before = (service.folder / ".credentials.json").read_text()
    failure = Failure("login", "The Claude login ended and was not renewed")
    assert claude.read().failure == failure
    assert (service.folder / ".credentials.json").read_text() == before
    assert service.calls == {"/usage": 1}
