# Backend image

An arm64 image with the official `claude` and `codex` programs, a usage reader for each, and a service
that sends the readings to the phone and [gives them to other programs](#ask-for-the-facts). Each program keeps its login on the `/logins` volume, never in the
image.

## Build and start

```sh
docker build --platform linux/arm64 -t tokenusage-backend backend
docker run -d --name tokenusage-logins --init -v tokenusage-logins:/logins tokenusage-backend sleep infinity
```

Without another command, the image runs the [service](#run-the-service). `sleep infinity` keeps the
container open for the sign-in instead.

Docker copies `/logins/claude`, `/logins/codex` and `/logins/state` into a new named volume. On any other
kind of volume, the service creates the missing folders when it starts. User 1000 must be able to write to
that volume.

A named volume from an older image has no `/logins/state`, and user 1000 cannot create it there. Add it once:

```sh
docker exec -u root tokenusage-logins install -d -m 700 -o tokenusage -g tokenusage /logins/state
```

## Sign in

Sign in inside the container. Never copy a login file from another machine.

1. Sign in to Claude. Open the link in a browser, then paste the code that the browser shows.

   ```sh
   docker exec -it tokenusage-logins claude auth login
   ```

2. Turn on device-code login in the ChatGPT security settings.
3. Sign in to Codex. Open the link in a browser, then enter the code that the terminal shows.

   ```sh
   docker exec -it tokenusage-logins codex login --device-auth
   ```

4. See when the Claude login ends. Sign in again before the first of the two dates, because use
   does not extend the login. The service [warns you](#before-the-claude-login-ends) about 3 days before
   that date.

   ```sh
   docker exec tokenusage-logins claude auth status --text
   ```

## Run the service

The service reads both usages about every 5 minutes. After each round it sends one
[message](../docs/push-message.md) with both providers to the phone, and
[one alert](#when-the-service-sends-an-alert) for each limit that reached 90%.

1. Make the folder `~/tokenusage-secrets`, outside this repository. Put four files in it that user 1000 can
   read:
   - `key.json`: the JSON key of a Google service account that can send messages in the Firebase project
   - `push-id`: the push ID that the app shows
   - `telegram-token`: the token of the Telegram bot that [reports a fault](#when-something-is-broken)
   - `telegram-chat-id`: the ID of the chat that gets the reports
2. [Sign in](#sign-in) to both providers.
3. Start the service.

   ```sh
   docker run -d --name tokenusage --init -v tokenusage-logins:/logins \
     -v ~/tokenusage-secrets:/secrets:ro \
     -e FIREBASE_KEY_FILE=/secrets/key.json -e PUSH_ID_FILE=/secrets/push-id \
     -e TELEGRAM_TOKEN_FILE=/secrets/telegram-token -e TELEGRAM_CHAT_ID_FILE=/secrets/telegram-chat-id \
     tokenusage-backend
   ```

4. Read the log. Each round shows one line for each provider, then `Message sent`.

   ```sh
   docker logs -f tokenusage
   ```

**While the service runs, never start a reader by hand, and never start a second copy of the service on
another volume.** The service does not know about those reads, so a provider can be asked twice within 5
minutes. A second copy on the same volume reads nothing until the first one stops.

To stop the service, give it time to finish a read. A forced stop can lose the Codex login.

```sh
docker stop -t 210 tokenusage
```

### Settings

| Variable | Value |
|---|---|
| `FIREBASE_KEY_FILE` | The path of the sending key. The Firebase project is the project of this key. |
| `PUSH_ID_FILE` | The path of the file with the push ID |
| `TELEGRAM_TOKEN_FILE` | The path of the file with the bot token |
| `TELEGRAM_CHAT_ID_FILE` | The path of the file with the chat ID |
| `STATE_DIR` | The folder for the stored state. The image sets it to `/logins/state`. |
| `PORT` | The port that [answers requests](#ask-for-the-facts). The image sets it to `8080`. |

The service reads a file again each time it needs it, so a new key, push ID, token or chat ID needs no
restart. It does not start when a variable is missing.

### When the service reads

- **After a good read**, the next read is 5 minutes after the end of the round.
- **After a failed read**, the provider waits 5, then 10, then 15 minutes. A longer `Retry-After` wins,
  rounded up to a multiple of 5 minutes. A `Retry-After` of more than 1 day is not used. A good read
  returns to 5 minutes. The other provider is not affected.
- **After a `login` failure**, the provider waits 5 minutes. The number of earlier failures stays the same.
- **When only the credits fail**, the read is a good read. A `Retry-After` for the credits is not used.
- **While a provider waits**, every message still has its last numbers, the reason and the next try.
- **When Google refuses the message with both providers**, the log shows `Message not sent` with the reason.
  The service does not send that message again. The next round sends newer numbers,
  unless Google [rejected the push ID](#when-something-is-broken).
- **When Google or Telegram needs more than 20 seconds for a send**, the log shows `not sent`, and the
  service goes on. An alert or a Telegram message can then arrive twice.
- **After a restart**, the service waits for the rest of the 5 minutes. It waits the full 5 minutes if it
  was killed during a read, or if it cannot read its state.
- **While an old copy finishes a read**, for example after a pod delete, the new copy waits until the old one
  stops. Then it loads the state and starts to [answer requests](#ask-for-the-facts). The log shows
  `Waiting until the other copy of the service stops`.

`checks.json` in `STATE_DIR` holds the time of the last request, the number of failures, the last numbers,
the last alert of each limit, the [history](#the-history-of-the-7-day-limit), the
[5-hour windows](#the-5-hour-windows) and the [readings](#the-readings-and-the-pace), for each provider. When the service cannot write this file, it stops
before it reads.

`lock` in `STATE_DIR` is an empty file. Only the copy of the service that locks it reads the providers. Never
delete it while the service runs, because a second copy could then run at the same time.

### The history of the 7-day limit

The service keeps one point for every 2 hours of the current 7-day window, and sends the points as
[`history`](../docs/push-message.md#history). A point is the highest percent that was read near it.

- **A new window starts a new history.** The service waits for a second reading with the new reset time,
  because one reading can be wrong. Until then, the message has no history if the
  start of the window moved by more than 2 hours. A reset time that shifts by 10 minutes or less changes
  nothing.
- **When the provider gives no reset time**, the reading adds no point, and the message has no history.

### The 5-hour windows

The service keeps the newest 35 windows of the 5-hour limit, which is a full week. It sends the windows of the
current week as [`five_hour`](../docs/push-message.md#history), inside the history of the 7-day limit. Without
that history, or when the last good reading has no 5-hour limit, the message has no 5-hour windows.

- **A window begins 5 hours before its reset time.** For each of its 5 hours, the service keeps the highest
  percent, as a whole number.
- **Another reset time starts a new window**, when it differs by more than 10 minutes.
- **A reading of 0%, without a reset time or without the limit adds nothing.** So one wrong reading of 0% does
  not look like a reset, and a provider that never had a 5-hour limit has no windows.
- **When the limit goes away**, for example after a change of plan, the service keeps the stored windows. If the
  limit comes back in the same week, the message has them again.

### The readings and the pace

For each limit, the service keeps the readings of the current window, and calculates the
[pace](../docs/push-message.md#pace) from them. Every message has the pace, except in the cases listed there.
A limit at 0% keeps its pace while a new reset time is not confirmed, because that pace needs no earlier
readings.

- **A reading between two equal ones is not kept**, because it adds nothing. So a week has about 200 readings
  or fewer when the percents are whole numbers.
- **A fall in the percent counts only when the next reading confirms it.** If the next reading is as high as
  before, the service forgets the fall. If not, it forgets the readings before the fall.
- **A new window starts with no readings**, after a second reading with the new reset time, as for the
  history.
- **When the clock goes back**, a new reading removes the readings that are not earlier.
- **The recent pace covers the last seventh of the window**, 24 hours or about 43 minutes. The percent at the
  start of that time is on a straight line between the two readings around it. The pace covers less time when
  the window or its readings are shorter, for example on the first day after an update from a version without
  these readings.

### When the service sends an alert

The service sends an alert after a good read that shows a limit at 90% or more, also on the first run. The
old numbers of a failed read and credits never cause an alert.

- **Each window gets one alert**, also after a restart or at 100%. The service remembers the reset time of
  the alert. It sends the next one only when the reset time is more than 10 minutes later, because a reset
  time can shift between reads.
- **When the provider gives no reset time**, the alert counts for one full window, 5 hours or 7 days.
- **When Google refuses an alert**, the log shows `not sent` with the limit and the reason. The service tries
  again after the next good read. If Google accepted the alert but its answer was lost, the phone gets the
  alert twice.

### When something is broken

The service sends a Telegram message for each of these faults:

| The message says | What to do |
|---|---|
| Google rejected the push ID | Copy the push ID from the app and store it. Until the ID changes, the service sends nothing to the phone. It never sends to the rejected ID again. |
| Google rejected the sending key | Store a key that works, and check that its account can send messages in the Firebase project. With `SENDER_ID_MISMATCH`, the push ID and the key belong to different Firebase projects. |
| Claude or Codex has no login, or refused it | [Sign in](#sign-in) again. In the cluster, [sign in inside the pod](#sign-in-inside-the-pod). |

- **While a fault remains**, the message comes again after an hour, not sooner. A restart does not repeat it.
- **After the repair**, one message says that it works again. For the push ID and the key, that is when Google
  accepts a message. For a login, it is after the next good read.
- **A rate limit or an outage** sends no Telegram message, and does not count as a repair.
- **When Telegram does not accept a message**, the log shows `Telegram message not sent`. The service tries
  again in the next round.

`faults.json` in `STATE_DIR` holds the time of the last message for each fault and of the last
[login warning](#before-the-claude-login-ends), and a SHA-256 hash of the rejected push ID. When the service
cannot read this file, it starts with no known fault.

To send to a rejected push ID again, delete `faults.json` and restart the service at once.

### Before the Claude login ends

The Claude login ends 25 to 28 days after the sign-in. The service sends one Telegram message 6 days before
the last possible date, which is about 3 days before the first. Then [sign in](#sign-in) to Claude again. In
the cluster, [sign in inside the pod](#sign-in-inside-the-pod).

- **Each login gets one warning**, also after a restart. When Telegram does not accept it, the service tries
  again in the next round.
- **The warning comes only after a good read.** A login that already failed gets the
  [fault message](#when-something-is-broken) instead.
- **When the login file holds no end date**, there is no warning. The fault message still comes when the
  login stops working.
- **Codex gets no warning**, because it does not show when its login ends.

## Ask for the facts

`GET /usage` on `PORT` gives the newest facts as JSON. It reads `checks.json` and never asks a provider. There
is no other page, no token and no advice about what to do.

```sh
docker exec tokenusage python -c 'from urllib.request import urlopen; print(urlopen("http://localhost:8080/usage").read().decode())'
```

The answer has the format of the [message to the phone](../docs/push-message.md#usage), with every pace and
these two fields more:

| Field | Meaning |
|---|---|
| `age_seconds` | The time since `read_at`. Each provider has it, unless there was no good reading yet. |
| `readings` | The [stored readings](#the-readings-and-the-pace) of the current window of a limit, as a list of a time and a percent. It is empty while a new reset time is not confirmed. The last one can be a fall that is not confirmed. |

```json
{
  "claude": {
    "read_at": 1798344000,
    "age_seconds": 42,
    "plan": "Max 5x",
    "limits": [
      {
        "window_minutes": 10080,
        "percent": 30.0,
        "resets_at": 1798776000,
        "pace": {
          "recent": {"percent_per_day": 10.0, "covers_minutes": 1440, "percent_at_reset": 80.0},
          "average": {"percent_per_day": 15.0, "percent_at_reset": 105.0, "runs_out_at": 1798747200},
          "even": {"percent_per_day": 14.0}
        },
        "readings": [[1798257600, 20.0], [1798344000, 30.0]]
      }
    ],
    "next_try_at": 1798344300
  },
  "codex": {
    "failure": {"kind": "login", "reason": "Codex refused the login"},
    "next_try_at": 1798344300
  }
}
```

This example has no `history`, to keep it short.

## Run it in the cluster

The [chart](chart) runs one copy of the service in the namespace `token-usage`. The logins,
`checks.json` and `faults.json` are on the volume `token-usage-logins`, which stays when the chart is removed.

The namespace needs the image pull secret `homelab-pull-secret` and access to the secret store
`homelab-secret-manager`. The chart reads these entries from that store:

| Entry | Value |
|---|---|
| `token-usage-fcm-key` | The JSON key that sends the messages |
| `token-usage-push-id` | The push ID that the app shows |
| `token-usage-telegram-token` | The token of the Telegram bot that [reports a fault](#when-something-is-broken) |
| `token-usage-telegram-chat-id` | The ID of the chat that gets the reports |

The pod does not start until every entry has a value. A changed value reaches the service in about an hour,
without a restart.

### Let another namespace ask for the facts

The Service `token-usage` in the namespace `token-usage` passes port 8080 to the pod. The chart gives it no
public address. Its [traffic rule](chart/templates/networkpolicy.yaml) lets no other pod in.

To allow one namespace, add these lines to the `spec` of that rule in a pull request. Replace `NAMESPACE` with
the name of that namespace.

```yaml
  ingress:
    - from:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: NAMESPACE
      ports:
        - port: 8080
```

Never leave out `from`, because the rule then allows everybody.

**The rule stops pods only.** It does not stop a program that runs on the node of the pod, or a pod there that
uses the network of the node.

### Sign in inside the pod

Use a computer where `kubectl` reaches the cluster. Do the same steps when a login ends, or only step 2
when Telegram warns that the Claude login ends soon. The service keeps running.

1. Check that the pod shows `Running`.

   ```sh
   kubectl get pods -n token-usage
   ```

2. Sign in to Claude. Open the link in a browser, then paste the code that the browser shows.

   ```sh
   kubectl exec -n token-usage -it deploy/token-usage -- claude auth login
   ```

3. Turn on device-code login in the ChatGPT security settings.
4. Sign in to Codex. Open the link in a browser, then enter the code that the terminal shows.

   ```sh
   kubectl exec -n token-usage -it deploy/token-usage -- codex login --device-auth
   ```

5. Read the log. Within about 5 minutes it shows `claude: read` and `codex: read`, then `Message sent`.

   ```sh
   kubectl logs -n token-usage -f deploy/token-usage
   ```

**Never delete the pod with `--force`.** A forced stop can lose the Codex login. A normal stop gives the
service 210 seconds to finish a read.

## Publish

[`backend-publish.yml`](../.github/workflows/backend-publish.yml) runs on every merge to `main` that changes
`backend/`. After the [checks](#check-a-change) pass, it publishes an arm64 image, `token-usage-backend`, and
the chart, `token-usage`. A version tag for the app does not start it.

Both get the version `0.1.<run number>`, and each chart names its image by digest. A cluster that
follows the newest chart restarts the service after each publish. Never rename the workflow file: the run
number would start at 1 again, and the new charts would look older than the published ones. Never rerun a publish
run that succeeded: the same version would get a new image, and the registry can delete the old one while the
cluster still uses it. To publish again, merge a new change.

The workflow signs in to Google without a stored key. It needs three GitHub secrets. They are not keys, but
the log of a public repository is public, and GitHub hides only secrets in it. To set them, open the
Terraform folder that creates the publish account, and prepare it with `terraform init`. Then run these
commands:

```sh
terraform output -raw artifact_registry_url | gh secret set BACKEND_REGISTRY -R OlympusLaboratories/TokenUsage
```

```sh
terraform output -raw wif_provider | gh secret set GCP_WORKLOAD_IDENTITY_PROVIDER -R OlympusLaboratories/TokenUsage
```

```sh
terraform output -raw service_account_email | gh secret set GCP_SERVICE_ACCOUNT -R OlympusLaboratories/TokenUsage
```

If a secret is missing, the run fails and publishes nothing.

## Read the usage

Do this only while the service does not run. Read each usage at most once every 5 minutes.

Claude:

```sh
docker exec tokenusage-logins python -m tokenusage.claude
```

Codex:

```sh
docker exec tokenusage-logins python -m tokenusage.codex
```

A Codex read takes about 5 seconds, because Codex needs that long to stop. If Codex hangs, the read can
take 2 minutes. If Claude hangs, the read can take 3 minutes.

## What a reading contains

[`reading.py`](tokenusage/reading.py) defines the reading that every provider's reader returns.

| Field | Meaning |
|---|---|
| `provider` | `claude` or `codex` |
| `read_at` | The time of the reading, in UTC |
| `limits` | The 5-hour and 7-day limits only, each when the provider returned it. Limits for a single model are left out. An entry has `window_minutes` (300 or 10080), `percent` as the provider sent it, and `resets_at`, which is empty when the provider gives no reset time. |
| `credits` | Empty when credits are not in use. For Claude, that means that extra usage is off. For Codex, it means that the account has no credits and no spending cap. |
| `credits.spent`, `credits.cap` | The amount spent, and the spending cap if there is one |
| `credits.left`, `credits.total` | The balance, and the total that it came from. Each is empty when it is not known. Codex never sends a total. |
| `credits.unlimited` | True when Codex says that the credits have no limit. Then `left` is empty. Always false for Claude. |
| `credits.failure` | Why the credits could not be read. The limits are still good. |
| `failure` | Why the whole read failed. Then `limits`, `credits` and `plan` are empty. |
| `plan` | The name of the plan. For Claude, it comes from the login file, so after a change of plan the old name can stay until the next sign-in. For Codex, it comes with the limits and has the name that Codex shows. Empty when the plan is not known. |

An amount has a `value` and a `unit`, such as `USD` or `credits`.

A failure has a `kind`, a short `reason` and `retry_after_seconds`:

- `login`: there is no login, it ended and was not renewed, or the provider refused it.
- `rate_limited`: the provider answered 429.
- `unavailable`: there was no answer, the answer cannot be read, or it was another error. An HTTP 403 is
  `login` for Claude and `unavailable` for Codex, because Codex treats only 401 as a refused login.

For Claude, `retry_after_seconds` holds the wait in seconds when an HTTP error other than 401 and 403 has a
`Retry-After` of 1 day at most, as seconds or as a date. It is always empty for Codex, which does not pass it
on. The reader never tries again by itself.

## Compare the readers with the providers' own pages

Do steps 4 to 6 for one provider at a time, within one minute, while nothing else uses that account.

1. Build the image from the root of the repository.

   ```sh
   docker build --platform linux/arm64 -t tokenusage-backend backend
   ```

2. Create the container again from the new image. The logins stay on the volume. The first command
   reports an error when there is no old container. Ignore it.

   ```sh
   docker rm -f tokenusage-logins
   docker run -d --name tokenusage-logins --init -v tokenusage-logins:/logins tokenusage-backend sleep infinity
   ```

3. [Sign in](#sign-in), unless the volume already holds the login.
4. Run the reader.

   For Claude:

   ```sh
   docker exec tokenusage-logins python -m tokenusage.claude
   ```

   For Codex:

   ```sh
   docker exec tokenusage-logins python -m tokenusage.codex
   ```

5. Open the usage page of [Claude](https://claude.ai/settings/usage) or
   [Codex](https://chatgpt.com/settings/usage) in the browser that you used to sign in, so that both
   show the same account.
6. Compare each `percent` with the page. `percent` is what is used, and `42.0` is the same as 42%. If
   the page shows what is left, subtract its number from 100 first. If the reader shows a fraction, such
   as `42.6`, write down both numbers.

## Keep the logins fresh

- **Claude:** no command is needed. The reader runs `claude doctor` before a read when the access
  token has ended. As far as measured, an earlier run does not renew the login. Claude's guide does not
  promise this renewal, so a login that is not renewed gives a `login` failure. By that guide, the
  command starts no session, so it needs no model.

- **Codex:** no command is needed. By its source code, Codex 0.180.0 renews the login during a usage
  read when the access token has 5 minutes or less left. A forced stop during a renewal can lose the
  login, so the reader closes the connection and gives Codex 60 seconds to stop before it forces it.

## Check a restart

Delete the container and create it again on the same volume. Then read each usage again.

```sh
docker rm -f tokenusage-logins
docker run -d --name tokenusage-logins --init -v tokenusage-logins:/logins tokenusage-backend sleep infinity
```

## Check a change

You need Python 3.14. Run these commands in `backend/`:

```sh
python3.14 -m venv .venv
. .venv/bin/activate
pip install --group dev
ruff check .
ruff format --check .
pytest
```

Check the chart with Helm:

```sh
helm lint --strict chart --set image=test
helm template token-usage chart --set image=test
```

[`backend-ci.yml`](../.github/workflows/backend-ci.yml) runs the same checks on every pull request.
They need no login and no key.

## What was measured

Measured on 26 and 27 December 2026 (UTC) with Claude Code 2.1.358 and Codex 0.180.0, in Docker
29.2.1 on an Apple Silicon Mac.

| | Claude | Codex |
|---|---|---|
| Access token lasts | 8 hours | 10 days |
| Login ends | Between 2027-01-20 and 2027-01-23, 25 to 28 days after the sign-in | Not shown by Codex |
| Renewal | `claude doctor`, observed once, after a real expiry | **Forced, not observed at a real expiry** |
| Usage after a restart and after a new container | Returned, no new sign-in | Returned, no new sign-in |
| Usage reads in 8 hours, one every 5 minutes | No 429, so no `Retry-After` | No 429 |
| Peak memory of one run | 124 MB for `claude doctor` | 143 MB for `codex app-server` |

**Claude renewal.** The access token ended at 01:13 UTC. The next usage read returned 401.
`claude auth status` did not renew the login. `claude doctor` did, and the next usage read returned
200. This renewal was observed once. It did not move the date on which the login ends. An early run
was also tried once: with about 7.5 hours left on the access token, `claude doctor` exited 0 and did
not move `expiresAt`.

**Claude login end.** The login file holds only the last possible date, as `refreshTokenExpiresAt`.
`claude auth status --text` prints that date and the date 3 days before it. This was checked on 29 December
2026 (UTC) with made-up logins in a container without a network.

**Codex renewal.** The test did not wait 10 days for the token to end. It sent `account/read` with
`refreshToken` set to `true` on the first day. The token's end moved forward, and usage came back,
also after a restart.

**No 5-hour window.** Neither provider returned one for the accounts in this test. Claude sent
`five_hour` as `null`. Codex sent the 7-day window as `primary` and sent `secondary` as `null`, so
find a Codex window by `windowDurationMins` and not by its position. On 29 December 2026, the service did
read a 5-hour limit with a reset time for Claude (Max 5x), and still none for Codex (Pro).
[Claude](https://support.claude.com/en/articles/11647753-understanding-usage-and-length-limits) and
[Codex](https://learn.chatgpt.com/docs/pricing) both say that some plans have no 5-hour limit.

**A rejected push ID.** On 30 December 2026 (UTC), Google answered HTTP 404 with `UNREGISTERED` to a made-up
push ID of 22 characters, and also to its first 10 characters. Then the fault code of the service ran in the
pod, beside the service and with its own `faults.json`, on another made-up ID of 22 characters. It sent one
Telegram message, and in the next round it sent nothing to that ID. Then Google accepted the real push ID,
and Telegram accepted the message that it works again.

**Not tested:**

- A Codex renewal at a real expiry.
- A new sign-in after the Claude login ends.
- The image on a Raspberry Pi.
- A change of the stored push ID while the service runs.
- A push ID that ended because the app was removed.
- A sending key from another Firebase project. If Google answers `UNREGISTERED` to it, the service keeps
  blocking a valid push ID, even after you store the right key. To end the block, delete `faults.json` and
  restart the service at once.
