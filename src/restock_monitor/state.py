# Title: Persistent scheduler state
# Version: 0.1.0
# Note: Stores watch identity, last-seen timestamps, and duplicate suppression markers across restarts.

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


ERROR_COUNT_WINDOW_SECONDS = 24 * 60 * 60
MAX_STORED_ERROR_EVENTS = 512


@dataclass(slots=True)
class SchedulerState:
    watch_uuid: str | None = None
    watch_url: str | None = None
    active_fetch_backend: str | None = None
    last_fetch_backend_switch_at_epoch: int | None = None
    last_fetch_backend_switch_reason: str | None = None
    last_fetch_backend_blocked_at_epoch: int | None = None
    last_fetch_backend_success_at_epoch: int | None = None
    last_profile_name: str | None = None
    last_policy_key: str | None = None
    last_seen_last_checked: int | None = None
    last_alerted_last_changed: int | None = None
    last_applied_interval_seconds: int | None = None
    manual_boost_until_epoch: int | None = None
    temporary_aggressive_until_epoch: int | None = None
    last_processed_last_checked: int | None = None
    last_snapshot_last_checked: int | None = None
    last_observed_product_name: str | None = None
    last_observed_buy_button_present: bool | None = None
    last_observed_sold_out_text_present: bool | None = None
    last_observed_price_text: str | None = None
    last_alert_sent_at_epoch: int | None = None
    last_alert_signature: str | None = None
    last_alert_reasons: list[str] = field(default_factory=list)
    error_event_epochs: list[int] = field(default_factory=list)
    last_error_message: str | None = None
    telegram_update_offset: int | None = None
    alert_baselined: bool = False


def trim_error_event_epochs(
    error_event_epochs: list[int],
    *,
    now_epoch: int,
    window_seconds: int = ERROR_COUNT_WINDOW_SECONDS,
) -> list[int]:
    threshold = now_epoch - max(1, window_seconds)
    trimmed = [int(epoch) for epoch in error_event_epochs if int(epoch) >= threshold]
    return trimmed[-MAX_STORED_ERROR_EVENTS:]


class StateStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> SchedulerState:
        if not self.path.exists():
            return SchedulerState()

        raw_data = json.loads(self.path.read_text(encoding="utf-8"))
        return SchedulerState(**raw_data)

    def save(self, state: SchedulerState) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_suffix(".tmp")
        temp_path.write_text(json.dumps(asdict(state), indent=2, sort_keys=True), encoding="utf-8")
        temp_path.replace(self.path)
