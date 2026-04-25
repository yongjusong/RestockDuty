from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


HTML_BLOCK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("HTTP 403", re.compile(r"\b403(?:\s+forbidden)?\b", re.IGNORECASE)),
    ("access denied", re.compile(r"access denied", re.IGNORECASE)),
    ("captcha challenge", re.compile(r"\b(?:captcha|g-recaptcha|hcaptcha)\b", re.IGNORECASE)),
    (
        "anti-bot challenge",
        re.compile(
            r"verify you are human|unusual traffic|automated access|bot detection|please enable javascript and cookies",
            re.IGNORECASE,
        ),
    ),
)

WATCH_SIGNAL_KEYS = (
    "error",
    "error_text",
    "last_check_error",
    "last_check_error_text",
    "last_check_status",
    "last_error",
    "last_error_text",
    "last_http_status",
    "last_notification_error",
    "status",
)

WATCH_ANTI_BOT_PATTERN = re.compile(
    r"access denied|captcha|verify you are human|unusual traffic|automated access|bot detection|please enable javascript and cookies",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class FetchBackendDecision:
    should_switch: bool
    target_backend: str
    reason: str | None = None


def detect_anti_bot_html(html: str) -> str | None:
    sample = re.sub(r"\s+", " ", html[:30000])
    for label, pattern in HTML_BLOCK_PATTERNS:
        if pattern.search(sample):
            return label
    return None


def detect_watch_block_reason(watch: dict[str, Any]) -> str | None:
    for value in _iter_watch_signal_values(watch):
        if isinstance(value, bool):
            continue
        if isinstance(value, int) and value == 403:
            return "watch reported HTTP 403"

        text = str(value).strip()
        if not text:
            continue

        lowered = text.lower()
        if "403" in lowered and ("forbidden" in lowered or "access denied" in lowered):
            return f"watch reported HTTP 403 ({text[:120]})"
        if WATCH_ANTI_BOT_PATTERN.search(text):
            return f"watch reported anti-bot response ({text[:120]})"

    return None


def decide_fetch_backend_transition(
    *,
    primary_backend: str,
    browser_backend: str,
    active_backend: str,
    blocked_reason: str | None,
    healthy_snapshot: bool,
    last_switch_at_epoch: int | None,
    now_epoch: int,
    recovery_seconds: int,
    auto_switch_enabled: bool,
) -> FetchBackendDecision:
    current_backend = active_backend or primary_backend

    if not auto_switch_enabled or not primary_backend or not browser_backend or primary_backend == browser_backend:
        return FetchBackendDecision(should_switch=False, target_backend=current_backend)

    if current_backend != browser_backend and blocked_reason:
        return FetchBackendDecision(
            should_switch=True,
            target_backend=browser_backend,
            reason=f"{current_backend} blocked: {blocked_reason}",
        )

    effective_recovery_seconds = max(0, recovery_seconds)
    switched_at_epoch = int(last_switch_at_epoch or 0)
    if current_backend == browser_backend and healthy_snapshot and now_epoch - switched_at_epoch >= effective_recovery_seconds:
        return FetchBackendDecision(
            should_switch=True,
            target_backend=primary_backend,
            reason=f"browser mode stable for {effective_recovery_seconds}s; retrying {primary_backend}",
        )

    return FetchBackendDecision(should_switch=False, target_backend=current_backend)


def _iter_watch_signal_values(watch: dict[str, Any]) -> list[Any]:
    values: list[Any] = []
    for key in WATCH_SIGNAL_KEYS:
        if key in watch:
            values.extend(_flatten_signal_values(watch[key]))
    return values


def _flatten_signal_values(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, dict):
        flattened: list[Any] = []
        for nested in value.values():
            flattened.extend(_flatten_signal_values(nested))
        return flattened
    if isinstance(value, list):
        flattened = []
        for nested in value:
            flattened.extend(_flatten_signal_values(nested))
        return flattened
    return [value]
