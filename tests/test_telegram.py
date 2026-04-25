# Title: Telegram notifier tests
# Version: 0.1.0
# Note: Verifies Telegram message formatting for alerts and status responses.

from __future__ import annotations

import unittest
from pathlib import Path

from restock_monitor.config import AppConfig
from restock_monitor.telegram import TelegramNotifier


def build_config() -> AppConfig:
    return AppConfig(
        project_root=Path("/tmp/project"),
        dotenv_path=Path("/tmp/project/.env"),
        schedule_policy_path=Path("/tmp/project/config/schedule_policy.yaml"),
        selectors_path=Path("/tmp/project/config/selectors.yaml"),
        state_file=Path("/tmp/project/data/state.json"),
        changedetection_base_url="http://127.0.0.1:5000",
        changedetection_api_key="key",
        changedetection_startup_timeout_seconds=180,
        schedule_timezone="Asia/Seoul",
        product_url="https://example.com/product",
        watch_title="Example watch",
        fetch_backend="html_requests",
        browser_fetch_backend="html_webdriver",
        webdriver_delay_seconds=5,
        auto_switch_browser_mode=True,
        browser_mode_recovery_seconds=1800,
        watch_headers={},
        watch_include_filters=[],
        telegram_enabled=True,
        telegram_bot_token="bot-token",
        telegram_chat_id="123",
        telegram_duplicate_window_seconds=1800,
        request_timeout_seconds=20.0,
        retry_attempts=5,
        retry_base_delay_seconds=1.5,
        retry_max_delay_seconds=30.0,
        check_jitter_percent=0.15,
        scheduler_poll_seconds=10,
        off_window_poll_seconds=60,
        dashboard_enabled=True,
        dashboard_host="127.0.0.1",
        dashboard_port=8787,
    )


class DummyHttpClient:
    pass


class TelegramNotifierTests(unittest.TestCase):
    def test_build_restock_alert_text(self) -> None:
        notifier = TelegramNotifier(build_config(), DummyHttpClient())  # type: ignore[arg-type]
        text = notifier.build_restock_alert_text(
            product_name="KHAKI FIELD MECHANICAL 38mm",
            watch_url="https://example.com/product",
            changed_at_epoch=1760000000,
            profile_name="aggressive",
            reasons=["button appeared", "sold-out text removed"],
        )

        self.assertIn("KHAKI FIELD MECHANICAL 38mm", text)
        self.assertIn("button appeared", text)
        self.assertIn("sold-out text removed", text)
        self.assertIn("https://example.com/product", text)
        self.assertIn("KST", text)

    def test_build_status_text(self) -> None:
        notifier = TelegramNotifier(build_config(), DummyHttpClient())  # type: ignore[arg-type]
        text = notifier.build_status_text(
            product_name="KHAKI FIELD MECHANICAL 38mm",
            watch_url="https://example.com/product",
            current_time_epoch=1760000000,
            profile_name="normal",
            watch_paused=False,
            last_checked_epoch=1760000010,
            buy_button_present=True,
            sold_out_text_present=False,
            price_text="USD 699.00",
            last_alert_epoch=1760000020,
            last_alert_reasons=["price changed (USD 710.00 -> USD 699.00)"],
        )

        self.assertIn("Status", text)
        self.assertIn("Buy button present:</b> yes", text)
        self.assertIn("Sold-out text present:</b> no", text)
        self.assertIn("USD 699.00", text)
        self.assertIn("price changed", text)


if __name__ == "__main__":
    unittest.main()
