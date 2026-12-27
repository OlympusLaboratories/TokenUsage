from functools import partial
from pathlib import Path

import requests
from google.auth.transport.requests import Request
from google.oauth2.service_account import Credentials

API = "https://fcm.googleapis.com/v1"
SCOPES = ("https://www.googleapis.com/auth/firebase.messaging",)
ANSWER_SECONDS = 20


def send(key_file, push_id_file, data, android):
    push_id = Path(push_id_file).read_text().strip()
    credentials = Credentials.from_service_account_file(key_file, scopes=SCOPES)
    credentials.refresh(partial(Request(), timeout=ANSWER_SECONDS))
    answer = requests.post(
        f"{API}/projects/{credentials.project_id}/messages:send",
        headers={"Authorization": f"Bearer {credentials.token}"},
        json={"message": {"fid": push_id, "data": data, "android": android}},
        timeout=ANSWER_SECONDS,
    )
    if not answer.ok:
        raise requests.HTTPError(f"Google answered HTTP {answer.status_code}", response=answer)
