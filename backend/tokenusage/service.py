import json
import logging
import os
import signal
import time
from datetime import UTC, datetime
from fcntl import LOCK_EX, LOCK_NB, flock
from math import ceil
from pathlib import Path
from select import select

from google.auth.exceptions import GoogleAuthError

from tokenusage import alert, claude, codex
from tokenusage.faults import Faults
from tokenusage.history import add, add_five_hour, add_readings, is_window_of, with_history
from tokenusage.message import entry
from tokenusage.pace import with_paces
from tokenusage.reading import Failure, Reading
from tokenusage.server import serve
from tokenusage.state import save

READERS = {"claude": claude.read, "codex": codex.read}
CHECK_SECONDS = 5 * 60
LONGEST_BACKOFF_CHECKS = 3
LOCK_CHECK_SECONDS = 1
REPLACEABLE = {"priority": "normal", "collapse_key": "usage"}
MOST_MESSAGE_BYTES = 4096
PACED_WINDOWS = ("10080", "300")

log = logging.getLogger("tokenusage")


class StopSignal:
    def __init__(self):
        self.reader, writer = os.pipe()
        signal.signal(signal.SIGTERM, lambda *_: os.write(writer, b"."))

    def wait(self, seconds):
        return bool(select([self.reader], [], [], seconds)[0])

    def is_set(self):
        return self.wait(0)


def stored(checks):
    match {"alerted": {}, "history": None, "five_hour": [], "windows": {}} | checks:
        case {
            "requested_at": int() | float() | None,
            "failures": int(),
            "usage": dict(),
            "alerted": dict() as alerted,
            "history": {"start": int(), "percents": list()} | None as history,
            "five_hour": list() as five_hour,
            "windows": dict() as windows,
        } as known:
            numbers = list(alerted.values())
            whole_numbers = [each for start, percents in five_hour for each in (start, *percents)]
            for window in windows.values():
                numbers += [window["start"], window.get("next_start", 0)]
                numbers += [each for at, percent in window["readings"] for each in (at, percent)]
            has_readings = all(window["readings"] for window in windows.values())
            if history:
                numbers += [history.get("next_start", 0)]
                numbers += [percent for percent in history["percents"] if percent is not None]
            if (
                has_readings
                and all(isinstance(number, int | float) for number in numbers)
                and all(isinstance(number, int) for number in whole_numbers)
            ):
                return known
    raise ValueError


def load(file):
    never = stored({"requested_at": 0, "failures": 0, "usage": {}})
    try:
        state = json.loads(file.read_text())
        return {provider: stored(state[provider]) for provider in READERS}
    except FileNotFoundError:
        return dict.fromkeys(READERS, never)
    except LookupError, TypeError, ValueError:
        log.warning("The stored checks cannot be read")
        return dict.fromkeys(READERS, never | {"requested_at": None})


def first_wait(state):
    now = time.time()
    times = [checks["requested_at"] for checks in state.values()]
    last = now if None in times else max(times)
    return min(max(last + CHECK_SECONDS - now, 0), CHECK_SECONDS)


def read(provider):
    try:
        return READERS[provider]()
    except Exception:
        log.exception("%s: the reader stopped", provider)
        failure = Failure("unavailable", f"{provider.title()} could not be read")
        return Reading(provider, datetime.now(UTC), failure=failure)


def checks_to_wait(failure, failures):
    if failure is None:
        return 1
    backoff = 1 if failure.kind == "login" else min(failures, LONGEST_BACKOFF_CHECKS)
    return max(backoff, ceil((failure.retry_after_seconds or 0) / CHECK_SECONDS))


def is_due(usage):
    return "failure" not in usage or usage["next_try_at"] <= time.time()


def check(provider, state, file):
    before = state[provider]
    state[provider] = before | {"requested_at": None}
    save(file, state)
    reading = read(provider)
    now = time.time()
    failure = reading.failure
    failures = before["failures"] + (failure.kind != "login") if failure else 0
    wait = checks_to_wait(failure, failures) * CHECK_SECONDS
    usage = entry(reading, before["usage"], int(now + wait))
    history, five_hour, windows = (before[name] for name in ("history", "five_hour", "windows"))
    if not failure:
        history, five_hour = add(history, usage), add_five_hour(five_hour, usage)
        windows = add_readings(windows, usage)
    state[provider] = before | {
        "requested_at": now,
        "failures": failures,
        "usage": usage,
        "history": history,
        "five_hour": five_hour,
        "windows": windows,
    }
    save(file, state)
    result = f"{failure.kind}: {failure.reason}" if failure else "read"
    log.info("%s: %s. Next check in %d minutes", provider, result, wait // 60)


def facts(checks, paced_windows=PACED_WINDOWS):
    usage = with_history(checks["usage"], checks["history"], checks["five_hour"])
    return with_paces(usage, checks["windows"], paced_windows, time.time())


def message(state):
    for count in range(len(PACED_WINDOWS), -1, -1):
        usage = {name: facts(checks, PACED_WINDOWS[:count]) for name, checks in state.items()}
        text = json.dumps(usage, separators=(",", ":"))
        if len("usage" + text) <= MOST_MESSAGE_BYTES:
            break
    return text


def answer_for(checks):
    usage = facts(checks)
    if "read_at" not in usage:
        return usage
    limits = []
    for limit in usage["limits"]:
        window = checks["windows"].get(str(limit["window_minutes"]))
        readings = window["readings"] if is_window_of(limit, window) else []
        limits.append(limit | {"readings": readings})
    return usage | {"age_seconds": int(time.time()) - usage["read_at"], "limits": limits}


def answer():
    state = load(Path(os.environ["STATE_DIR"], "checks.json"))
    return {provider: answer_for(checks) for provider, checks in state.items()}


def send(name, faults, data, android):
    try:
        faults.push(data, android)
    except (OSError, ValueError, GoogleAuthError) as error:
        log.warning("%s not sent: %s: %s", name, type(error).__name__, error)
        return False
    log.info("%s sent", name)
    return True


def send_alerts(provider, state, file, faults, stopping):
    for window, quiet_until, ttl, fields in alert.due(provider, state[provider], time.time):
        if stopping.is_set():
            return
        android = {"priority": "high", "ttl": f"{ttl}s"}
        name = f"{provider}: alert for the {window}-minute limit"
        if send(name, faults, {"alert": json.dumps(fields)}, android):
            alerted = state[provider]["alerted"] | {window: quiet_until}
            state[provider] = state[provider] | {"alerted": alerted}
            save(file, state)


def check_in_rounds(stopping):
    folder, *push_files = (
        os.environ[name] for name in ("STATE_DIR", "FIREBASE_KEY_FILE", "PUSH_ID_FILE")
    )
    telegram_files = os.environ["TELEGRAM_TOKEN_FILE"], os.environ["TELEGRAM_CHAT_ID_FILE"]
    faults = Faults(Path(folder, "faults.json"), push_files, telegram_files)
    file = Path(folder, "checks.json")
    state = load(file)
    wait = first_wait(state)
    while not stopping.wait(wait):
        for provider in READERS:
            if stopping.is_set():
                return
            if is_due(state[provider]["usage"]):
                check(provider, state, file)
            else:
                log.info("%s: not checked, because it is backing off", provider)
        send("Message", faults, {"usage": message(state)}, REPLACEABLE)
        for provider in READERS:
            send_alerts(provider, state, file, faults, stopping)
        if not stopping.is_set():
            usage = {provider: checks["usage"] for provider, checks in state.items()}
            faults.report(usage)
            if "failure" not in usage["claude"]:
                faults.warn_before_claude_sign_in_ends(claude.sign_in_ends_at())
        wait = CHECK_SECONDS


def take(lock):
    try:
        flock(lock, LOCK_EX | LOCK_NB)
    except BlockingIOError:
        return False
    return True


def run(stopping):
    with Path(os.environ["STATE_DIR"], "lock").open("w") as lock:
        if not take(lock):
            log.info("Waiting until the other copy of the service stops")
        while not take(lock):
            if stopping.wait(LOCK_CHECK_SECONDS):
                return
        check_in_rounds(stopping)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stopping = StopSignal()
    serve(int(os.environ["PORT"]), answer)
    run(stopping)
