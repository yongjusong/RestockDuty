# Title: Telegram notifier
# Version: 0.1.0
# Note: Sends restock alerts to Telegram with HTML-safe formatting and duplicate suppression handled by the scheduler state.

from __future__ import annotations

from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from .config import AppConfig
from .http import RetryingHttpClient


class TelegramNotifier:
    def __init__(self, config: AppConfig, http_client: RetryingHttpClient) -> None:
        self.config = config
        self.http_client = http_client

    @property
    def enabled(self) -> bool:
        return self.config.telegram_enabled and bool(self.config.telegram_bot_token and self.config.telegram_chat_id)

    def send_restock_alert(self, *, watch_url: str, changed_at_epoch: int, profile_name: str) -> None:
        if not self.enabled:
            return

        changed_at = datetime.fromtimestamp(changed_at_epoch, tz=ZoneInfo(self.config.schedule_timezone))
        text = (
            f"✅ <b>Restock detected</b>\n"
            f"<b>Item:</b> {escape(self.config.watch_title)}\n"
            f"<b>When:</b> {escape(changed_at.isoformat())}\n"
            f"<b>Profile:</b> {escape(profile_name)}\n"
            f"<b>Product URL:</b> {escape(watch_url)}"
        )

        self.http_client.request(
            "POST",
            f"https://api.telegram.org/bot{self.config.telegram_bot_token}/sendMessage",
            json_body={
                "chat_id": self.config.telegram_chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": False,
            },
            expected_statuses={200},
        )
