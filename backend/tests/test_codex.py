import json
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from tokenusage import codex
from tokenusage.reading import Amount, Credits, Failure, Limit

APP_SERVER = """
import json, pathlib, signal, sys, time

folder = pathlib.Path(__file__).parent
plan = json.loads((folder / "plan.json").read_text())
received = [sys.argv[1:]]


def send(message):
    print(message if isinstance(message, str) else json.dumps(message), flush=True)


for line in sys.stdin:
    message = json.loads(line)
    received.append(message)
    (folder / "received.json").write_text(json.dumps(received))
    if message.get("id") == 1:
        send({"id": 1, "result": {"userAgent": "example"}})
        send({"method": "configWarning", "params": {"summary": "example", "details": None}})
    if message.get("id") == 2:
        send({"id": 2, "method": "currentTime/read", "params": {}})
        if plan["answer"] == "exit":
            sys.exit(1)
        if plan["answer"]:
            send(plan["answer"])
time.sleep(plan["stops_after"])
(folder / "stopped").touch()
"""
WEEK = {"usedPercent": 42, "windowDurationMins": 10080, "resetsAt": 1767830400}
SESSION = {"usedPercent": 7, "windowDurationMins": 300, "resetsAt": None}
MONTH = {"usedPercent": 100, "windowDurationMins": 43200, "resetsAt": 1767830400}
BALANCE = {"hasCredits": True, "unlimited": False, "balance": "1250.5000000000"}
SPENDING = {
    "unit": "credit",
    "limit": "25000",
    "used": "8000",
    "remainingPercent": 68,
    "resetsAt": 1767830400,
}
SNAPSHOT = {
    "limitId": "codex",
    "primary": WEEK,
    "secondary": None,
    "credits": BALANCE,
    "individualLimit": None,
    "rateLimitReachedType": None,
}
WEEK_LIMIT = Limit(10080, 42.0, datetime(2026, 1, 8, tzinfo=UTC))
LEFT = Amount(Decimal("1250.5"), "credits")
NO_LOGIN = Failure("login", "No ChatGPT login for Codex was found")
NO_ANSWER = Failure("unavailable", "Codex did not answer")
UNREADABLE = Failure("unavailable", "Codex sent an answer that cannot be read")


def usage(**changes):
    snapshot = {**SNAPSHOT, **changes}
    result = {"rateLimits": snapshot, "accountId": "00000000-0000-0000-0000-000000000000"}
    return {"id": 2, "result": result}


def error(message, code=-32603):
    return {"id": 2, "error": {"code": code, "message": message}}


def http_error(status, body="{}"):
    return error(
        "failed to fetch codex rate limits: GET https://example.com/usage"
        f" failed: {status}; content-type=application/json; body={body}"
    )


class AppServer:
    def __init__(self, folder):
        self.folder = folder
        self.will(usage())

    def will(self, answer, stops_after=0):
        plan = {"answer": answer, "stops_after": stops_after}
        (self.folder / "plan.json").write_text(json.dumps(plan))

    def received(self):
        return json.loads((self.folder / "received.json").read_text())

    def stopped_by_itself(self):
        return (self.folder / "stopped").exists()


@pytest.fixture
def app_server(tmp_path, monkeypatch):
    program = tmp_path / "codex"
    program.write_text(f"#!{sys.executable}\n{APP_SERVER}")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    yield AppServer(tmp_path)
    with pytest.raises(ChildProcessError):
        os.waitpid(-1, os.WNOHANG)


def test_reads_limits_and_credits_with_one_request(app_server):
    reading = codex.read()
    assert reading.provider == "codex"
    assert reading.limits == (WEEK_LIMIT,)
    assert reading.credits == Credits(left=LEFT)
    assert reading.failure is None
    assert datetime.now(UTC) >= reading.read_at
    assert app_server.received() == [
        ["app-server", "--disable", "plugins"],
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
    ]
    assert app_server.stopped_by_itself()


def test_the_time_of_a_reading_is_when_codex_answers(app_server):
    app_server.will(usage(), stops_after=0.5)
    reading = codex.read()
    assert datetime.now(UTC) - reading.read_at >= timedelta(seconds=0.5)


@pytest.mark.parametrize(
    ("primary", "secondary", "limits"),
    [
        (SESSION, WEEK, (Limit(300, 7.0, None), WEEK_LIMIT)),
        (MONTH, WEEK, (WEEK_LIMIT,)),
        (None, WEEK, (WEEK_LIMIT,)),
        ({**WEEK, "resetsAt": 0}, None, (Limit(10080, 42.0, None),)),
    ],
)
def test_a_limit_is_found_by_its_length(app_server, primary, secondary, limits):
    app_server.will(usage(primary=primary, secondary=secondary))
    assert codex.read().limits == limits


@pytest.mark.parametrize(
    ("changes", "credits"),
    [
        ({"credits": None}, None),
        ({"credits": {"hasCredits": False, "unlimited": False, "balance": "0"}}, None),
        ({"credits": {**BALANCE, "balance": None}}, Credits()),
        (
            {"credits": {"hasCredits": True, "unlimited": True, "balance": "0"}},
            Credits(unlimited=True),
        ),
        (
            {"individualLimit": SPENDING},
            Credits(
                spent=Amount(Decimal(8000), "credits"),
                cap=Amount(Decimal(25000), "credits"),
                left=LEFT,
            ),
        ),
        (
            {"credits": None, "individualLimit": {**SPENDING, "unit": "usd", "used": "12.34"}},
            Credits(spent=Amount(Decimal("12.34"), "USD"), cap=Amount(Decimal(25000), "USD")),
        ),
        (
            {"credits": None, "individualLimit": {**SPENDING, "limit": "unlimited"}},
            Credits(spent=Amount(Decimal(8000), "credits")),
        ),
    ],
)
def test_credits_and_the_spending_cap(app_server, changes, credits):
    app_server.will(usage(**changes))
    reading = codex.read()
    assert reading.credits == credits
    assert reading.failure is None


@pytest.mark.parametrize(
    ("changes", "plan"),
    [
        ({"planType": "plus"}, "Plus"),
        ({"planType": "prolite"}, "Pro 100"),
        ({"planType": "unknown"}, None),
        ({"planType": None}, None),
        ({"planType": ["plus"]}, None),
        ({}, None),
    ],
)
def test_the_plan_has_the_name_that_codex_shows(app_server, changes, plan):
    app_server.will(usage(**changes))
    reading = codex.read()
    assert reading.plan == plan
    assert reading.failure is None


@pytest.mark.parametrize("balance", ["many", "NaN"])
def test_an_unreadable_balance_keeps_the_limits(app_server, balance):
    app_server.will(usage(credits={**BALANCE, "balance": balance}))
    reading = codex.read()
    assert reading.limits == (WEEK_LIMIT,)
    assert reading.failure is None
    assert reading.credits == Credits(failure=UNREADABLE)


@pytest.mark.parametrize(
    ("answer", "failure"),
    [
        (error("codex account authentication required to read rate limits", -32600), NO_LOGIN),
        (error("chatgpt authentication required to read rate limits", -32600), NO_LOGIN),
        (
            http_error("401 Unauthorized", '{"id": "429"}'),
            Failure("login", "Codex refused the login"),
        ),
        (
            http_error("429 Too Many Requests", "authentication required"),
            Failure("rate_limited", "Codex limits how often usage can be read"),
        ),
        (
            http_error("429 Too Many Requests", "x" * 2**17),
            Failure("rate_limited", "Codex limits how often usage can be read"),
        ),
        (http_error("403 Forbidden"), Failure("unavailable", "Codex answered HTTP 403")),
        (
            http_error("503 Service Unavailable", "authentication required failed: 429 later"),
            Failure("unavailable", "Codex answered HTTP 503"),
        ),
        (
            error("failed to fetch codex rate limits: error sending request"),
            Failure("unavailable", "Codex could not read the usage"),
        ),
        (usage(primary=MONTH), UNREADABLE),
        (usage(primary={**WEEK, "usedPercent": None}), UNREADABLE),
        ("<html>", UNREADABLE),
        ("exit", NO_ANSWER),
    ],
)
def test_a_failed_read_returns_a_reason_and_no_numbers(app_server, answer, failure):
    app_server.will(answer)
    reading = codex.read()
    assert reading.failure == failure
    assert reading.limits == ()
    assert reading.credits is None


def test_a_missing_program_is_a_failure(app_server):
    (app_server.folder / "codex").unlink()
    assert codex.read().failure == NO_ANSWER


def test_a_program_that_ends_at_once_is_a_failure(app_server):
    (app_server.folder / "codex").write_text("#!/bin/sh\nexit 1\n")
    assert codex.read().failure == NO_ANSWER


def test_a_timeout_lets_codex_finish_before_it_stops(app_server, monkeypatch):
    monkeypatch.setattr(codex, "ANSWER_SECONDS", 0.5)
    app_server.will(None, stops_after=0.5)
    assert codex.read().failure == NO_ANSWER
    assert app_server.stopped_by_itself()


def test_a_codex_that_does_not_stop_is_killed(app_server, monkeypatch):
    monkeypatch.setattr(codex, "ANSWER_SECONDS", 0.5)
    monkeypatch.setattr(codex, "STOP_SECONDS", 0.1)
    app_server.will(None, stops_after=60)
    started = time.monotonic()
    assert codex.read().failure == NO_ANSWER
    assert time.monotonic() - started < 10
    assert not app_server.stopped_by_itself()
