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
from tokenusage.history import add, add_five_hour, with_history
from tokenusage.message import entry
from tokenusage.reading import Failure, Reading
from tokenusage.state import save

READERS = {"claude": claude.read, "codex": codex.read}
CHECK_SECONDS = 5 * 60
LONGEST_BACKOFF_CHECKS = 3
LOCK_CHECK_SECONDS = 1
REPLACEABLE = {"priority": "normal", "collapse_key": "usage"}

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
    match {"alerted": {}, "history": None, "five_hour": []} | checks:
        case {
            "requested_at": int() | float() | None,
            "failures": int(),
            "usage": dict(),
            "alerted": dict() as alerted,
            "history": {"start": int(), "percents": list()} | None as history,
            "five_hour": list() as windows,
        } as known:
            numbers = list(alerted.values())
            whole_numbers = [each for start, percents in windows for each in (start, *percents)]
            if history:
                numbers += [history.get("next_start", 0)]
                numbers += [percent for percent in history["percents"] if percent is not None]
            if all(isinstance(number, int | float) for number in numbers) and all(
                isinstance(number, int) for number in whole_numbers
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
    history, five_hour = before["history"], before["five_hour"]
    if not failure:
        history, five_hour = add(history, usage), add_five_hour(five_hour, usage)
    state[provider] = before | {
        "requested_at": now,
        "failures": failures,
        "usage": usage,
        "history": history,
        "five_hour": five_hour,
    }
    save(file, state)
    result = f"{failure.kind}: {failure.reason}" if failure else "read"
    log.info("%s: %s. Next check in %d minutes", provider, result, wait // 60)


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
        usage = {
            provider: with_history(checks["usage"], checks["history"], checks["five_hour"])
            for provider, checks in state.items()
        }
        message = json.dumps(usage, separators=(",", ":"))
        send("Message", faults, {"usage": message}, REPLACEABLE)
        for provider in READERS:
            send_alerts(provider, state, file, faults, stopping)
        if not stopping.is_set():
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
    run(StopSignal())
