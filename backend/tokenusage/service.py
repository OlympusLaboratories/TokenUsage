import json
import logging
import os
import signal
import time
from datetime import UTC, datetime
from math import ceil
from pathlib import Path
from select import select

from google.auth.exceptions import GoogleAuthError

from tokenusage import alert, claude, codex, push
from tokenusage.message import entry
from tokenusage.reading import Failure, Reading

READERS = {"claude": claude.read, "codex": codex.read}
CHECK_SECONDS = 5 * 60
LONGEST_BACKOFF_CHECKS = 3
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
    match {"alerted": {}} | checks:
        case {
            "requested_at": int() | float() | None,
            "failures": int(),
            "usage": dict(),
            "alerted": dict(),
        } as known:
            return known
    raise ValueError


def load(file):
    never = {"requested_at": 0, "failures": 0, "usage": {}, "alerted": {}}
    try:
        state = json.loads(file.read_text())
        return {provider: stored(state[provider]) for provider in READERS}
    except FileNotFoundError:
        return dict.fromkeys(READERS, never)
    except LookupError, TypeError, ValueError:
        log.warning("The stored checks cannot be read")
        return dict.fromkeys(READERS, never | {"requested_at": None})


def save(file, state):
    new = file.with_suffix(".new")
    with new.open("w") as out:
        json.dump(state, out)
        out.flush()
        os.fsync(out.fileno())
    new.replace(file)
    folder = os.open(file.parent, os.O_RDONLY)
    os.fsync(folder)
    os.close(folder)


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
    state[provider] = before | {"requested_at": now, "failures": failures, "usage": usage}
    save(file, state)
    result = f"{failure.kind}: {failure.reason}" if failure else "read"
    log.info("%s: %s. Next check in %d minutes", provider, result, wait // 60)


def send(name, push_files, data, android):
    try:
        push.send(*push_files, data, android)
    except (OSError, ValueError, GoogleAuthError) as error:
        log.warning("%s not sent: %s: %s", name, type(error).__name__, error)
        return False
    log.info("%s sent", name)
    return True


def send_alerts(provider, state, file, push_files, stopping):
    for window, quiet_until, ttl, fields in alert.due(provider, state[provider], time.time):
        if stopping.is_set():
            return
        android = {"priority": "high", "ttl": f"{ttl}s"}
        name = f"{provider}: alert for the {window}-minute limit"
        if send(name, push_files, {"alert": json.dumps(fields)}, android):
            alerted = state[provider]["alerted"] | {window: quiet_until}
            state[provider] = state[provider] | {"alerted": alerted}
            save(file, state)


def run(stopping):
    folder, *push_files = (
        os.environ[name] for name in ("STATE_DIR", "FIREBASE_KEY_FILE", "PUSH_ID_FILE")
    )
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
        usage = {provider: checks["usage"] for provider, checks in state.items()}
        send("Message", push_files, {"usage": json.dumps(usage)}, REPLACEABLE)
        for provider in READERS:
            send_alerts(provider, state, file, push_files, stopping)
        wait = CHECK_SECONDS


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(StopSignal())
