# Backend image

An arm64 image with the official `claude` and `codex` programs. Each program keeps its login on
the `/logins` volume, never in the image.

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
docker exec -i tokenusage-logins python - <<'EOF'
import json, urllib.request
login = json.load(open('/logins/claude/.credentials.json'))['claudeAiOauth']
request = urllib.request.Request('https://api.anthropic.com/api/oauth/usage', headers={
    'Authorization': f"Bearer {login['accessToken']}", 'anthropic-beta': 'oauth-2025-04-20'})
for limit in json.load(urllib.request.urlopen(request))['limits']:
    print(limit['kind'], limit['percent'], limit['resets_at'])
EOF
```

Codex:

```sh
(cat <<'EOF'; sleep 10) | docker exec -i tokenusage-logins codex app-server --disable plugins 2>/dev/null | \
  grep -oE '"(error|primary|secondary)":(null|\{[^}]*\})' | sort -u
{"id":1,"method":"initialize","params":{"clientInfo":{"name":"tokenusage","title":null,"version":"1"},"capabilities":null}}
{"method":"initialized"}
{"id":2,"method":"account/rateLimits/read","params":{"excludeResetCreditDetails":true}}
EOF
```

The raw response also contains `accountId`, so a reader must not log it.

## Keep the logins fresh

- **Claude:** run `claude doctor` after the access token has ended. As far as measured, an earlier
  run does not renew the login. Then check that `expiresAt` in the login file moved forward, because
  Claude's guide does not promise this renewal. By that guide, the command starts no session, so it
  needs no model.

  ```sh
  docker exec tokenusage-logins claude doctor
  ```

- **Codex:** no command is needed. By its source code, Codex 0.180.0 renews the login during a usage
  read when the access token has 5 minutes or less left.

## Check a restart

Delete the container and create it again on the same volume. Then read each usage again.

```sh
docker rm -f tokenusage-logins
docker run -d --name tokenusage-logins --init -v tokenusage-logins:/logins tokenusage-backend sleep infinity
```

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
