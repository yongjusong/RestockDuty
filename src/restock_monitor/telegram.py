# Title: Telegram notifier
# Version: 0.2.0
# Note: Sends stock and price alerts to Telegram, polls basic bot commands, and formats HTML-safe status messages.

from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Any
from zoneinfo import ZoneInfo

from .config import AppConfig
from .http import RetryingHttpClient


KST_ZONE = ZoneInfo("Asia/Seoul")


class TelegramNotifier:
    def __init__(self, config: AppConfig, http_client: RetryingHttpClient) -> None:
        self.config = config
        self.http_client = http_client

    @property
    def enabled(self) -> bool:
        return self.config.telegram_enabled and bool(self.config.telegram_bot_token and self.config.telegram_chat_id)

    def format_timestamp(self, timestamp_epoch: int) -> str:
        timestamp = datetime.fromtimestamp(timestamp_epoch, tz=KST_ZONE)
        timezone_label = timestamp.tzname() or "KST"
        return f"{timestamp.strftime('%Y-%m-%d %H:%M:%S')} {timezone_label}"

    def build_restock_alert_text(
        self,
        *,
        product_name: str,
        watch_url: str,
        changed_at_epoch: int,
        profile_name: str,
        reasons: list[str],
    ) -> str:
        reason_lines = "\n".join(f"- {escape(reason)}" for reason in reasons) if reasons else "- state changed"
        return (
            f"<b>Stock alert</b>\n"
            f"<b>Product:</b> {escape(product_name)}\n"
            f"<b>Time (KST):</b> {escape(self.format_timestamp(changed_at_epoch))}\n"
            f"<b>Profile:</b> {escape(profile_name)}\n"
            f"<b>Reason:</b>\n{reason_lines}\n"
            f"<b>URL:</b> <a href=\"{escape(watch_url)}\">{escape(watch_url)}</a>"
        )

    def build_test_alert_text(self, *, product_name: str, watch_url: str, timestamp_epoch: int) -> str:
        return (
            f"<b>Test alert</b>\n"
            f"<b>Product:</b> {escape(product_name)}\n"
            f"<b>Time (KST):</b> {escape(self.format_timestamp(timestamp_epoch))}\n"
            f"<b>Reason:</b>\n- manual test\n"
            f"<b>URL:</b> <a href=\"{escape(watch_url)}\">{escape(watch_url)}</a>"
        )

    def build_status_text(
        self,
        *,
        product_name: str,
        watch_url: str,
        current_time_epoch: int,
        profile_name: str,
        watch_paused: bool,
        last_checked_epoch: int | None,
        buy_button_present: bool | None,
        sold_out_text_present: bool | None,
        price_text: str | None,
        last_alert_epoch: int | None,
        last_alert_reasons: list[str],
    ) -> str:
        last_checked_text = self.format_timestamp(last_checked_epoch) if last_checked_epoch else "unknown"
        last_alert_text = self.format_timestamp(last_alert_epoch) if last_alert_epoch else "none"
        last_reasons_text = ", ".join(last_alert_reasons) if last_alert_reasons else "none"

        return (
            f"<b>Status</b>\n"
            f"<b>Product:</b> {escape(product_name)}\n"
            f"<b>Time (KST):</b> {escape(self.format_timestamp(current_time_epoch))}\n"
            f"<b>Profile:</b> {escape(profile_name)}\n"
            f"<b>Watch paused:</b> {'yes' if watch_paused else 'no'}\n"
            f"<b>Last checked:</b> {escape(last_checked_text)}\n"
            f"<b>Buy button present:</b> {self._format_bool(buy_button_present)}\n"
            f"<b>Sold-out text present:</b> {self._format_bool(sold_out_text_present)}\n"
            f"<b>Price:</b> {escape(price_text or 'unknown')}\n"
            f"<b>Last alert:</b> {escape(last_alert_text)}\n"
            f"<b>Last alert reason:</b> {escape(last_reasons_text)}\n"
            f"<b>URL:</b> <a href=\"{escape(watch_url)}\">{escape(watch_url)}</a>"
        )

    def send_restock_alert(
        self,
        *,
        product_name: str,
        watch_url: str,
        changed_at_epoch: int,
        profile_name: str,
        reasons: list[str],
    ) -> None:
        if not self.enabled:
            return

        self.send_message(
            self.build_restock_alert_text(
                product_name=product_name,
                watch_url=watch_url,
                changed_at_epoch=changed_at_epoch,
                profile_name=profile_name,
                reasons=reasons,
            ),
            disable_web_page_preview=True,
        )

    def send_message(self, text: str, *, disable_web_page_preview: bool = True) -> None:
        if not self.enabled:
            return

        self._telegram_request(
            "sendMessage",
            {
                "chat_id": self.config.telegram_chat_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": disable_web_page_preview,
            },
        )

    def get_updates(self, *, offset: int | None = None) -> list[dict[str, Any]]:
        if not self.enabled:
            return []

        payload: dict[str, Any] = {
            "allowed_updates": ["message"],
            "timeout": 0,
        }
        if offset is not None:
            payload["offset"] = offset

        result = self._telegram_request("getUpdates", payload)
        return result if isinstance(result, list) else []

    def _telegram_request(self, method: str, payload: dict[str, Any]) -> Any:
        response = self.http_client.request(
            "POST",
            f"https://api.telegram.org/bot{self.config.telegram_bot_token}/{method}",
            json_body=payload,
            expected_statuses={200},
        )
        result = response.json()
        if not result.get("ok"):
            raise RuntimeError(f"Telegram API request failed for {method}: {result}")
        return result.get("result")

    @staticmethod
    def _format_bool(value: bool | None) -> str:
        if value is None:
            return "unknown"
        return "yes" if value else "no"
