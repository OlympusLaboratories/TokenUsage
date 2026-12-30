import json
import logging
import socket
import subprocess
import sys
import time
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import pairwise
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from urllib.error import URLError
from urllib.request import urlopen

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from tokenusage import claude, faults, push, service, telegram
from tokenusage.reading import Amount, Credits, Failure, Limit, Reading

LIMITED = Failure("rate_limited", "Claude limits how often usage can be read")
REFUSED = Failure("login", "Claude refused the login")
START = 1_798_344_000
DAY = 24 * 60 * 60
CHECKS = {"requested_at": 0, "failures": 0, "usage": {}}
HISTORY = {"start": START, "percents": [None, 1.0]}
WINDOW = {"start": START, "readings": [[START, 1.0]]}
DOWN = Failure("unavailable", "Claude did not answer")
SLOW_ANSWERS = [b"HTTP/1.0 200 OK\r\nX: ", b"HTTP/1.0 200 OK\r\n\r\n"]
BAD_KEY = {"error": "invalid_grant", "error_description": "Invalid JWT Signature."}
SIGNAL_AT_EVERY_LINE = """
import runpy, signal, sys

def send(*_):
    if signal.getsignal(signal.SIGTERM) is not signal.SIG_DFL:
        signal.raise_signal(signal.SIGTERM)
    return send

sys.settrace(send)
runpy.run_module("tokenusage.service", run_name="__main__")
sys.settrace(None)
"""
SLOW_READ = """
import sys
from datetime import UTC, datetime

from tokenusage import service
from tokenusage.reading import Failure, Reading

def read():
    print("reading", flush=True)
    sys.stdin.read()
    failure = Failure("rate_limited", "Claude limits how often usage can be read", 3600)
    return Reading("claude", datetime.now(UTC), failure=failure)

service.READERS["claude"] = read
service.run(service.StopSignal())
"""


class Killed(BaseException):
    pass


class Backend:
    def __init__(self):
        self.now = START
        self.requests = {"claude": [], "codex": []}
        self.results = {"claude": [], "codex": []}
        self.delays = {"claude": [], "codex": []}
        self.messages = []
        self.status = 200
        self.code = None
        self.sign_in = 200, {"access_token": "access", "expires_in": 3600}
        self.telegrams = []
        self.telegram_status = 200
        self.slow_answers = {}
        self.rounds = 0
        self.stopped = False
        self.on_message = lambda: None
        self.on_telegram = lambda: None
        self.on_wait = lambda: None

    def time(self):
        return self.now

    def wait(self, seconds):
        self.on_wait()
        self.now += seconds
        self.rounds -= 1
        return self.rounds < 0

    def is_set(self):
        return self.stopped

    def reader(self, provider):
        def read():
            self.now += self.delays[provider].pop(0) if self.delays[provider] else 0
            self.requests[provider].append(self.now)
            result = self.results[provider].pop(0) if self.results[provider] else None
            self.stopped = result == "stop"
            result = None if self.stopped else result
            if isinstance(result, BaseException):
                raise result
            read_at = datetime.fromtimestamp(self.now, UTC)
            self.now += 3
            if isinstance(result, Reading):
                return replace(result, provider=provider, read_at=read_at)
            if isinstance(result, tuple):
                return Reading(provider, read_at, result)
            limits = () if result else (Limit(10080, float(len(self.requests[provider])), None),)
            return Reading(provider, read_at, limits, failure=result)

        return read

    def run(self, rounds):
        self.rounds = rounds
        service.run(self)

    def gaps(self, provider):
        return [round((b - a) / 60) for a, b in pairwise(self.requests[provider])]


@pytest.fixture(scope="session")
def private_key():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()


@pytest.fixture
def backend(tmp_path, monkeypatch, private_key):
    backend = Backend()

    class Google(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path in backend.slow_answers:
                return self.send_slowly(backend.slow_answers[self.path])
            status, answer = backend.sign_in
            if self.path == "/botbot-token/sendMessage":
                message = json.loads(body)
                assert message["chat_id"] == "chat"
                backend.on_telegram()
                status, answer = backend.telegram_status, {}
                if status == 200:
                    backend.telegrams.append(message["text"])
            elif self.path != "/token":
                assert self.path == "/v1/projects/example/messages:send"
                assert self.headers["Authorization"] == "Bearer access"
                backend.messages.append(json.loads(body)["message"])
                backend.on_message()
                answer, status = {}, backend.status
                if backend.code:
                    answer = {"error": {"details": [{"@type": "x"}, {"errorCode": backend.code}]}}
            self.send_response(status)
            self.end_headers()
            self.wfile.write(answer if isinstance(answer, bytes) else json.dumps(answer).encode())

        def send_slowly(self, start):
            self.wfile.write(start)
            with suppress(OSError):
                for _ in range(30):
                    self.wfile.write(b"x")
                    time.sleep(0.1)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Google)
    Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}"
    key = {
        "type": "service_account",
        "project_id": "example",
        "private_key": private_key,
        "client_email": "sender@example.com",
        "token_uri": f"{address}/token",
    }
    (tmp_path / "key.json").write_text(json.dumps(key))
    (tmp_path / "push-id").write_text("phone\n")
    (tmp_path / "telegram-token").write_text("bot-token\n")
    (tmp_path / "telegram-chat-id").write_text("chat\n")
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    monkeypatch.setenv("PORT", "0")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("FIREBASE_KEY_FILE", str(tmp_path / "key.json"))
    monkeypatch.setenv("PUSH_ID_FILE", str(tmp_path / "push-id"))
    monkeypatch.setenv("TELEGRAM_TOKEN_FILE", str(tmp_path / "telegram-token"))
    monkeypatch.setenv("TELEGRAM_CHAT_ID_FILE", str(tmp_path / "telegram-chat-id"))
    monkeypatch.setattr(push, "API", f"{address}/v1")
    monkeypatch.setattr(telegram, "API", address)
    monkeypatch.setattr(service, "time", SimpleNamespace(time=backend.time))
    monkeypatch.setattr(faults, "time", SimpleNamespace(time=backend.time))
    monkeypatch.setattr(
        service, "READERS", {provider: backend.reader(provider) for provider in backend.requests}
    )
    backend.folder = tmp_path
    yield backend
    server.shutdown()
    server.server_close()


def usages(backend):
    return [json.loads(message["data"]["usage"]) for message in backend.messages]


def alerts(backend):
    data = [message["data"] for message in backend.messages if "alert" in message["data"]]
    return [json.loads(each["alert"]) for each in data]


def at(percent, window_minutes=300, seconds=7200):
    return (Limit(window_minutes, percent, datetime.fromtimestamp(START + seconds, UTC)),)


def test_a_healthy_backend_checks_both_and_sends_one_message_each_round(backend, caplog):
    caplog.set_level(logging.INFO)
    backend.run(3)
    for provider in ("claude", "codex"):
        assert caplog.messages.count(f"{provider}: read. Next check in 5 minutes") == 3
    assert backend.gaps("claude") == backend.gaps("codex") == [5, 5]
    assert [usage["claude"]["limits"][0]["percent"] for usage in usages(backend)] == [1, 2, 3]
    message = backend.messages[0]
    assert message["fid"] == "phone"
    assert message["android"] == {"priority": "normal", "collapse_key": "usage"}
    assert message.keys() == {"fid", "data", "android"}
    assert message["data"].keys() == {"usage"}
    assert usages(backend)[0] == {
        "claude": {
            "read_at": START,
            "limits": [{"window_minutes": 10080, "percent": 1.0}],
            "next_try_at": START + 303,
        },
        "codex": {
            "read_at": START + 3,
            "limits": [{"window_minutes": 10080, "percent": 1.0}],
            "next_try_at": START + 306,
        },
    }


def test_a_slow_start_of_a_read_never_brings_two_requests_closer(backend):
    backend.delays = {"claude": [120, 0, 120, 0], "codex": [0, 60, 0, 0]}
    backend.run(4)
    for times in backend.requests.values():
        assert all(after - before >= 300 for before, after in pairwise(times))


@pytest.mark.parametrize(("failing", "healthy"), [("claude", "codex"), ("codex", "claude")])
def test_failures_wait_5_10_and_15_minutes_until_a_success(backend, failing, healthy):
    backend.results[failing] = [LIMITED] * 5 + [None, LIMITED]
    backend.run(15)
    assert backend.gaps(failing) == [5, 10, 15, 15, 15, 5, 5]
    assert backend.gaps(healthy) == [5] * 14
    assert len(backend.messages) == 15


def test_a_backing_off_provider_keeps_its_numbers_in_every_message(backend):
    backend.results["claude"] = [None, LIMITED, LIMITED]
    backend.run(4)
    good, *_, failed, waiting = (usage["claude"] for usage in usages(backend))
    assert failed == waiting
    assert failed == good | {
        "failure": {"kind": "rate_limited", "reason": LIMITED.reason},
        "next_try_at": backend.requests["claude"][2] + 3 + 600,
    }


@pytest.mark.parametrize(("retry_after", "minutes"), [(0, 5), (60, 5), (301, 10), (3600, 60)])
def test_a_longer_retry_after_wins(backend, retry_after, minutes):
    backend.results["claude"] = [Failure("rate_limited", LIMITED.reason, retry_after)]
    backend.run(14)
    first, second, *_ = backend.requests["claude"]
    assert 0 <= second - first - minutes * 60 < 100
    assert second - first >= retry_after


@pytest.mark.parametrize("retry_after", ["86400", "999999999"])
def test_the_stored_next_try_is_a_day_away_at_most(backend, retry_after):
    seconds = claude.retry_after_seconds(retry_after)
    backend.results["claude"] = [Failure("rate_limited", LIMITED.reason, seconds)]
    backend.run(1)
    checks = json.loads((backend.folder / "checks.json").read_text())["claude"]
    assert checks["usage"]["next_try_at"] - checks["requested_at"] <= DAY


def test_a_login_failure_waits_5_minutes_and_keeps_the_count(backend):
    backend.results["claude"] = [REFUSED, REFUSED, LIMITED, LIMITED, REFUSED, LIMITED]
    backend.run(12)
    assert backend.gaps("claude")[:6] == [5, 5, 5, 10, 5, 15]


def test_a_reader_that_stops_does_not_stop_the_other(backend):
    backend.results["claude"] = [RuntimeError("bug")]
    backend.run(2)
    failure = usages(backend)[0]["claude"]["failure"]
    assert failure == {"kind": "unavailable", "reason": "Claude could not be read"}
    assert backend.gaps("claude") == backend.gaps("codex") == [5]


@pytest.mark.parametrize("away", [0, 100, 299, 5000])
def test_a_restart_does_not_read_early(backend, away):
    backend.run(1)
    backend.now += away - 300
    stopped = backend.now
    backend.run(1)
    for times in backend.requests.values():
        assert times[1] - times[0] >= 300
    assert backend.requests["claude"][1] - stopped <= 300


def test_a_restart_in_the_middle_of_a_read_waits_from_the_start(backend):
    backend.delays["claude"] = [120]
    backend.results["claude"] = [Killed()]
    with pytest.raises(Killed):
        backend.run(1)
    backend.run(1)
    assert backend.gaps("claude") == [5]
    assert len(backend.requests["codex"]) == 1


def test_a_stop_during_a_read_keeps_its_numbers_and_starts_no_other_read(backend):
    backend.results["claude"] = ["stop"]
    backend.run(1)
    assert not backend.requests["codex"]
    backend.stopped = False
    backend.run(1)
    assert backend.gaps("claude") == [5]
    assert len(backend.requests["codex"]) == 1


def test_a_stop_signal_at_any_moment_stops_the_service(backend):
    (backend.folder / "checks.json").write_text("")
    folder = Path(service.__file__).parents[1]
    subprocess.run([sys.executable, "-c", SIGNAL_AT_EVERY_LINE], cwd=folder, check=True, timeout=30)


def test_a_new_process_keeps_the_backoff_that_the_old_one_saves_last(backend):
    folder = Path(service.__file__).parents[1]
    command = [sys.executable, "-c", SLOW_READ]
    pipe = subprocess.PIPE
    with subprocess.Popen(command, cwd=folder, stdin=pipe, stdout=pipe) as old:

        def finish_the_read():
            old.stdin.close()
            assert old.wait(30) == 0

        assert old.stdout.readline() == b"reading\n"
        old.terminate()
        backend.now = time.time()
        backend.run(0)
        assert old.poll() is None
        backend.on_wait = finish_the_read
        backend.run(5)
    assert not backend.requests["claude"]
    assert len(backend.requests["codex"]) == 4
    assert usages(backend)[-1]["claude"]["failure"]["kind"] == "rate_limited"


def test_a_restart_keeps_the_backoff_and_the_numbers(backend):
    backend.results["claude"] = [None, LIMITED, LIMITED, LIMITED]
    backend.run(3)
    before = usages(backend)[-1]["claude"]
    backend.now -= 300
    backend.run(4)
    assert usages(backend)[3]["claude"] == before
    assert backend.gaps("claude") == [5, 5, 10]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{}",
        "[]",
        "null",
        '{"claude": {}, "codex": {}}',
        '{"claude": null, "codex": []}',
        json.dumps({"claude": CHECKS, "codex": CHECKS | {"requested_at": "now"}}),
        json.dumps({"claude": CHECKS | {"failures": None}, "codex": CHECKS}),
        json.dumps({"claude": CHECKS, "codex": CHECKS | {"usage": []}}),
        json.dumps({"claude": CHECKS | {"alerted": None}, "codex": CHECKS}),
        json.dumps({"claude": CHECKS, "codex": CHECKS | {"alerted": []}}),
        json.dumps({"claude": CHECKS | {"alerted": {"300": None}}, "codex": CHECKS}),
        json.dumps({"claude": CHECKS | {"history": []}, "codex": CHECKS}),
        json.dumps({"claude": CHECKS, "codex": CHECKS | {"history": {"start": START}}}),
        json.dumps(
            {"claude": CHECKS | {"history": HISTORY | {"percents": ["1"]}}, "codex": CHECKS}
        ),
        json.dumps({"claude": CHECKS, "codex": CHECKS | {"history": HISTORY | {"next_start": ""}}}),
        json.dumps({"claude": CHECKS | {"five_hour": None}, "codex": CHECKS}),
        json.dumps({"claude": CHECKS, "codex": CHECKS | {"five_hour": [START]}}),
        json.dumps({"claude": CHECKS | {"five_hour": [[START, None]]}, "codex": CHECKS}),
        json.dumps({"claude": CHECKS, "codex": CHECKS | {"five_hour": [[START, ["1"]]]}}),
        json.dumps({"claude": CHECKS | {"five_hour": [[START + 0.5, [42]]]}, "codex": CHECKS}),
        json.dumps({"claude": CHECKS, "codex": CHECKS | {"five_hour": [[START, [42.0]]]}}),
        json.dumps({"claude": CHECKS | {"windows": []}, "codex": CHECKS}),
        json.dumps({"claude": CHECKS, "codex": CHECKS | {"windows": {"300": {"start": START}}}}),
        json.dumps(
            {"claude": CHECKS | {"windows": {"300": WINDOW | {"start": "now"}}}, "codex": CHECKS}
        ),
        json.dumps(
            {"claude": CHECKS, "codex": CHECKS | {"windows": {"300": WINDOW | {"readings": []}}}}
        ),
        json.dumps(
            {
                "claude": CHECKS | {"windows": {"300": WINDOW | {"readings": [[START, "1"]]}}},
                "codex": CHECKS,
            }
        ),
    ],
)
def test_an_unreadable_state_counts_as_a_read_just_now(backend, text):
    (backend.folder / "checks.json").write_text(text)
    backend.run(1)
    assert backend.requests["claude"] == [START + 300]


def test_a_clock_that_went_back_waits_5_minutes_at_most(backend):
    backend.run(1)
    backend.now = START - 86400
    backend.run(1)
    assert backend.requests["claude"][1] == START - 86400 + 300


def test_no_read_without_a_place_for_the_state(backend, monkeypatch):
    monkeypatch.setenv("STATE_DIR", str(backend.folder / "missing"))
    with pytest.raises(FileNotFoundError):
        backend.run(1)
    assert not backend.requests["claude"]


@pytest.mark.parametrize(
    "name",
    [
        "STATE_DIR",
        "FIREBASE_KEY_FILE",
        "PUSH_ID_FILE",
        "TELEGRAM_TOKEN_FILE",
        "TELEGRAM_CHAT_ID_FILE",
    ],
)
def test_no_read_without_a_setting(backend, monkeypatch, name):
    monkeypatch.delenv(name)
    with pytest.raises(KeyError):
        backend.run(1)
    assert not backend.requests["claude"]


@pytest.mark.parametrize("status", [401, 404, 500])
def test_a_refused_message_is_sent_once_and_the_checks_go_on(backend, status, caplog):
    backend.status = status
    backend.run(2)
    assert len(backend.messages) == 2
    assert f"Google answered HTTP {status}" in caplog.text
    assert "phone" not in caplog.text


@pytest.mark.parametrize("name", ["key.json", "push-id"])
def test_a_missing_file_does_not_stop_the_checks(backend, name):
    file = backend.folder / name
    text = file.read_text()
    file.unlink()
    backend.run(2)
    assert not backend.messages
    assert backend.gaps("claude") == [5]
    file.write_text(text)
    backend.run(1)
    assert len(backend.messages) == 1


def test_a_limit_at_90_percent_sends_one_alert_even_after_a_restart(backend):
    backend.results["claude"] = [at(90.0), at(95.0), at(100.0), at(100.0)]
    backend.run(1)
    usage, alert = backend.messages
    assert usage["data"].keys() == {"usage"}
    assert alert["data"].keys() == {"alert"}
    assert alert["fid"] == "phone"
    assert alert["android"] == {"priority": "high", "ttl": "7194s"}
    first = {
        "provider": "claude",
        "window_minutes": 300,
        "percent": 90.0,
        "resets_at": START + 7200,
    }
    assert alerts(backend) == [first]
    backend.run(3)
    assert alerts(backend) == [first]


def test_a_refused_alert_is_sent_again_after_the_next_good_read(backend, caplog):
    backend.status = 500
    backend.results["claude"] = [at(90.0), LIMITED, at(92.0), at(93.0)]
    backend.run(2)
    assert [alert["percent"] for alert in alerts(backend)] == [90.0]
    assert "claude: alert for the 300-minute limit not sent" in caplog.text
    backend.status = 200
    backend.run(3)
    assert [alert["percent"] for alert in alerts(backend)] == [90.0, 92.0]


def test_a_state_from_before_the_alerts_keeps_its_numbers(backend):
    before = CHECKS | {"requested_at": START, "usage": {"read_at": START, "limits": []}}
    state = {"claude": before, "codex": before}
    (backend.folder / "checks.json").write_text(json.dumps(state))
    backend.results["claude"] = [LIMITED]
    backend.run(1)
    assert usages(backend)[0]["claude"]["read_at"] == START


def test_a_state_from_before_the_5_hour_windows_keeps_its_history_and_alerts(backend):
    before = CHECKS | {"history": HISTORY, "alerted": {"300": START + 7200}}
    state = {"claude": before, "codex": before}
    (backend.folder / "checks.json").write_text(json.dumps(state))
    backend.results["claude"] = [at(95.0) + at(2.0, 10080, 7 * DAY)]
    backend.run(1)
    assert week(usages(backend)[0]["claude"])["history"] == {
        "start": START,
        "step_minutes": 120,
        "percents": [2.0, 1.0],
        "five_hour": [[-180, 0, 0, 0, 95]],
    }
    assert not alerts(backend)


def week(usage):
    return usage["limits"][-1]


def test_the_5_hour_windows_grow_through_failures_resets_and_restarts(backend):
    def both(percent, seconds):
        return at(percent, 300, seconds) + at(50.0, 10080, 6 * DAY)

    reset = at(0.0, 300)[0]
    backend.results["claude"] = [both(80.0, 600), LIMITED]
    backend.run(2)
    idle = (replace(reset, resets_at=None), *at(50.0, 10080, 6 * DAY))
    backend.results["claude"] = [idle, both(6.0, 600 + 5 * 3600)]
    backend.run(2)
    old = [DAY // 60 - 290, 0, 0, 0, 0, 80]
    first, failed, waiting, new = (
        week(usage["claude"])["history"]["five_hour"] for usage in usages(backend)
    )
    assert first == failed == waiting == [old]
    assert new == [old, [DAY // 60 + 10, 6]]
    assert "five_hour" not in week(usages(backend)[0]["codex"]).get("history", {})


def test_the_5_hour_windows_are_sent_only_while_the_newest_reading_has_that_limit(backend):
    weekly = at(50.0, 10080, 6 * DAY)
    backend.results["claude"] = [at(80.0, 300, 600) + weekly, weekly, LIMITED]
    backend.run(3)
    idle = (Limit(300, 0.0, None), *weekly)
    backend.results["claude"] = [idle, at(6.0, 300, 600 + 5 * 3600) + weekly]
    backend.run(2)
    old = [DAY // 60 - 290, 0, 0, 0, 0, 80]
    sent = [week(usage["claude"])["history"].get("five_hour") for usage in usages(backend)]
    assert sent == [[old], None, None, [old], [old, [DAY // 60 + 10, 6]]]


def test_the_history_grows_through_failures_and_restarts(backend):
    backend.results["claude"] = [at(1.0, 10080, 6 * DAY), at(2.0, 10080, 6 * DAY), LIMITED]
    backend.run(2)
    backend.now += 2 * 3600
    backend.run(1)
    backend.results["claude"] = [at(4.0, 10080, 6 * DAY)]
    backend.run(1)
    first, second, failed, last = (week(usage["claude"]) for usage in usages(backend))
    assert "recent" not in first["pace"]
    assert second["pace"]["recent"]["covers_minutes"] == 5
    assert failed["pace"] == second["pace"]
    assert last["pace"]["recent"]["covers_minutes"] > 120
    start = {"start": START - DAY, "step_minutes": 120}
    assert first["history"] == start | {"percents": [None] * 12 + [1.0]}
    assert second["history"] == failed["history"] == start | {"percents": [None] * 12 + [2.0]}
    assert last["history"] == start | {"percents": [None] * 12 + [2.0, 4.0]}


def test_an_alert_has_no_history_and_no_pace(backend):
    backend.results["claude"] = [at(95.0, 10080, 6 * DAY)]
    backend.run(1)
    sent = week(json.loads(backend.messages[0]["data"]["usage"])["claude"])
    assert sent.keys() - alerts(backend)[0].keys() == {"history", "pace"}


def largest_state(percent, five_hour_windows=35):
    money = Amount(Decimal("12345.67"), "USD")
    reason = Failure("unavailable", "Claude sent an answer that cannot be read")
    credits = Credits(money, money, money, money, failure=reason)
    ends_at = datetime.fromtimestamp(START + 600, UTC)
    window_ends_at = datetime.fromtimestamp(START + 600 + 3 * 3600, UTC)
    limits = Limit(300, 99.123456789, window_ends_at), Limit(10080, 99.123456789, ends_at)
    largest = Reading("claude", ends_at, limits, credits, plan="Business Premium")
    start = START + 600 - 7 * DAY
    windows = [[start - 4 * 3600 + number * 5 * 3600, [100] * 5] for number in range(35)]
    readings = [[START - DAY, 0.123456789], [START - 1, 99.123456789]]
    checks = CHECKS | {
        "history": {"start": start, "percents": [percent] * 85},
        "five_hour": windows[35 - five_hour_windows :],
        "windows": {
            "300": {"start": START + 600 - 2 * 3600, "readings": readings},
            "10080": {"start": start, "readings": readings},
        },
        "usage": service.entry(largest, {}, START + 900) | {"read_at": START},
    }
    return largest, reason, {"claude": checks, "codex": checks}


def limits_with_a_pace(message):
    limits = [limit for usage in json.loads(message).values() for limit in usage["limits"]]
    return {limit["window_minutes"] for limit in limits if "pace" in limit}


def test_an_oversize_message_loses_the_5_hour_paces_first_and_nothing_else(backend):
    kept = []
    for number in range(36):
        message = service.message(largest_state(99.1, number)[-1])
        assert len("usage" + message) <= 4096
        assert len(week(json.loads(message)["codex"])["history"].get("five_hour", [])) == number
        kept.append(limits_with_a_pace(message))
    assert [each for each, before in zip(kept, [None, *kept]) if each != before] == [
        {300, 10080},
        {10080},
        set(),
    ]


@pytest.mark.parametrize("percent", [99.1, 100.0])
def test_the_largest_message_fits(backend, percent):
    largest, reason, state = largest_state(percent)
    (backend.folder / "checks.json").write_text(json.dumps(state))
    backend.results = {provider: [largest, reason] for provider in backend.requests}
    backend.run(2)
    message = backend.messages[-1]["data"]
    assert all("failure" in usage for usage in json.loads(message["usage"]).values())
    history = week(json.loads(message["usage"])["codex"])["history"]
    assert len(history["percents"]) == 85
    assert [len(window) for window in history["five_hour"]] == [6] * 35
    assert len("usage" + message["usage"]) <= 4096


@pytest.fixture
def ask(backend):
    server = service.serve(0, service.answer)

    def ask():
        with urlopen(f"http://127.0.0.1:{server.server_port}/usage", timeout=10) as answer:
            return json.load(answer)

    yield ask
    server.shutdown()
    server.server_close()


def test_the_answer_has_the_facts_of_the_message_with_the_readings_and_their_age(backend, ask):
    backend.results["claude"] = [
        at(percent, 300) + at(percent, 10080, 6 * DAY) for percent in (20.0, 0.0, 21.0)
    ]
    backend.run(3)
    answer = ask()
    sent = usages(backend)[-1]
    first, _, last = backend.requests["claude"]
    for limit in answer["claude"]["limits"]:
        assert limit.pop("readings") == [[first, 20.0], [last, 21.0]]
        assert limit["pace"].keys() == {"recent", "average", "even"}
    assert [limit.pop("readings") for limit in answer["codex"]["limits"]] == [[]]
    for provider, usage in answer.items():
        assert usage.pop("age_seconds") == backend.now - sent[provider]["read_at"]
    assert answer == sent


def test_ten_requests_ask_no_provider(backend, ask):
    backend.run(1)
    asked = {provider: list(times) for provider, times in backend.requests.items()}
    answers = [ask() for _ in range(10)]
    assert answers == answers[:1] * 10
    assert backend.requests == asked


def test_the_answer_of_a_failed_provider_keeps_its_last_numbers(backend, ask):
    backend.results["claude"] = [at(42.0, 10080, 6 * DAY), LIMITED]
    backend.run(2)
    claude = ask()["claude"]
    assert week(claude)["percent"] == 42.0
    assert week(claude)["readings"] == [[START, 42.0]]
    assert (claude["read_at"], claude["age_seconds"]) == (START, backend.now - START)
    assert claude["failure"] == {"kind": "rate_limited", "reason": LIMITED.reason}
    assert claude["next_try_at"] == backend.requests["claude"][-1] + 3 + 300


def test_the_answer_has_no_pace_after_the_reset(backend, ask):
    backend.results["claude"] = [at(42.0, 10080, 600)]
    backend.run(1)
    assert "pace" in week(ask()["claude"])
    backend.now = START + 600
    assert "pace" not in week(ask()["claude"])


def test_a_new_reset_time_has_no_readings_and_no_pace_until_it_is_confirmed(backend, ask):
    moved = at(21.0, 10080, 6 * DAY + 3600)
    backend.results["claude"] = [at(20.0, 10080, 6 * DAY), moved, moved]
    backend.run(2)
    pending, sent = week(ask()["claude"]), week(usages(backend)[-1]["claude"])
    assert "history" in pending
    assert (pending["readings"], "pace" in pending, "pace" in sent) == ([], False, False)
    backend.run(1)
    confirmed = week(ask()["claude"])
    assert confirmed["readings"] == [[backend.requests["claude"][-1], 21.0]]
    assert confirmed["pace"].keys() == {"average", "even"}


def test_an_unused_window_that_moves_with_the_clock_never_loses_its_even_pace(backend, ask):
    even = {"even": {"percent_per_day": 14.3}}
    unused = [at(0.0, 10080, 7 * DAY + number * 306) for number in range(6)]
    backend.results["claude"] = [*unused, LIMITED]
    backend.run(6)
    assert [week(usage["claude"])["pace"] for usage in usages(backend)] == [even] * 6
    assert week(ask()["claude"])["readings"] == []
    backend.run(1)
    backend.now += 3 * DAY
    assert week(ask()["claude"])["pace"] == even


def test_the_answer_before_the_first_reading_is_empty(ask):
    assert ask() == {"claude": {}, "codex": {}}


@pytest.fixture
def port(backend, monkeypatch):
    (backend.folder / "checks.json").write_text("")
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    monkeypatch.setenv("PORT", str(port))
    return port


def start_program(**options):
    folder = Path(service.__file__).parents[1]
    return subprocess.Popen([sys.executable, "-m", "tokenusage.service"], cwd=folder, **options)


def answer_of_program(port):
    for _ in range(100):
        try:
            with urlopen(f"http://127.0.0.1:{port}/usage", timeout=10) as answer:
                return json.load(answer)
        except URLError:
            time.sleep(0.1)


def test_the_program_answers_and_stops_while_a_connection_is_open(port):
    with start_program() as program:
        try:
            assert answer_of_program(port) == {"claude": {}, "codex": {}}
            with socket.create_connection(("127.0.0.1", port)):
                program.terminate()
                assert program.wait(10) == 0
        finally:
            program.kill()


def test_the_program_answers_only_after_the_other_copy_stops(backend, port):
    with (backend.folder / "lock").open("w") as other_copy:
        assert service.take(other_copy)
        with start_program(stderr=subprocess.PIPE) as program:
            try:
                assert b"Waiting until the other copy" in program.stderr.readline()
                with pytest.raises(ConnectionRefusedError):
                    socket.create_connection(("127.0.0.1", port))
                other_copy.close()
                assert answer_of_program(port) == {"claude": {}, "codex": {}}
            finally:
                program.kill()


def test_a_slow_send_shortens_the_next_alert_and_drops_an_ended_one(backend):
    def slow():
        backend.now += 40

    backend.on_message = slow
    backend.results["claude"] = [at(95.0) + at(95.0, 10080)]
    backend.results["codex"] = [at(95.0) + at(95.0, 10080, 130)]
    backend.run(1)
    expiries = [message["android"]["ttl"] for message in backend.messages[1:]]
    assert expiries == ["7154s", "7114s", "7074s"]


@pytest.mark.parametrize("sent", [1, 2])
def test_no_alert_starts_after_a_stop(backend, sent):
    def stop():
        backend.stopped = len(backend.messages) == sent

    backend.on_message = stop
    backend.results["claude"] = [at(95.0) + at(95.0, 10080)]
    backend.run(1)
    assert len(backend.messages) == sent


def reject_push_id(backend):
    backend.status, backend.code = 404, "UNREGISTERED"


def reject_key(backend):
    backend.sign_in = 400, BAD_KEY


def refuse_key(backend):
    backend.status, backend.code = 403, "SENDER_ID_MISMATCH"


def damage_key(backend):
    (backend.folder / "key.json").write_text("not a key")


def refuse_logins(backend):
    backend.results["claude"] = [REFUSED] * 14


def repair(backend, key):
    backend.status, backend.code = 200, None
    backend.sign_in = 200, {"access_token": "access", "expires_in": 3600}
    (backend.folder / "key.json").write_text(key)
    (backend.folder / "push-id").write_text("new-phone")


@pytest.mark.parametrize(
    ("fault", "broken", "works"),
    [
        (reject_push_id, "Google rejected the push ID.", "Google accepts the push ID again."),
        (reject_key, "Google rejected the sending key.", "Google accepts the sending key again."),
        (
            refuse_key,
            "Google rejected the sending key (SENDER_ID_MISMATCH).",
            "Google accepts the sending key again.",
        ),
        (damage_key, "Google rejected the sending key.", "Google accepts the sending key again."),
        (refuse_logins, "Claude refused the login.", "The Claude login works again."),
    ],
)
def test_a_fault_is_told_once_then_hourly_then_its_repair(backend, fault, broken, works):
    key = (backend.folder / "key.json").read_text()
    fault(backend)
    backend.run(6)
    backend.now -= 300
    backend.run(6)
    assert len(backend.telegrams) == 1
    backend.run(2)
    assert len(backend.telegrams) == 2
    assert all(text.startswith(f"🔴 TokenUsage: {broken}") for text in backend.telegrams)
    repair(backend, key)
    backend.run(3)
    assert backend.telegrams[2:] == [f"🟢 TokenUsage: {works}"]


def test_nothing_goes_to_a_rejected_id_until_it_changes(backend):
    reject_push_id(backend)
    backend.run(3)
    backend.status, backend.code = 200, None
    backend.run(3)
    assert [message["fid"] for message in backend.messages] == ["phone"]
    assert len(backend.requests["claude"]) == 6
    (backend.folder / "push-id").write_text("new-phone")
    backend.run(2)
    assert [message["fid"] for message in backend.messages] == ["phone", "new-phone", "new-phone"]
    assert "phone" not in (backend.folder / "faults.json").read_text()


def test_a_second_rejected_id_is_told_at_once(backend):
    reject_push_id(backend)
    backend.run(2)
    (backend.folder / "push-id").write_text("new-phone")
    backend.run(2)
    assert [message["fid"] for message in backend.messages] == ["phone", "new-phone"]
    assert len(backend.telegrams) == 2


def test_only_a_good_read_ends_a_login_fault(backend):
    backend.results["claude"] = [REFUSED, LIMITED, DOWN, None]
    backend.run(4)
    assert len(backend.telegrams) == 1
    backend.run(2)
    assert backend.telegrams[1:] == ["🟢 TokenUsage: The Claude login works again."]


@pytest.mark.parametrize("fault", [reject_push_id, reject_key])
def test_an_outage_does_not_end_a_push_fault(backend, fault):
    fault(backend)
    backend.run(1)
    (backend.folder / "push-id").write_text("new-phone")
    backend.sign_in = 200, {"access_token": "access", "expires_in": 3600}
    backend.status, backend.code = 500, None
    backend.run(2)
    assert len(backend.telegrams) == 1
    backend.status = 200
    backend.run(1)
    assert len(backend.telegrams) == 2


@pytest.mark.parametrize("failure", [LIMITED, DOWN])
def test_a_provider_that_only_fails_sends_no_telegram(backend, failure):
    backend.results["claude"] = [failure] * 3
    backend.run(4)
    assert not backend.telegrams


@pytest.mark.parametrize(
    ("status", "code"),
    [(400, "INVALID_ARGUMENT"), (404, None), (429, "QUOTA_EXCEEDED"), (500, "INTERNAL")],
)
def test_other_refusals_send_no_telegram_and_do_not_stop_the_messages(backend, status, code):
    backend.status, backend.code = status, code
    backend.run(3)
    assert len(backend.messages) == 3
    assert not backend.telegrams


def test_a_sign_in_that_is_down_is_not_a_rejected_key(backend):
    backend.sign_in = 502, b"<html>Bad Gateway</html>"
    backend.run(2)
    assert not backend.telegrams
    assert not backend.messages


@pytest.mark.parametrize(
    ("status", "answer"),
    [
        (200, b"<html>portal</html>"),
        (200, b"<html>\xe9</html>"),
        (200, []),
        (200, 5),
        (200, "text"),
        (200, None),
        (200, {"access_token": "access", "expires_in": []}),
        (200, {"access_token": "access", "expires_in": 10**12}),
        (400, []),
    ],
)
def test_an_unreadable_sign_in_answer_stops_nothing_and_is_no_fault(
    backend, caplog, status, answer
):
    backend.sign_in = status, answer
    backend.run(2)
    reason = "RefreshError: Google sent a sign-in answer that cannot be read"
    assert caplog.messages == [f"Message not sent: {reason}"] * 2
    assert backend.gaps("claude") == [5]
    assert not backend.telegrams


def test_a_report_is_tried_again_until_telegram_accepts_it(backend, caplog):
    caplog.set_level(logging.INFO)
    backend.telegram_status = 429
    reject_push_id(backend)
    backend.run(2)
    assert "Telegram answered HTTP 429" in caplog.text
    backend.telegram_status = 200
    backend.run(2)
    assert len(backend.telegrams) == 1
    backend.telegram_status = 500
    repair(backend, (backend.folder / "key.json").read_text())
    backend.run(2)
    backend.telegram_status = 200
    backend.run(2)
    assert backend.telegrams[1:] == ["🟢 TokenUsage: Google accepts the push ID again."]


def test_a_fault_that_was_never_told_ends_without_a_message(backend):
    backend.telegram_status = 500
    backend.results["claude"] = [REFUSED]
    backend.run(1)
    backend.telegram_status = 200
    backend.run(2)
    assert not backend.telegrams


def test_an_unreachable_telegram_leaks_nothing_and_stops_nothing(backend, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(telegram, "API", "http://127.0.0.1:1")
    reject_push_id(backend)
    backend.run(2)
    assert len(backend.requests["claude"]) == 2
    assert "Telegram message not sent: ConnectionError" in caplog.text
    for secret in ("bot-token", "chat", "phone"):
        assert secret not in caplog.text


@pytest.mark.parametrize("start", SLOW_ANSWERS)
def test_a_slow_telegram_is_stopped_at_the_limit(backend, monkeypatch, caplog, start):
    monkeypatch.setattr(telegram, "ANSWER_SECONDS", 1)
    backend.slow_answers = {"/botbot-token/sendMessage": start}
    refuse_logins(backend)
    started = time.monotonic()
    backend.run(1)
    assert time.monotonic() - started < 2
    assert "Telegram message not sent: TimeoutError" in caplog.text


@pytest.mark.parametrize("start", SLOW_ANSWERS)
@pytest.mark.parametrize("path", ["/token", "/v1/projects/example/messages:send"])
def test_a_slow_google_is_stopped_and_is_no_fault(backend, monkeypatch, caplog, path, start):
    monkeypatch.setattr(push, "ANSWER_SECONDS", 1)
    backend.slow_answers = {path: start}
    started = time.monotonic()
    backend.run(1)
    assert time.monotonic() - started < 2
    assert "Message not sent: TimeoutError: No full answer in 1 seconds" in caplog.text
    assert not backend.telegrams


@pytest.mark.parametrize("name", ["telegram-token", "telegram-chat-id"])
def test_a_missing_telegram_file_does_not_stop_the_checks(backend, name):
    (backend.folder / name).unlink()
    refuse_logins(backend)
    backend.run(2)
    assert len(backend.messages) == 2


@pytest.mark.parametrize(
    "text",
    [
        "",
        "[]",
        "{}",
        '{"told_at": [], "rejected_push_id": null}',
        '{"told_at": {"key": "now"}, "rejected_push_id": null}',
        '{"told_at": {}, "rejected_push_id": 1}',
    ],
)
def test_unreadable_faults_count_as_no_fault(backend, text):
    (backend.folder / "faults.json").write_text(text)
    refuse_logins(backend)
    backend.run(2)
    assert len(backend.messages) == 2
    assert len(backend.telegrams) == 1


def test_no_alert_goes_to_a_rejected_id(backend):
    reject_push_id(backend)
    backend.results["claude"] = [at(90.0), at(91.0), at(92.0)]
    backend.run(2)
    assert len(backend.messages) == 1
    repair(backend, (backend.folder / "key.json").read_text())
    backend.run(1)
    assert [alert["percent"] for alert in alerts(backend)] == [92.0]


def test_faults_that_cannot_be_opened_count_as_no_fault(backend, caplog):
    (backend.folder / "faults.json").mkdir()
    backend.run(1)
    assert len(backend.messages) == 1
    assert "The stored faults cannot be read" in caplog.text


def test_an_alert_is_recorded_before_a_repair_is_told(backend):
    recorded = []

    def record():
        checks = json.loads((backend.folder / "checks.json").read_text())
        recorded.append(list(checks["claude"]["alerted"]))

    key = (backend.folder / "key.json").read_text()
    reject_key(backend)
    backend.run(1)
    repair(backend, key)
    backend.on_telegram = record
    backend.results["claude"] = [at(90.0)]
    backend.run(1)
    assert recorded == [["300"]]


def test_a_refusal_later_in_the_round_cancels_the_repair(backend):
    def refuse_alerts():
        backend.status = 403 if "alert" in backend.messages[-1]["data"] else 200

    key = (backend.folder / "key.json").read_text()
    reject_key(backend)
    backend.run(1)
    repair(backend, key)
    backend.on_message = refuse_alerts
    backend.results["claude"] = [at(90.0)]
    backend.run(1)
    assert len(backend.messages) == 2
    assert len(backend.telegrams) == 1


def test_no_report_starts_after_a_stop(backend):
    def stop():
        backend.stopped = True

    key = (backend.folder / "key.json").read_text()
    reject_key(backend)
    backend.run(1)
    repair(backend, key)
    backend.on_message = stop
    backend.results["claude"] = [REFUSED]
    backend.run(1)
    assert len(backend.telegrams) == 1
    backend.on_message, backend.stopped = lambda: None, False
    backend.run(1)
    assert backend.telegrams[1:] == ["🟢 TokenUsage: Google accepts the sending key again."]


@pytest.fixture
def sign_in(backend):
    def sign_in(days, seconds=0):
        ends_at = (backend.now + days * DAY + seconds) * 1000
        login = {"claudeAiOauth": {"refreshTokenExpiresAt": ends_at}}
        (backend.folder / ".credentials.json").write_text(json.dumps(login))

    return sign_in


@pytest.mark.parametrize(("days", "warnings"), [(-1, 0), (2, 1), (5, 1), (7, 0), (20, 0)])
def test_a_claude_login_that_ends_soon_is_told_once(backend, sign_in, days, warnings):
    sign_in(days)
    backend.run(3)
    backend.now += 3600
    backend.run(3)
    assert len(backend.telegrams) == warnings


def test_the_warning_names_the_last_day(backend, sign_in):
    sign_in(2)
    backend.run(1)
    [text] = backend.telegrams
    assert text.startswith(
        "🟡 TokenUsage: The Claude login ends by 2026-12-29, maybe 3 days sooner."
    )


def test_a_renewal_does_not_repeat_the_warning_and_a_new_login_gets_its_own(backend, sign_in):
    sign_in(6)
    backend.run(1)
    backend.now += 3 * DAY
    sign_in(3, seconds=30)
    backend.run(1)
    assert len(backend.telegrams) == 1
    sign_in(28)
    backend.run(1)
    assert len(backend.telegrams) == 1
    backend.now += 23 * DAY
    backend.run(1)
    assert len(backend.telegrams) == 2


def test_a_login_that_failed_gets_no_warning(backend, sign_in):
    sign_in(2)
    refuse_logins(backend)
    backend.run(2)
    assert [text[0] for text in backend.telegrams] == ["🔴"]
