# Backend image

An arm64 image with the official `claude` and `codex` programs and a usage reader for each. Each
program keeps its login on the `/logins` volume, never in the image.

## Build and start

```sh
docker build --platform linux/arm64 -t tokenusage-backend backend
docker run -d --name tokenusage-logins --init -v tokenusage-logins:/logins tokenusage-backend sleep infinity
```

Docker copies the two login folders into a new named volume. Any other kind of volume starts
empty, so create `/logins/claude` and `/logins/codex` on it, owned by user 1000. Codex does not
start when its folder is missing.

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
   does not extend the login.

   ```sh
   docker exec tokenusage-logins claude auth status --text
   ```

## Read the usage

Read each usage at most once every 5 minutes.

Claude:

```sh
docker exec tokenusage-logins python -m tokenusage.claude
```

Codex:

```sh
docker exec tokenusage-logins python -m tokenusage.codex
```

A Codex read takes about 5 seconds, because Codex needs that long to stop. If Codex hangs, the read can
take 2 minutes.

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
| `failure` | Why the whole read failed. Then `limits` and `credits` are empty. |

An amount has a `value` and a `unit`, such as `USD` or `credits`.

A failure has a `kind`, a short `reason` and `retry_after_seconds`:

- `login`: there is no login, it ended and was not renewed, or the provider refused it.
- `rate_limited`: the provider answered 429. `retry_after_seconds` holds its `Retry-After`, if it sent
  one. It is always empty for Codex, which does not pass it on. The reader never tries again by itself.
- `unavailable`: there was no answer, the answer cannot be read, or it was another error. An HTTP 403 is
  `login` for Claude and `unavailable` for Codex, because Codex treats only 401 as a refused login.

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

[`backend-ci.yml`](../.github/workflows/backend-ci.yml) runs the same checks on every pull request that
changes `backend/`. The tests need no login.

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

**Codex renewal.** The test did not wait 10 days for the token to end. It sent `account/read` with
`refreshToken` set to `true` on the first day. The token's end moved forward, and usage came back,
also after a restart.

**No 5-hour window.** Neither provider returned one for the accounts in this test. Claude sent
`five_hour` as `null`. Codex sent the 7-day window as `primary` and sent `secondary` as `null`, so
find a Codex window by `windowDurationMins` and not by its position.
[Claude](https://support.claude.com/en/articles/11647753-understanding-usage-and-length-limits) and
[Codex](https://learn.chatgpt.com/docs/pricing) both say that some plans have no 5-hour limit.

**Not tested:**

- A Codex renewal at a real expiry.
- A new sign-in after the Claude login ends.
- The image on a Raspberry Pi.
