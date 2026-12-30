import signal
import time
from contextlib import suppress

import pytest

from tokenusage.deadline import deadline


def test_code_that_goes_on_after_a_network_error_is_stopped_too():
    with pytest.raises(TimeoutError), deadline(1):
        for _ in range(3):
            with suppress(OSError):
                time.sleep(5)


def test_a_lost_alarm_comes_again():
    def lose_one_alarm(*_):
        signal.signal(signal.SIGALRM, expire)

    with pytest.raises(TimeoutError), deadline(1):
        expire = signal.signal(signal.SIGALRM, lose_one_alarm)
        time.sleep(5)
