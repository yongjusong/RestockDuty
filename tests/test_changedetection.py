# Title: changedetection client tests
# Version: 0.1.0
# Note: Verifies watch updates re-fetch the canonical watch object after PUT responses.

from __future__ import annotations

import unittest
from pathlib import Path

from restock_monitor.changedetection import ChangeDetectionClient
from restock_monitor.config import AppConfig


class DummyResponse:
    def __init__(self, *, json_value=None, text: str = "", status_code: int = 200) -> None:
        self._json_value = json_value
        self.text = text
        self.status_code = status_code

    def json(self):
        return self._json_value


class DummyHttpClient:
    def __init__(self, responses):
        self.responses = list(responses)

    def request(self, *args, **kwargs):
        if not self.responses:
            raise AssertionError("No more responses queued")
        return self.responses.pop(0)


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
        telegram_enabled=False,
        telegram_bot_token="",
        telegram_chat_id="",
        telegram_duplicate_window_seconds=1800,
        request_timeout_seconds=20.0,
        retry_attempts=5,
        retry_base_delay_seconds=1.5,
        retry_max_delay_seconds=30.0,
        check_jitter_percent=0.15,
        scheduler_poll_seconds=10,
        off_window_poll_seconds=60,
        dashboard_enabled=False,
        dashboard_host="127.0.0.1",
        dashboard_port=8787,
    )


class ChangeDetectionClientTests(unittest.TestCase):
    def test_update_watch_reloads_watch_after_put(self) -> None:
        http_client = DummyHttpClient(
            [
                DummyResponse(json_value="OK"),
                DummyResponse(json_value={"uuid": "watch-123", "last_checked": 42}),
            ]
        )
        client = ChangeDetectionClient(build_config(), http_client)  # type: ignore[arg-type]

        watch = client.update_watch("watch-123", {"paused": False})

        self.assertEqual(watch["uuid"], "watch-123")
        self.assertEqual(watch["last_checked"], 42)


if __name__ == "__main__":
    unittest.main()
