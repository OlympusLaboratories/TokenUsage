import json
import time

from send_test_messages import HOUR, access_token, send


def main():
    token = access_token()
    project = input("Firebase project ID: ").strip()
    push_id = input("Push ID from the app: ").strip()
    input("\nSwipe the app away on the phone. Do not use Force stop. Press Enter to send.")
    resets_at = int(time.time()) + 2 * HOUR
    alert = {"provider": "claude", "window_minutes": 300, "percent": 90.0, "resets_at": resets_at}
    data = {"alert": json.dumps(alert)}
    send(project, push_id, token, data, {"priority": "high", "ttl": f"{2 * HOUR}s"})
    clock = time.strftime("%a %H:%M", time.localtime(resets_at))
    print(
        "Sent. The phone must show one notification:\n"
        "Claude 5-hour limit: 90% used\n"
        f"Resets {clock}\n"
        "This time is in the time zone of the computer. The phone shows it in its own time zone and clock style."
    )


if __name__ == "__main__":
    main()
