# RestockDuty

RestockDuty is a local MacBook restock monitoring project for changedetection.io, targeted at the Lotte Duty Free Hamilton Khaki Field Mechanical 38mm product page.

The stack has two parts:

- `changedetection.io` runs in Docker Compose with persistent storage and keeps the page history.
- A local Python scheduler changes the watch behavior by Korea time, adds random jitter, suppresses duplicate alerts, and sends Telegram notifications.

## What this project does

- Uses `restock_diff` in changedetection.io so the watch is focused on out-of-stock to in-stock transitions.
- Applies these Korea-time windows with half-open boundaries:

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
- Sends Telegram alerts when changedetection.io records a new restock change.
- Persists alert state in `data/state/scheduler_state.json` so the same change is not re-alerted after restarts.
- Retries changedetection.io API calls and Telegram API calls with exponential backoff.
- Includes macOS `launchd` scripts for automatic startup at login under the `RestockDuty` service label.

## Project layout

```text
.
├── .env.example
├── docker-compose.yml
├── launchd/
├── requirements.txt
├── scripts/
├── src/restock_monitor/
└── tests/
```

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

## changedetection.io behavior

The scheduler automatically ensures a watch exists for `PRODUCT_URL` and forces these watch settings:

- `processor=restock_diff`
- `processor_config_restock_diff.in_stock_processing=in_stock_only`
- `processor_config_restock_diff.follow_price_changes=false`
- `notification_muted=true`
- `time_between_check_use_default=false`
- `fetch_backend` from `.env`

This project defaults to `WATCH_FETCH_BACKEND=html_webdriver` because Lotte Duty Free pages can be JavaScript-heavy. If the page works fine without a browser, you can switch to `html_requests` in `.env`.

## Telegram notifications

Telegram alerts are sent directly by the Python scheduler, not by changedetection.io notification URLs. That keeps duplicate suppression under local control and avoids re-alerting the same `last_changed` event after a restart.

If `TELEGRAM_ENABLED=false`, the scheduler still records the alert as handled locally, but it only logs the detection instead of delivering a message.

## Persistent storage

- changedetection.io datastore: `data/changedetection`
- scheduler state: `data/state/scheduler_state.json`
- launchd logs: `logs/launchd.stdout.log` and `logs/launchd.stderr.log`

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
- If the product page requires extra cookie handling or login interactions, you may need to add browser steps directly in changedetection.io.
- The default product URL in `.env.example` points to the official Lotte Duty Free English product detail page that matched the watch model during setup. Replace it if Lotte changes the URL later.
