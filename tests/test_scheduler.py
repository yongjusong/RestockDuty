# Title: Scheduler CLI and boost tests
# Version: 0.1.0
# Note: Verifies manual boost activation, overlap prevention, and CLI parsing.

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from restock_monitor.config import AppConfig
from restock_monitor.scheduler import RestockScheduler, build_argument_parser
from restock_monitor.state import StateStore


SEOUL = ZoneInfo("Asia/Seoul")
TEST_POLICY = """
schedules:
  weekday:
    - name: "off"
      start: "00:00"
      end: "09:00"
      interval_seconds:
    - name: normal
      start: "09:00"
      end: "24:00"
      interval_seconds: 180
  weekend:
    - name: relaxed
      start: "00:00"
      end: "24:00"
      interval_seconds: 300

holiday_overrides: []

temporary_aggressive:
  name: aggressive
  interval_seconds: 45
  duration_hours: 2
"""


class SchedulerBoostTests(unittest.TestCase):
    def make_scheduler(self) -> RestockScheduler:
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        config_dir = root / "config"
        config_dir.mkdir()
        policy_path = config_dir / "schedule_policy.yaml"
        policy_path.write_text(TEST_POLICY, encoding="utf-8")
        config = AppConfig(
            project_root=root,
            dotenv_path=root / ".env",
            schedule_policy_path=policy_path,
            selectors_path=config_dir / "selectors.yaml",
            state_file=root / "data" / "state" / "scheduler_state.json",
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
        return RestockScheduler(config)

    def tearDown(self) -> None:
        scheduler = getattr(self, "scheduler", None)
        if scheduler is not None:
            scheduler.close()
        temp_dir = getattr(self, "temp_dir", None)
        if temp_dir is not None:
            temp_dir.cleanup()

    def test_boost_command_parser(self) -> None:
        args = build_argument_parser().parse_args(["boost", "60"])
        self.assertEqual(args.command, "boost")
        self.assertEqual(args.boost_minutes, 60)

    def test_activate_manual_boost_persists_expiry(self) -> None:
        self.scheduler = self.make_scheduler()
        with mock.patch.object(
            self.scheduler,
            "current_time",
            return_value=datetime(2026, 4, 24, 10, 0, tzinfo=SEOUL),
        ):
            self.scheduler.activate_manual_boost_mode(60)

        stored = StateStore(self.scheduler.config.state_file).load()
        self.assertEqual(
            stored.manual_boost_until_epoch,
            int(datetime(2026, 4, 24, 11, 0, tzinfo=SEOUL).timestamp()),
        )

    def test_activate_manual_boost_rejects_overlap(self) -> None:
        self.scheduler = self.make_scheduler()
        store = StateStore(self.scheduler.config.state_file)
        store.save(
            self.scheduler.state.__class__(
                manual_boost_until_epoch=int(datetime(2026, 4, 24, 10, 30, tzinfo=SEOUL).timestamp())
            )
        )

        with mock.patch.object(
            self.scheduler,
            "current_time",
            return_value=datetime(2026, 4, 24, 10, 0, tzinfo=SEOUL),
        ):
            with self.assertRaises(RuntimeError):
                self.scheduler.activate_manual_boost_mode(60)


if __name__ == "__main__":
    unittest.main()
