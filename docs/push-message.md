# The push message

The backend sends this message to the phone. The [app](../app) reads it. The backend and the app are released separately, so follow [the rules for a change](#change-the-format) before you change it.

There are two kinds of message, and each has its own key in the `data` of the push:

| Key | Content | When it is sent |
|---|---|---|
| `usage` | The newest reading of both providers | After every check, also while a provider fails |
| `alert` | One limit that reached 90% | Once for each window |

The value of each key is a string that holds one JSON object.

## Send a message

Use the [HTTP v1 API](https://firebase.google.com/docs/reference/fcm/rest/v1/projects.messages) of Firebase.

```json
{
  "message": {
    "fid": "PUSH_ID",
    "data": {"usage": "{\"claude\": {}, \"codex\": {}}"},
    "android": {"priority": "normal", "collapse_key": "usage"}
  }
}
```

- **`fid`** is the push ID that the app shows. The older field `token` is deprecated.
- **Never add `notification`.** With it, Android shows the message itself while the app is closed, and the widget gets nothing.
- **`usage`** has normal priority and the collapse key `usage`, so a new reading replaces an undelivered one.
- **`alert`** has high priority and no collapse key, so a reading never replaces it. Send it as a separate message. Set its `ttl` to the time until `resets_at`, such as `"7200s"`, so a phone that was off until after the reset does not show it. Without `resets_at`, set it to the length of the window, `window_minutes`, in seconds.
- **The limit is 4,096 bytes** for all of `data`. A healthy message of the backend with a full 7-day graph is about 2,250 bytes when one provider has a 5-hour limit, and about 3,200 when both have one. The largest one, with credits, failures and 100% in every hour of both providers, would be about 4,880. So the backend leaves out the [pace](#pace) of the 5-hour limits when a message is too large, and then the pace of the 7-day limits. Without any pace, the largest message is about 4,060 bytes. The backend writes the JSON without spaces, because with them that message would be about 4,760 bytes.

## Rules for every value

- A time is a whole number of seconds since 1970-01-01 UTC.
- A percent is what is used, as the provider sent it. `42.0` is 42%. The app rounds it to a whole number.
- Leave a field out when it has no value. The app reads `null` in the same way.

## `usage`

The object has one entry for each provider, `claude` and `codex`. **Every message must have both.** A newer message replaces an undelivered one, and the app ignores an older one that arrives late. An update that is only in the lost message never reaches the phone.

Some examples below show one provider, to keep them short.

```json
{
  "claude": {
    "read_at": 1798344000,
    "limits": [
      {"window_minutes": 300, "percent": 42.0, "resets_at": 1798353000},
      {"window_minutes": 10080, "percent": 31.0, "resets_at": 1798776000}
    ],
    "next_try_at": 1798344300
  },
  "codex": {
    "read_at": 1798344000,
    "limits": [
      {"window_minutes": 10080, "percent": 7.0, "resets_at": 1798862400}
    ],
    "next_try_at": 1798344300
  }
}
```

| Field | Meaning |
|---|---|
| `read_at` | The time of the last **successful** reading. The app calculates the age from it. |
| `plan` | Optional. The name of the plan at that reading, such as `Max 5x` or `Plus`. The app shows it after the name of the provider. |
| `limits` | The limits of that reading. Required with `read_at`. |
| `credits` | The [credits](#credits) of that reading. Left out when credits are not in use. |
| `failure` | Why the newest check failed. Left out when it succeeded. |
| `next_try_at` | When the backend checks this provider again. The app shows it only with a `failure`. |

### A limit

| Field | Meaning |
|---|---|
| `window_minutes` | `300` for the 5-hour limit, `10080` for the 7-day limit. The app ignores any other length. |
| `percent` | The percent used |
| `resets_at` | The reset time. Left out when the provider gives none. Then the bar shows no time. |
| `pace` | Optional. See [pace](#pace). |
| `history` | Optional. See [history](#history). The app shows it only for the 7-day limit. |

Leave out a limit that the provider did not return. The app then shows no bar for it.

### A failed check

Send the numbers of the last successful reading again, with their old `read_at`, and add `failure`:

```json
{
  "claude": {
    "read_at": 1798343100,
    "limits": [
      {"window_minutes": 10080, "percent": 31.0, "resets_at": 1798776000}
    ],
    "failure": {"kind": "rate_limited", "reason": "Claude limits how often usage can be read"},
    "next_try_at": 1798344900
  }
}
```

When the backend has no earlier numbers, leave out `read_at`, `plan`, `limits` and `credits`. The app then keeps the numbers that it has:

```json
{
  "codex": {
    "failure": {"kind": "login", "reason": "Codex refused the login"},
    "next_try_at": 1798344300
  }
}
```

`kind` is `login`, `rate_limited` or `unavailable`. The widget shows "Rate limited" for `rate_limited`, and `reason` for every other kind. Keep `reason` short, because the widget has one line for it and the next try.

### Credits

```json
{
  "claude": {
    "read_at": 1798344000,
    "limits": [
      {"window_minutes": 10080, "percent": 100.0, "resets_at": 1798776000}
    ],
    "credits": {
      "spent": {"value": "65.06", "unit": "USD"},
      "cap": {"value": "200.00", "unit": "USD"},
      "left": {"value": "34.94", "unit": "USD"},
      "total": {"value": "100.00", "unit": "USD"}
    }
  },
  "codex": {
    "read_at": 1798344000,
    "limits": [
      {"window_minutes": 10080, "percent": 100.0, "resets_at": 1798862400}
    ],
    "credits": {
      "left": {"value": "1250", "unit": "credits"}
    }
  }
}
```

| Field | Meaning |
|---|---|
| `spent`, `cap` | The amount spent, and the spending cap if there is one |
| `left`, `total` | The balance, and the total that it came from |
| `unlimited` | `true` when the credits have no limit. Left out otherwise. |
| `failure` | Why the credits could not be read, with `kind` and `reason`. The limits are still good. |

An amount has a `value`, which is a decimal number in a string, and a `unit`, which is a currency code or `credits`.

Send the credits whenever they are in use, also below 100%. The app shows a credit line only while a limit of that provider is at 100%:

| Provider | Fields | Credit line |
|---|---|---|
| `claude` | `left`, and `total` above 0 | `65% ($34.94 left of $100.00)`, with a bar of the part that is used |
| `claude` | `left`, and no `total` or a `total` of 0 | `$34.94 left` |
| `claude` | `spent` without `left` | `$65.06 spent` |
| `codex` | `left` above 0 | `1,250 credits left` |
| `codex` | `left` above 0, `spent`, and `cap` above 0 | `1,250 credits left`, with a bar of `spent` as a part of `cap` |

With any other fields, there is no credit line. When the widget shows Claude beside Codex, the first line is only `$34.94 left`, and no credit line has a bar.

### Pace

The pace of one limit, in percent per day:

```json
{
  "claude": {
    "read_at": 1798344000,
    "limits": [
      {"window_minutes": 300, "percent": 0.0},
      {
        "window_minutes": 10080,
        "percent": 30.0,
        "resets_at": 1798776000,
        "pace": {
          "recent": {"percent_per_day": 10.0, "covers_minutes": 1440, "percent_at_reset": 80.0},
          "average": {"percent_per_day": 15.0, "percent_at_reset": 105.0, "runs_out_at": 1798747200},
          "even": {"percent_per_day": 14.0}
        },
        "history": {
          "start": 1798171200,
          "step_minutes": 120,
          "percents": [0, 1.5, 2, null, 4],
          "five_hour": [[-120, 5, 12, 20, 31, 38], [180, 0, 24, 55]]
        }
      }
    ]
  }
}
```

| Field | Meaning |
|---|---|
| `recent` | The rise over the last seventh of the window |
| `average` | The percent used, divided by the time since the window began |
| `even` | The pace that uses exactly the rest by the reset |
| `percent_per_day` | The pace |
| `covers_minutes` | The time that `recent` covers. It is shorter than a seventh of the window when there are not enough readings. |
| `percent_at_reset` | The percent at the reset if this pace continues. It can be more than 100. |
| `runs_out_at` | When the limit reaches 100% at this pace, or the time of the reading when it is already there. Left out when that is after the reset. |

`even` is required. Leave out `recent` and `average` for a window that is not in use, and `recent` while the window has only one reading.

The backend calculates the pace at the time of the reading, so a failed check does not change it. A fall in the percent changes the pace only when the next reading confirms it. Then `recent` starts again at the fall, and `covers_minutes` is shorter.

Leave out the whole `pace` in these cases:

- The limit has no `resets_at`, or that time has passed.
- The start of the window moved by more than 10 minutes, and no second reading has confirmed the new reset time. A limit at 0% still has `even`.
- The message is [too large](#send-a-message).

The app uses only the `pace` of the 7-day limit. Below the graph it shows `percent_per_day` of `recent` and `even`. When `recent` covers a full 24 hours, the graph also has a dotted line from the newest point to `percent_at_reset`. After `resets_at`, the app shows none of these. It cannot read a message where one of these numbers is missing from `recent` or `even`, or where `covers_minutes` is not from 0 to 10080.

### History

The points of the graph for the 7-day limit. The first point is at `start`, and each next one is `step_minutes` later. `percents` has one number for each point, or `null` when there is no reading for it. The list ends at the newest reading. The backend sends the highest percent that it read near each point. Send all the points of the window every time, because a phone that was off gets only the newest message.

`start` must be a time from 1970 to 9999, and `step_minutes` a number from 1 to 10080. The app cannot read a message with any other value.

`five_hour` is optional. It holds the 5-hour windows of the same week, and the app draws them as a second line. Leave it out when the reading has no 5-hour limit, so that the line goes away together with the bar, or when there are no such windows. Each window is a list of whole numbers:

- The first number is the start of the window, in minutes after `start` of the history. It is from -300 to 10080, and negative when the window began before the week.
- The next 1 to 5 numbers are the highest percent in each hour of the window. `0` means that no use was read in that hour, and the line has a gap there. The list ends at the newest hour with use.

The app cannot read a message with any other `five_hour`. In the example, the first window began 2 hours before the week and reached 38%. The app draws the drop to 0% when the window ends, 5 hours after its start.

## `alert`

```json
{"provider": "claude", "window_minutes": 300, "percent": 90.0, "resets_at": 1798353000}
```

`provider` is `claude` or `codex`. The other fields are the same as in a limit.

The app shows one notification for each message, also while it is closed. The example gives **Claude 5-hour limit: 90% used** and, below it, **Resets Sun 06:30** on a phone in UTC. The time follows the time zone and the clock style of the phone. Without `resets_at`, the notification has no second line.

The app has no rule against repeats, so send each alert once. A new alert replaces an older one for the same limit that is still on the phone.

## Build a message from a reading

[`reading.py`](../backend/tokenusage/reading.py) defines the reading of the backend. The names are the same, with these differences:

- **A failed `Reading` has the time of the failure in `read_at`.** Never send that time. Send the `read_at` of the last successful reading, or old numbers look new.
- `retry_after_seconds` is not sent. Use it to calculate `next_try_at`.
- An amount of `Decimal` becomes a string.

## What the app does with a message

- It saves the newest entry of each provider, and shows it until a newer one comes.
- It ignores a `usage` message that Google received before the last one it saved, because messages can arrive out of order.
- It ignores a message that it cannot read, and keeps what it has.
- It ignores a provider and a field that it does not know.

## Change the format

- You can add a field. An older app ignores it.
- Do not change the meaning of a field or remove a required one. Add a new field, and send both until the phone has the new app.
- Change this page in the same pull request. A unit test of the app reads every example on it.
