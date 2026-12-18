# PiNode Guard

A **24/7 watchdog for a Pi node** that runs on your own computer. It checks the
node's TCP ports, the local Horizon API and block sync every minute, keeps
24-hour and 7-day uptime graphs, and pings **Telegram, Discord or your own
webhook** the moment something breaks — and again when it recovers.

Built as a **SoloHost app** for Pi Desktop: any node operator can install it
from an app listing in one click. It also runs anywhere Python runs.

---

## What it does

**Ports 31400–31409**
- Every port in the range is TCP-probed each check, first at your **public IP**
  (what the network actually sees) and then from inside, so "closed" and "the
  router has no NAT loopback" stay two different answers.
- Required ports (default `31400,31401`) are the ones you are alerted about;
  the rest are shown for information.
- Each port is a chip: open / local-only / closed, ★ for required.

**Node API and block sync**
- Asks the local Horizon (default `http://host.docker.internal:31401`) for its
  root document: `horizon_version`, `core_version`, `history_latest_ledger`.
- Compares that ledger height with the newest ledger on the public Pi Horizon
  and reports the lag in ledgers. More than `SYNC_MAX_LAG` behind (default 5,
  about 25 seconds) is a sync stall — the failure mode that silently stops a
  node from earning.
- If Horizon does not expose a height, `/ledgers?order=desc&limit=1` is tried,
  so a plain core endpoint still yields a number.

**System resources**
- CPU (busy share since the previous check), memory (cgroup-aware, so container
  limits are respected) and disk of the machine — the disk filling up is one of
  the most common reasons a node dies.
- Thresholds are configurable per metric; a warning is raised on the way up and
  cleared with hysteresis on the way down, so you do not get flapping messages.

**Uptime**
- One sample per check in SQLite. 24 hours as 288 five-minute buckets and 7 days
  as 168 hourly buckets, drawn as a timeline: green (100%), amber (partial),
  red (failed), grey (no measurement).
- 24 h and 7 d availability percentages, plus when monitoring started.

**Alerts**
- Telegram bot, Discord webhook, or any HTTPS webhook (JSON POST with `source`,
  `event`, `severity`, `node`, `changes`, `text` — ready for n8n, Make, Zapier).
- One message per state change, not per check: a port closing, a port coming
  back, the node API going away or returning, sync stalling or recovering, a
  resource crossing its threshold.
- A fault that stays broken repeats every `ALERT_REPEAT_MINUTES` (default 30,
  0 = never). Recoveries are always sent once.
- **One-click test** per channel in the dashboard, which reports the actual HTTP
  status back.
- The message language is separate from the dashboard language (default English).

**Five languages, always**
- The dashboard, every alert and every API error exist in **한국어, English,
  日本語, 中文, Español**.
- The first visit uses the browser's `Accept-Language`, remembered in a
  `png_lang` cookie; the **🌐 KO / EN / JA / ZH / ES** switcher changes it live
  and `?lang=ko` works as a shareable link.

**Where the money comes from (the funnel)**
- The menu and footer carry three calm links, all editable in the dashboard:
  **ZeroFee Local Shop** (the sister app that sells files for Pi, also in the top
  menu), **Tip jar** (Ko-fi) and a **banner** (Fiverr AI shorts). Nothing is
  injected from a CDN; they are plain links you can blank out.

---

## Install on Pi Desktop (SoloHost)

1. Build the image once (below) so `ghcr.io/<you>/pinode-guard:1.0.0` exists and
   the package is public.
2. In SoloHost: **new app** → paste `docker-compose.yml` into one field and
   `config_options.yml` into the other → **Submit**.
3. Install it from the App tab. It opens at `127.0.0.1:18773`.

The install form asks for the four things that matter: node name, the node's
Horizon address, which ports must be open, and the Telegram/Discord/webhook
details. Everything else has a sensible default.

### First five minutes

1. Open the dashboard — the first check has already run.
2. Look at the port chips. If `31400`/`31401` show **closed**, forward those ports
   on your router and make sure Pi Node's containers are running.
3. If the node API shows **no answer**, the address is wrong for your setup:
   inside Docker it is `http://host.docker.internal:31401`; if you run the app
   natively it is `http://127.0.0.1:31401`.
4. Fill in Telegram (or Discord) in **Settings** and press **Send test** — you
   should get the message within a second.
5. Leave it running. Unplug your node's network for a minute and watch the alert
   arrive and the recovery follow.

## Run it without Docker

```bash
cd work/pinode-guard
python3 -m app.server            # http://127.0.0.1:8080
# point it at a node on the same machine:
NODE_API_URL=http://127.0.0.1:31401 python3 -m app.server
```

Data lives in `./data` (SQLite). With Docker it lives in the named volume
`guard_data`, which survives restarts and reinstalls — back it up by copying
`/data`.

---

## Build the image

`.github/workflows/docker-publish.yml` builds linux/amd64 + arm64 and pushes
`ghcr.io/<owner>/pinode-guard` with `1.0.0`, `latest` and `sha-` tags, then
smoke-tests the image (`/health`, `/`, `/api/status`, `/api/i18n`, `/api/timeline`,
one forced check).

GHCR packages start **private**; a SoloHost install only pulls, so make it public
once: *Profile → Packages → pinode-guard → Settings → Change visibility →
Public*.

## Verification

```bash
python3 scripts/validate_api.py .      # authoritative SoloHost validator
python3 scripts/verify_local.py        # end-to-end: ports, sync, alerts, 5 languages, uptime, settings
python3 tests/test_guard.py            # unit tests (ranges, i18n, uptime, transitions, probes)
```

`scripts/validate_api.py` is the official script from
[`pi-node/solohost`](https://github.com/pi-node/solohost); `Result: OK` is the
same answer SoloHost gives at submit. `verify_local.py` needs no internet and no
Docker: it starts fake Horizon endpoints on 31401 and 18775 and a webhook sink on
18774, then proves a closed port is caught, a reopened port is reported, a sync
stall is caught and recovered, and the test-alert button really delivers.

---

## How the checks work

| Check | How | Why it can be trusted |
| --- | --- | --- |
| Public IP | ipify → ifconfig.me → ipinfo.io, cached 10 min | three providers, last known value kept if all fail |
| TCP port | `socket.create_connection` to public IP, then host gateway, then 127.0.0.1 | distinguishes "closed" from "NAT loopback missing" |
| Node API | GET `/` on the local Horizon, JSON parsed | a non-JSON answer is reported, never counted as healthy |
| Sync | local `history_latest_ledger` vs the public Horizon's newest ledger | a lag in ledgers, not a guess from timestamps |
| Resources | `/proc/stat`, `/proc/meminfo` + cgroup limits, `disk_usage('/')` | container-aware numbers |
| Uptime | one row per check, healthy = no critical reason | one indexed COUNT per window |

An unavailable public Horizon does **not** pretend the node is fine or broken: the
sync state becomes *unknown* (a warning), because the comparison could not be
made.

## What leaves the machine

- Nothing about your node is sent anywhere by default. The dashboard is served
  on the host loopback only (`127.0.0.1:18773`).
- Outbound requests: the **public IP lookup** (to know what to probe), the
  **public Pi Horizon** ledger tip (to measure lag), and — only when you turn
  them on — **your** Telegram/Discord/webhook endpoints. No analytics, no CDN,
  no web fonts.
- Telegram tokens and webhook URLs are stored in this machine's SQLite file and
  are never returned by the API: the dashboard only sees "configured" plus a
  hint of the last characters.

## Known limits

- Checks run from this computer; if the machine sleeps, so does the watchdog.
  (On a Pi Desktop host that runs a node, that is normally fine.)
- Port checks from inside a container depend on the host route; without NAT
  loopback you get "local only" instead of a false alarm.
- One node per instance, SQLite storage, ledger-lag sync check (not a full core
  status probe).
- Alerts are fire-and-forget: a failed send is reported in the test result and
  logged as an event, and the next state change tries again.

## Layout

```
app/server.py      HTTP routes, settings validation, static serving  (stdlib only)
app/monitor.py     the check loop, state changes, alert decisions
app/net.py         public IP, TCP probe, Horizon reader, resources
app/alerts.py      Telegram / Discord / custom webhook messages
app/store.py       SQLite: settings, samples, events, last state
app/i18n.py        the ko/en/ja/zh/es string table (server + browser share it)
app/static/        dashboard, styles, i18n.js, app.js
tests/             unit tests
scripts/           official SoloHost validator + end-to-end verification
evidence/          verification log from the last local run
```
