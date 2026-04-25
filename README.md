# RestockDuty

RestockDuty is a local MacBook restock monitoring project for changedetection.io, targeted at the Lotte Duty Free Hamilton Khaki Field Mechanical 38mm product page.

The stack has two parts:

- `changedetection.io` runs in Docker Compose with persistent storage and keeps the page history.
- A local Python scheduler uses a YAML policy engine to change watch behavior by Korea time, add random jitter, suppress duplicate alerts, and send Telegram notifications.

## What this project does

- Uses `text_json_diff` in changedetection.io and lets the local parser decide whether the product is buyable.
- Treats the product as buyable when the product button area loses the `재입고알림`/sold-out signal and gains a `바로구매`/buy-now button.
- Narrows change detection to the product buy controls listed in `config/selectors.yaml` so marketing copy and other page noise do not trigger diffs.
- Reads monitoring schedules from `config/schedule_policy.yaml`.
- Supports different weekday, weekend, and holiday schedules.
- Supports a temporary aggressive override for the next 2 hours.
- Supports a manual `boost <minutes>` override with a fixed 20-second interval.
- Logs every effective policy change.
- The default weekday policy applies these Korea-time windows with half-open boundaries:

| Window (Asia/Seoul) | Mode | Interval |
| --- | --- | --- |
| `00:00 <= t < 09:00` | off | paused |
| `09:00 <= t < 11:00` | aggressive | 45s |
| `11:00 <= t < 12:00` | normal | 180s |
| `12:00 <= t < 14:00` | aggressive | 45s |
| `14:00 <= t < 18:00` | normal | 180s |
| `18:00 <= t < 22:00` | relaxed | 300s |
| `22:00 <= t < 24:00` | fast | 90s |

- Adds jitter to every active interval so requests do not land on exact repeated periods.
- Sends Telegram alerts with product name, KST timestamp, product URL, and the detected reason (`button appeared`, `sold-out text removed`, `price changed`).
- Suppresses duplicate Telegram alerts for 30 minutes by default.
- Persists alert state in `data/state/scheduler_state.json` so the same change is not re-alerted after restarts.
- Retries changedetection.io API calls and Telegram API calls with exponential backoff.
- Detects HTTP 403 and common anti-bot challenge pages from the latest changedetection snapshot.
- Auto-switches the watch between `WATCH_FETCH_BACKEND` and `WATCH_BROWSER_FETCH_BACKEND`, then persists the active backend across reboots.
- Exposes a lightweight local dashboard with the current mode, last successful check, last stock status, last alert time, 24-hour error count, and the next scheduled mode change.
- Includes macOS `launchd` scripts for automatic startup at login under the `RestockDuty` service label.

## Project layout

```text
.
├── .env.example
├── config/
├── docker-compose.yml
├── launchd/
├── requirements.txt
├── scripts/
├── src/restock_monitor/
└── tests/
```

초보자용 개발 환경 설명은 [docs/development-environment.md](/Users/yongju/Documents/RestockDuty/docs/development-environment.md)에서 볼 수 있다.

구현과 아키텍처 정리는 [docs/implementation-architecture.md](/Users/yongju/Documents/RestockDuty/docs/implementation-architecture.md)에서 볼 수 있다.

## Prerequisites

- macOS
- Docker Desktop for Mac
- Python 3.13 or another Python 3.11+ interpreter

## Setup

1. Copy the environment template.

```bash
cp .env.example .env
```

2. Edit `.env`.

- Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
- Keep `CHD_API_KEY` empty for now.
- If the English product page is not the one you want, replace `PRODUCT_URL` with the exact Lotte Duty Free product detail URL you want to monitor.

3. Start changedetection.io once so you can fetch the API key.

```bash
docker compose up -d
```

4. Open [http://127.0.0.1:5000](http://127.0.0.1:5000), then go to `Settings -> API`, copy the API key, and paste it into `.env` as `CHD_API_KEY=...`.

5. Create the virtual environment and install Python dependencies.

```bash
./scripts/setup_venv.sh
```

6. Run the scheduler manually once to confirm the configuration is valid.

```bash
PYTHONPATH=src ./.venv/bin/python -m restock_monitor --once --verbose
```

7. Run the long-lived scheduler.

```bash
./scripts/run_monitor.sh
```

The local dashboard is enabled by default at [http://127.0.0.1:8787](http://127.0.0.1:8787).

Enable the temporary aggressive override for the next 2 hours:

```bash
PYTHONPATH=src ./.venv/bin/python -m restock_monitor --aggressive-for-2h --once
```

The long-lived scheduler reloads the override state from disk on the next loop and logs the policy change when it becomes effective.

Enable manual boost mode for 60 minutes:

```bash
PYTHONPATH=src ./.venv/bin/python -m restock_monitor boost 60
```

Manual boost runs a fixed 20-second interval for the requested number of minutes, then reverts to the normal policy automatically. If a boost is already active, the command fails instead of stacking another boost window.

## changedetection.io behavior

The scheduler automatically ensures a watch exists for `PRODUCT_URL` and forces these watch settings:

- `processor=text_json_diff`
- `include_filters` from `config/selectors.yaml`
- `notification_muted=true`
- `time_between_check_use_default=false`
- `fetch_backend` from `.env`

This project now defaults to `WATCH_FETCH_BACKEND=html_requests` because the Lotte Duty Free product detail page currently renders buy controls in the initial HTML response. Keep `html_webdriver` available as the fallback mode if Lotte moves the buy controls behind JavaScript rendering or the selectors stop matching in requests mode.

RestockDuty does not depend on changedetection.io stock quantity extraction. changedetection.io stores the filtered HTML snapshot, and the Python parser checks whether `재입고알림`/sold-out signals are gone and the buy-now button is present.

If the latest check looks blocked in requests mode, the scheduler switches the watch to `WATCH_BROWSER_FETCH_BACKEND` automatically. After the browser backend produces healthy snapshots for `BROWSER_MODE_RECOVERY_SECONDS`, the scheduler probes the primary backend again.

## Policy engine

The scheduler loads policy windows from `config/schedule_policy.yaml`.

- `schedules.weekday` is used Monday through Friday unless a holiday override applies.
- `schedules.weekend` is used on Saturdays and Sundays.
- `holiday_overrides` maps specific `YYYY-MM-DD` dates to a named schedule such as `holiday`.
- `temporary_aggressive` defines the interval and duration used by `--aggressive-for-2h`.

The active policy is logged whenever the effective schedule changes because of a time boundary, a weekday/weekend transition, a holiday override, a manual boost override starting or expiring, or a temporary aggressive override starting or expiring.

## Telegram notifications

Telegram alerts are sent directly by the Python scheduler, not by changedetection.io notification URLs. That keeps duplicate suppression and command handling under local control.

If `TELEGRAM_ENABLED=false`, the scheduler still records the alert as handled locally, but it only logs the detection instead of delivering a message.

Supported bot commands in the configured chat:

- `/test` sends a test notification with the current KST timestamp and product URL.
- `/status` returns the current profile, last check time, buy-button state, sold-out text state, last alert time, and current known price.

The duplicate suppression window defaults to `TELEGRAM_DUPLICATE_WINDOW_SECONDS=1800`.

## Persistent storage

- changedetection.io datastore: `data/changedetection` (local runtime data, not committed)
- scheduler state: `data/state/scheduler_state.json`
- launchd logs: `logs/launchd.stdout.log` and `logs/launchd.stderr.log`

The scheduler state file now also stores the active fetch backend, the last backend switch reason, the most recent processed check timestamp, and the latest successful snapshot timestamp. That lets the monitor resume in the same mode after reboot instead of falling back to the default backend on every start.

The same state file also stores recent scheduler error timestamps so the dashboard can show the last 24-hour error count without a separate database.

## Local dashboard

The scheduler starts a small HTTP server by default.

- URL: `http://127.0.0.1:8787`
- JSON endpoint: `http://127.0.0.1:8787/api/status.json`

Dashboard settings in `.env`:

- `DASHBOARD_ENABLED=true`
- `DASHBOARD_HOST=127.0.0.1`
- `DASHBOARD_PORT=8787`

## macOS automatic startup

Only install the LaunchAgent after a manual run succeeds.

Install:

```bash
./scripts/install_launchd.sh
```

Remove:

```bash
./scripts/uninstall_launchd.sh
```

The LaunchAgent will:

- start Docker Desktop if it is installed in `/Applications/Docker.app`
- wait for Docker to become ready
- run `docker compose up -d`
- start the Python scheduler
- keep the scheduler alive across user logins
- relaunch the monitor after an unexpected process crash

## Common operations

Start the Docker stack only:

```bash
docker compose up -d
```

Stop the Docker stack:

```bash
docker compose down
```

Run tests:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Notes and limitations

- This project assumes the user wants Korea-time scheduling, so all monitoring windows use `Asia/Seoul`.
- The scheduler uses changedetection.io API data, so `CHD_API_KEY` must be present in `.env`.
- The scheduler policy engine requires `PyYAML`, which is installed by `./scripts/setup_venv.sh`.
- Browser failover is enabled by default through `WATCH_BROWSER_FETCH_BACKEND=html_webdriver` and the bundled `sockpuppetbrowser` service in `docker-compose.yml`.
- If the product page requires extra cookie handling or login interactions, you may need to add browser steps directly in changedetection.io.
- The default product URL in `.env.example` points to the official Lotte Duty Free English product detail page that matched the watch model during setup. Replace it if Lotte changes the URL later.
