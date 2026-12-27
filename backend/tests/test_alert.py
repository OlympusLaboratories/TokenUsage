import pytest

from tokenusage.alert import due

NOW = 1_798_344_000
RESET = NOW + 7200
FIVE_HOURS = 300 * 60


def limit(percent, resets_at=RESET, window_minutes=300):
    fields = {"window_minutes": window_minutes, "percent": percent}
    return fields | ({"resets_at": resets_at} if resets_at else {})


def replay(*reads):
    alerted, alerts = {}, []
    for now, *fields in reads:
        checks = {"usage": {"limits": [limit(*fields)]}, "alerted": alerted}
        for window, quiet_until, *_ in due("claude", checks, lambda now=now: now):
            alerted = alerted | {window: quiet_until}
            alerts.append(now)
    return alerts


@pytest.mark.parametrize(("percent", "alerts"), [(89.9, []), (90.0, [NOW]), (100.0, [NOW])])
def test_an_alert_starts_at_90_percent(percent, alerts):
    assert replay((NOW, percent)) == alerts


def test_an_alert_names_the_limit_the_percent_and_the_reset_time():
    limits = [limit(42.0), limit(91.0, RESET, 10080)]
    checks = {"usage": {"limits": limits}, "alerted": {"300": RESET}}
    fields = {"window_minutes": 10080, "percent": 91.0, "resets_at": RESET}
    [(window, _, ttl, alert)] = due("codex", checks, lambda: NOW)
    assert (window, ttl, alert) == ("10080", 7200, {"provider": "codex"} | fields)


@pytest.mark.parametrize("shift", [-90, -1, 0, 1, 90])
def test_no_repeat_while_the_reset_time_shifts(shift):
    reads = [(NOW + 300, 92.0), (NOW + 600, 100.0), (NOW + 7199, 100.0), (NOW + 7201, 100.0)]
    shifted = [(now, percent, RESET + shift) for now, percent in reads]
    assert replay((NOW, 90.0), *shifted) == [NOW]


def test_no_repeat_after_a_reading_that_drops_and_comes_back():
    dropped = (NOW + 300, 0.0, NOW + 300 + FIVE_HOURS)
    assert replay((NOW, 93.0), dropped, (NOW + 600, 93.0)) == [NOW]


def test_90_percent_alerts_again_after_the_reset():
    following = RESET + FIVE_HOURS
    reads = [(RESET + 60, 3.0, following), (RESET + 9000, 90.0, following)]
    assert replay((NOW, 90.0), *reads, (RESET + 9300, 95.0, following)) == [NOW, RESET + 9000]


def test_a_window_that_replaces_the_old_one_early_alerts():
    assert replay((NOW, 90.0), (NOW + 3600, 90.0, RESET + 4800)) == [NOW, NOW + 3600]


def test_without_a_reset_time_the_alert_counts_for_one_window():
    after = NOW + FIVE_HOURS + 900
    reads = [(now, 95.0, None) for now in (NOW, NOW + 300, NOW + FIVE_HOURS - 1, after)]
    assert replay(*reads) == [NOW, after]


def test_an_estimated_end_does_not_hide_the_next_window():
    following = NOW + 60 + FIVE_HOURS
    assert replay((NOW, 90.0, None), (NOW + 9000, 90.0, following)) == [NOW, NOW + 9000]


def test_a_reset_time_that_comes_and_goes_does_not_repeat():
    assert replay((NOW, 90.0), (NOW + 300, 91.0, None), (NOW + 600, 92.0)) == [NOW]
    assert replay((NOW, 90.0, None), (NOW + 300, 91.0), (NOW + 600, 92.0, None)) == [NOW]


def test_a_window_that_ended_does_not_alert():
    assert replay((RESET, 95.0), (RESET + 900, 95.0)) == []


def test_the_old_numbers_of_a_failed_read_do_not_alert():
    failure = {"kind": "login", "reason": "Claude refused the login"}
    usage = {"limits": [limit(95.0)], "failure": failure}
    assert list(due("claude", {"usage": usage, "alerted": {}}, lambda: NOW)) == []
