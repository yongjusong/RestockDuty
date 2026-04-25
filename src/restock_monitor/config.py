# Title: Configuration loader
# Version: 0.1.0
# Note: Loads environment configuration, validates required fields, and exposes scheduler runtime settings.

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


def _parse_fetch_backend(value: str, *, variable_name: str) -> str:
    backend = value.strip()
    if backend not in {"system", "html_requests", "html_webdriver"} and not backend.startswith("extra_browser_"):
        raise ValueError(f"{variable_name} must be system, html_requests, html_webdriver, or extra_browser_*.")
    return backend


def _load_watch_headers(raw_headers: str | None) -> dict[str, str]:
    if not raw_headers:
        return dict(DEFAULT_WATCH_HEADERS)

    loaded = json.loads(raw_headers)
    if not isinstance(loaded, dict):
        raise ValueError("WATCH_HEADERS_JSON must be a JSON object.")

    return {str(key): str(value) for key, value in loaded.items()}


def _parse_selector_scalar(raw_value: str) -> Any:
    value = raw_value.strip()
    if value in {"true", "false"}:
        return value == "true"
    if value.startswith('"'):
        return json.loads(value)
    return value


def _load_selector_settings(selectors_path: Path) -> dict[str, Any]:
    if not selectors_path.exists():
        return {}

    parsed: dict[str, Any] = {}
    active_list_key: str | None = None

    for line_number, raw_line in enumerate(selectors_path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        if stripped.startswith("- "):
            if active_list_key is None:
                raise ValueError(f"{selectors_path}:{line_number} contains a list item without a parent key.")
            parsed[active_list_key].append(_parse_selector_scalar(stripped[2:]))
            continue

        active_list_key = None

        if ":" not in stripped:
            raise ValueError(f"{selectors_path}:{line_number} is not a valid key/value entry.")

        key, raw_value = stripped.split(":", 1)
        key = key.strip()
        raw_value = raw_value.strip()

        if not raw_value:
            parsed[key] = []
            active_list_key = key
            continue

        parsed[key] = _parse_selector_scalar(raw_value)

    return parsed


@dataclass(frozen=True, slots=True)
class AppConfig:
    project_root: Path
    dotenv_path: Path
    schedule_policy_path: Path
    selectors_path: Path
    state_file: Path
    changedetection_base_url: str
    changedetection_api_key: str
    changedetection_startup_timeout_seconds: int
    schedule_timezone: str
    product_url: str
    watch_title: str
    fetch_backend: str
    browser_fetch_backend: str
    webdriver_delay_seconds: int
    auto_switch_browser_mode: bool
    browser_mode_recovery_seconds: int
    watch_headers: dict[str, str]
    watch_include_filters: list[str]
    telegram_enabled: bool
    telegram_bot_token: str
    telegram_chat_id: str
    telegram_duplicate_window_seconds: int
    request_timeout_seconds: float
    retry_attempts: int
    retry_base_delay_seconds: float
    retry_max_delay_seconds: float
    check_jitter_percent: float
    scheduler_poll_seconds: int
    off_window_poll_seconds: int
    dashboard_enabled: bool
    dashboard_host: str
    dashboard_port: int


def load_config(project_root: Path | None = None) -> AppConfig:
    root = project_root or Path(__file__).resolve().parents[2]
    dotenv_path = root / ".env"
    schedule_policy_path = root / "config" / "schedule_policy.yaml"
    selectors_path = root / "config" / "selectors.yaml"

    load_dotenv(dotenv_path)

    selector_settings = _load_selector_settings(selectors_path)
    recommended_fetch_backend = str(selector_settings.get("recommended_fetch_backend", "html_requests")).strip()
    fallback_fetch_backend = str(selector_settings.get("fallback_fetch_backend", "html_webdriver")).strip()
    watch_include_filters = [str(item) for item in selector_settings.get("include_filters", [])]

    port = _parse_int(os.getenv("CHD_PORT"), 5000)
    base_url = os.getenv("CHD_BASE_URL") or f"http://127.0.0.1:{port}"
    product_url = os.getenv("PRODUCT_URL", "").strip()
    watch_title = os.getenv("WATCH_TITLE", "").strip()

    if not product_url:
        raise ValueError("PRODUCT_URL is required in .env.")

    if not watch_title:
        raise ValueError("WATCH_TITLE is required in .env.")

    fetch_backend = _parse_fetch_backend(
        os.getenv("WATCH_FETCH_BACKEND", recommended_fetch_backend).strip() or recommended_fetch_backend,
        variable_name="WATCH_FETCH_BACKEND",
    )
    browser_fetch_backend = _parse_fetch_backend(
        os.getenv("WATCH_BROWSER_FETCH_BACKEND", fallback_fetch_backend).strip() or fallback_fetch_backend,
        variable_name="WATCH_BROWSER_FETCH_BACKEND",
    )

    return AppConfig(
        project_root=root,
        dotenv_path=dotenv_path,
        schedule_policy_path=schedule_policy_path,
        selectors_path=selectors_path,
        state_file=root / "data" / "state" / "scheduler_state.json",
        changedetection_base_url=base_url.rstrip("/"),
        changedetection_api_key=os.getenv("CHD_API_KEY", "").strip(),
        changedetection_startup_timeout_seconds=_parse_int(os.getenv("CHD_STARTUP_TIMEOUT_SECONDS"), 180),
        schedule_timezone=os.getenv("SCHEDULE_TIMEZONE", "Asia/Seoul").strip() or "Asia/Seoul",
        product_url=product_url,
        watch_title=watch_title,
        fetch_backend=fetch_backend,
        browser_fetch_backend=browser_fetch_backend,
        webdriver_delay_seconds=_parse_int(os.getenv("WATCH_WEBDRIVER_DELAY_SECONDS"), 5),
        auto_switch_browser_mode=_parse_bool(os.getenv("AUTO_SWITCH_BROWSER_MODE"), True),
        browser_mode_recovery_seconds=_parse_int(os.getenv("BROWSER_MODE_RECOVERY_SECONDS"), 1800),
        watch_headers=_load_watch_headers(os.getenv("WATCH_HEADERS_JSON")),
        watch_include_filters=watch_include_filters,
        telegram_enabled=_parse_bool(os.getenv("TELEGRAM_ENABLED"), True),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
        telegram_duplicate_window_seconds=_parse_int(os.getenv("TELEGRAM_DUPLICATE_WINDOW_SECONDS"), 1800),
        request_timeout_seconds=_parse_float(os.getenv("REQUEST_TIMEOUT_SECONDS"), 20.0),
        retry_attempts=_parse_int(os.getenv("RETRY_ATTEMPTS"), 5),
        retry_base_delay_seconds=_parse_float(os.getenv("RETRY_BASE_DELAY_SECONDS"), 1.5),
        retry_max_delay_seconds=_parse_float(os.getenv("RETRY_MAX_DELAY_SECONDS"), 30.0),
        check_jitter_percent=_parse_float(os.getenv("CHECK_JITTER_PERCENT"), 0.15),
        scheduler_poll_seconds=_parse_int(os.getenv("SCHEDULER_POLL_SECONDS"), 10),
        off_window_poll_seconds=_parse_int(os.getenv("OFF_WINDOW_POLL_SECONDS"), 60),
        dashboard_enabled=_parse_bool(os.getenv("DASHBOARD_ENABLED"), True),
        dashboard_host=(os.getenv("DASHBOARD_HOST", "127.0.0.1").strip() or "127.0.0.1"),
        dashboard_port=_parse_int(os.getenv("DASHBOARD_PORT"), 8787),
    )
