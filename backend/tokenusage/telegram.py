import logging
from pathlib import Path

import requests

from tokenusage.deadline import deadline

API = "https://api.telegram.org"
ANSWER_SECONDS = 20

log = logging.getLogger("tokenusage")


def send(token_file, chat_id_file, text):
    try:
        token, chat_id = (Path(file).read_text().strip() for file in (token_file, chat_id_file))
        with deadline(ANSWER_SECONDS):
            answer = requests.post(
                f"{API}/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": text},
                timeout=ANSWER_SECONDS,
            )
    except (OSError, ValueError) as error:
        log.warning("Telegram message not sent: %s", type(error).__name__)
        return False
    if answer.ok:
        log.info("Telegram message sent")
    else:
        log.warning("Telegram message not sent: Telegram answered HTTP %d", answer.status_code)
    return answer.ok
