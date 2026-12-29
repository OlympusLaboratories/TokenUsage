import signal
from contextlib import contextmanager

REPEAT_SECONDS = 0.1


class Expired(Exception):
    pass


def stop_alarm():
    signal.setitimer(signal.ITIMER_REAL, 0)


def expire(*_):
    stop_alarm()
    raise Expired


@contextmanager
def deadline(seconds):
    signal.signal(signal.SIGALRM, expire)
    signal.setitimer(signal.ITIMER_REAL, seconds, REPEAT_SECONDS)
    try:
        try:
            yield
        finally:
            stop_alarm()
    except Expired:
        raise TimeoutError(f"No full answer in {seconds} seconds") from None
