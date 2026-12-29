import json
import logging
import time
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import requests
from google.auth.exceptions import GoogleAuthError, RefreshError

from tokenusage import push, telegram
from tokenusage.state import save

REPEAT_SECONDS = 60 * 60
SIGN_IN_WARNING_SECONDS = 6 * 24 * 60 * 60
NO_NUMBERS = "The widget gets no new numbers."
REJECTED_PUSH_ID = (
    f"Google rejected the push ID. {NO_NUMBERS} Copy the ID from the app and store it again."
)

log = logging.getLogger("tokenusage")


def stored(state):
    match state:
        case {"told_at": dict() as told_at, "rejected_push_id": str() | None}:
            if all(isinstance(at, int | float) for at in told_at.values()):
                return state
    raise ValueError


def load(file):
    try:
        return stored(json.loads(file.read_text()))
    except FileNotFoundError:
        pass
    except OSError, ValueError:
        log.warning("The stored faults cannot be read")
    return {"told_at": {}, "rejected_push_id": None}


def google_code(error):
    try:
        details = error.response.json()["error"]["details"]
        return next(detail["errorCode"] for detail in details if "errorCode" in detail)
    except AttributeError, LookupError, StopIteration, TypeError, ValueError:
        return None


def is_rejected_key(error):
    match error:
        case requests.HTTPError():
            return error.response.status_code in (401, 403)
        case RefreshError():
            return isinstance(error.args[-1], dict) and not error.retryable
        case requests.RequestException():
            return False
    return isinstance(error, ValueError)


class Faults:
    def __init__(self, file, push_files, telegram_files):
        self.file = file
        self.key_file, self.push_id_file = push_files
        self.telegram_files = telegram_files
        self.state = load(file)
        self.told_at = self.state["told_at"]
        self.accepted = False

    def tell(self, name, text, repeat_seconds):
        now = time.time()
        if 0 <= now - self.told_at.get(name, 0) < repeat_seconds:
            return
        if telegram.send(*self.telegram_files, text):
            self.told_at[name] = now
            save(self.file, self.state)

    def broken(self, name, text):
        self.tell(name, f"🔴 TokenUsage: {text}", REPEAT_SECONDS)

    def warn_before_claude_sign_in_ends(self, ends_at):
        if ends_at and 0 < ends_at - time.time() <= SIGN_IN_WARNING_SECONDS:
            day = datetime.fromtimestamp(ends_at, UTC).date()
            text = f"The Claude login ends by {day}, maybe 3 days sooner. Sign in to Claude again."
            self.tell("claude_sign_in", f"🟡 TokenUsage: {text}", SIGN_IN_WARNING_SECONDS)

    def works(self, name, text):
        if name in self.told_at and telegram.send(*self.telegram_files, f"🟢 TokenUsage: {text}"):
            del self.told_at[name]
            save(self.file, self.state)

    def push(self, data, android):
        self.accepted = False
        push_id = Path(self.push_id_file).read_text().strip()
        fingerprint = sha256(push_id.encode()).hexdigest()
        if fingerprint == self.state["rejected_push_id"]:
            self.broken("push_id", REJECTED_PUSH_ID)
            raise ValueError("Google rejected this push ID before")
        try:
            push.send(self.key_file, push_id, data, android)
        except (OSError, ValueError, GoogleAuthError) as error:
            self.check_refusal(error, fingerprint)
            raise
        self.accepted = True

    def check_refusal(self, error, fingerprint):
        code = google_code(error)
        if code == "UNREGISTERED":
            self.state["rejected_push_id"] = fingerprint
            if "push_id" in self.told_at:
                self.told_at["push_id"] = 0
            save(self.file, self.state)
            self.broken("push_id", REJECTED_PUSH_ID)
        elif is_rejected_key(error):
            reason = f" ({code})" if code else ""
            text = f"Google rejected the sending key{reason}. {NO_NUMBERS} Store a working key."
            self.broken("key", text)

    def report(self, usage):
        if self.accepted:
            self.works("key", "Google accepts the sending key again.")
            self.works("push_id", "Google accepts the push ID again.")
        for provider, entry in usage.items():
            name = provider.title()
            if "failure" not in entry:
                self.works(provider, f"The {name} login works again.")
            elif entry["failure"]["kind"] == "login":
                self.broken(provider, f"{entry['failure']['reason']}. Sign in to {name} again.")
