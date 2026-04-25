# Title: Dashboard tests
# Version: 0.1.0
# Note: Verifies the lightweight dashboard snapshot contents from persisted scheduler state and policy data.

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from restock_monitor.config import AppConfig
from restock_monitor.dashboard import build_dashboard_snapshot
from restock_monitor.state import SchedulerState, StateStore
from restock_monitor.time_profiles import SchedulePolicyEngine


SEOUL = ZoneInfo("Asia/Seoul")
TEST_POLICY = """
schedules:
  weekday:
    - name: "off"
      start: "00:00"
      end: "09:00"
      interval_seconds:
    - name: aggressive
      start: "09:00"
      end: "11:00"
      interval_seconds: 45
    - name: normal
      start: "11:00"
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


class DashboardTests(unittest.TestCase):
    def test_build_dashboard_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_dir = root / "config"
            config_dir.mkdir()
            policy_path = config_dir / "schedule_policy.yaml"
            policy_path.write_text(TEST_POLICY, encoding="utf-8")
            state_path = root / "data" / "state" / "scheduler_state.json"
            store = StateStore(state_path)
            store.save(
                SchedulerState(
                    watch_url="https://example.com/product",
                    active_fetch_backend="html_requests",
                    last_fetch_backend_success_at_epoch=int(datetime(2026, 4, 24, 10, 5, tzinfo=SEOUL).timestamp()),
                    last_observed_product_name="Hamilton Example",
                    last_observed_sold_out_text_present=True,
                    last_alert_sent_at_epoch=int(datetime(2026, 4, 24, 10, 10, tzinfo=SEOUL).timestamp()),
                    error_event_epochs=[
                        int(datetime(2026, 4, 24, 9, 0, tzinfo=SEOUL).timestamp()),
                        int(datetime(2026, 4, 23, 7, 0, tzinfo=SEOUL).timestamp()),
                    ],
                )
            )

            config = AppConfig(
                project_root=root,
                dotenv_path=root / ".env",
                schedule_policy_path=policy_path,
                selectors_path=config_dir / "selectors.yaml",
                state_file=state_path,
                changedetection_base_url="http://127.0.0.1:5000",
                changedetection_api_key="key",
                changedetection_startup_timeout_seconds=180,
                schedule_timezone="Asia/Seoul",
                product_url="https://example.com/product",
                watch_title="Hamilton Example",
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
            policy_engine = SchedulePolicyEngine.from_file(policy_path)

            snapshot = build_dashboard_snapshot(
                config=config,
                state_store=store,
                policy_engine=policy_engine,
                current_dt=datetime(2026, 4, 24, 10, 30, tzinfo=SEOUL),
            )

            self.assertEqual(snapshot.current_monitoring_mode, "aggressive [weekday]")
            self.assertEqual(snapshot.last_stock_status, "Out of stock")
            self.assertEqual(snapshot.error_count_24h, 1)
            self.assertEqual(snapshot.current_fetch_backend, "html_requests")
            self.assertIn("2026-04-24 11:00:00 KST -> normal [weekday]", snapshot.next_scheduled_mode_change)
            self.assertEqual(snapshot.last_successful_check_time, "2026-04-24 10:05:00 KST")
            self.assertEqual(snapshot.last_alert_sent, "2026-04-24 10:10:00 KST")


if __name__ == "__main__":
    unittest.main()
