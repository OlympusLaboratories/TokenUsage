from datetime import UTC, datetime
from decimal import Decimal

from tokenusage.message import entry
from tokenusage.reading import Amount, Credits, Failure, Limit, Reading

READ_AT = datetime.fromtimestamp(1798344000.9, UTC)
WEEK = Limit(10080, 31.0, datetime.fromtimestamp(1798776000, UTC))
BEFORE = {
    "read_at": 1798343100,
    "plan": "Plus",
    "limits": [{"window_minutes": 10080, "percent": 31.0, "resets_at": 1798776000}],
    "credits": {"left": {"value": "1250", "unit": "credits"}},
    "failure": {"kind": "login", "reason": "Codex refused the login"},
    "next_try_at": 1798343400,
}


def test_a_reading_has_every_field_that_has_a_value():
    credits = Credits(
        spent=Amount(Decimal("65.06"), "USD"),
        cap=Amount(Decimal("2E+2"), "USD"),
        failure=Failure("unavailable", "Claude answered HTTP 500", 600),
    )
    reading = Reading("claude", READ_AT, (Limit(300, 42.0, None), WEEK), credits, plan="Max 5x")
    assert entry(reading, BEFORE, 1798344300) == {
        "read_at": 1798344000,
        "plan": "Max 5x",
        "limits": [
            {"window_minutes": 300, "percent": 42.0},
            {"window_minutes": 10080, "percent": 31.0, "resets_at": 1798776000},
        ],
        "credits": {
            "spent": {"value": "65.06", "unit": "USD"},
            "cap": {"value": "200", "unit": "USD"},
            "failure": {"kind": "unavailable", "reason": "Claude answered HTTP 500"},
        },
        "next_try_at": 1798344300,
    }


def test_an_empty_reset_time_is_left_out():
    reading = Reading("claude", READ_AT, (Limit(300, 42.0, ""),))
    assert entry(reading, {}, 1798344300)["limits"] == [{"window_minutes": 300, "percent": 42.0}]


def test_unlimited_credits():
    reading = Reading("codex", READ_AT, (WEEK,), Credits(unlimited=True))
    assert entry(reading, {}, 1798344300)["credits"] == {"unlimited": True}


def test_a_failure_keeps_the_last_numbers_and_their_time():
    reading = Reading("codex", READ_AT, failure=Failure("rate_limited", "Too many reads", 900))
    assert entry(reading, BEFORE, 1798344900) == {
        "read_at": 1798343100,
        "plan": "Plus",
        "limits": BEFORE["limits"],
        "credits": BEFORE["credits"],
        "failure": {"kind": "rate_limited", "reason": "Too many reads"},
        "next_try_at": 1798344900,
    }


def test_a_failure_with_no_earlier_numbers():
    reading = Reading("codex", READ_AT, failure=Failure("login", "Codex refused the login"))
    assert entry(reading, {}, 1798344300) == {
        "failure": {"kind": "login", "reason": "Codex refused the login"},
        "next_try_at": 1798344300,
    }
