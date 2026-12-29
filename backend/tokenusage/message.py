def present(fields):
    return {name: value for name, value in fields.items() if value is not None}


def seconds(time):
    return int(time.timestamp()) if time else None


def failure_fields(failure):
    return failure and {"kind": failure.kind, "reason": failure.reason}


def amount_fields(amount):
    return amount and {"value": f"{amount.value:f}", "unit": amount.unit}


def limit_fields(limit):
    return present(
        {
            "window_minutes": limit.window_minutes,
            "percent": limit.percent,
            "resets_at": seconds(limit.resets_at),
        }
    )


def credit_fields(credits):
    return credits and present(
        {
            "spent": amount_fields(credits.spent),
            "cap": amount_fields(credits.cap),
            "left": amount_fields(credits.left),
            "total": amount_fields(credits.total),
            "unlimited": credits.unlimited or None,
            "failure": failure_fields(credits.failure),
        }
    )


def entry(reading, previous, next_try_at):
    if reading.failure:
        failure = failure_fields(reading.failure)
        return previous | {"failure": failure, "next_try_at": next_try_at}
    return present(
        {
            "read_at": seconds(reading.read_at),
            "plan": reading.plan,
            "limits": [limit_fields(limit) for limit in reading.limits],
            "credits": credit_fields(reading.credits),
            "next_try_at": next_try_at,
        }
    )
