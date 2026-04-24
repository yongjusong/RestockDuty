# Title: Configuration loader
# Version: 0.1.0
# Note: Loads environment configuration, validates required fields, and exposes scheduler runtime settings.

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


DEFAULT_WATCH_HEADERS = {
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 15_0) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
    ),
}


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_float(value: str | None, default: float) -> float:
    if value is None or value == "":
        return default
    return float(value)


def _parse_int(value: str | None, default: int) -> int:
    if value is None or value == "":
        return default
    return int(value)


def _load_watch_headers(raw_headers: str | None) -> dict[str, str]:
    if not raw_headers:
        return dict(DEFAULT_WATCH_HEADERS)

    loaded = json.loads(raw_headers)
    if not isinstance(loaded, dict):
        raise ValueError("WATCH_HEADERS_JSON must be a JSON object.")

    return {str(key): str(value) for key, value in loaded.items()}


@dataclass(frozen=True, slots=True)
class AppConfig:
    project_root: Path
    dotenv_path: Path
    state_file: Path
    changedetection_base_url: str
    changedetection_api_key: str
    changedetection_startup_timeout_seconds: int
    schedule_timezone: str
    product_url: str
    watch_title: str
    fetch_backend: str
    webdriver_delay_seconds: int
    watch_headers: dict[str, str]
    telegram_enabled: bool
    telegram_bot_token: str
    telegram_chat_id: str
    request_timeout_seconds: float
    retry_attempts: int
    retry_base_delay_seconds: float
    retry_max_delay_seconds: float
    check_jitter_percent: float
    scheduler_poll_seconds: int
    off_window_poll_seconds: int


def load_config(project_root: Path | None = None) -> AppConfig:
    root = project_root or Path(__file__).resolve().parents[2]
    dotenv_path = root / ".env"

    load_dotenv(dotenv_path)

    port = _parse_int(os.getenv("CHD_PORT"), 5000)
    base_url = os.getenv("CHD_BASE_URL") or f"http://127.0.0.1:{port}"
    product_url = os.getenv("PRODUCT_URL", "").strip()
    watch_title = os.getenv("WATCH_TITLE", "").strip()

    if not product_url:
        raise ValueError("PRODUCT_URL is required in .env.")

    if not watch_title:
        raise ValueError("WATCH_TITLE is required in .env.")

    fetch_backend = os.getenv("WATCH_FETCH_BACKEND", "html_webdriver").strip() or "html_webdriver"
    if fetch_backend not in {"system", "html_requests", "html_webdriver"} and not fetch_backend.startswith(
        "extra_browser_"
    ):
        raise ValueError("WATCH_FETCH_BACKEND must be system, html_requests, html_webdriver, or extra_browser_*.")

    return AppConfig(
        project_root=root,
        dotenv_path=dotenv_path,
        state_file=root / "data" / "state" / "scheduler_state.json",
        changedetection_base_url=base_url.rstrip("/"),
        changedetection_api_key=os.getenv("CHD_API_KEY", "").strip(),
        changedetection_startup_timeout_seconds=_parse_int(os.getenv("CHD_STARTUP_TIMEOUT_SECONDS"), 180),
        schedule_timezone=os.getenv("SCHEDULE_TIMEZONE", "Asia/Seoul").strip() or "Asia/Seoul",
        product_url=product_url,
        watch_title=watch_title,
        fetch_backend=fetch_backend,
        webdriver_delay_seconds=_parse_int(os.getenv("WATCH_WEBDRIVER_DELAY_SECONDS"), 5),
        watch_headers=_load_watch_headers(os.getenv("WATCH_HEADERS_JSON")),
        telegram_enabled=_parse_bool(os.getenv("TELEGRAM_ENABLED"), True),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
        request_timeout_seconds=_parse_float(os.getenv("REQUEST_TIMEOUT_SECONDS"), 20.0),
        retry_attempts=_parse_int(os.getenv("RETRY_ATTEMPTS"), 5),
        retry_base_delay_seconds=_parse_float(os.getenv("RETRY_BASE_DELAY_SECONDS"), 1.5),
        retry_max_delay_seconds=_parse_float(os.getenv("RETRY_MAX_DELAY_SECONDS"), 30.0),
        check_jitter_percent=_parse_float(os.getenv("CHECK_JITTER_PERCENT"), 0.15),
        scheduler_poll_seconds=_parse_int(os.getenv("SCHEDULER_POLL_SECONDS"), 10),
        off_window_poll_seconds=_parse_int(os.getenv("OFF_WINDOW_POLL_SECONDS"), 60),
    )
