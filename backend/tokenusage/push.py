from functools import partial

import requests
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.service_account import Credentials

from tokenusage.deadline import deadline

API = "https://fcm.googleapis.com/v1"
SCOPES = ("https://www.googleapis.com/auth/firebase.messaging",)
ANSWER_SECONDS = 20


def send(key_file, push_id, data, android):
    credentials = Credentials.from_service_account_file(key_file, scopes=SCOPES)
    with deadline(ANSWER_SECONDS):
        try:
            credentials.refresh(partial(Request(), timeout=ANSWER_SECONDS))
        except ArithmeticError, TypeError, ValueError:
            raise RefreshError("Google sent a sign-in answer that cannot be read") from None
        answer = requests.post(
            f"{API}/projects/{credentials.project_id}/messages:send",
            headers={"Authorization": f"Bearer {credentials.token}"},
            json={"message": {"fid": push_id, "data": data, "android": android}},
            timeout=ANSWER_SECONDS,
        )
    if not answer.ok:
        raise requests.HTTPError(f"Google answered HTTP {answer.status_code}", response=answer)
