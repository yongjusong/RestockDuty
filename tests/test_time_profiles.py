# Title: Schedule policy engine tests
# Version: 0.2.0
# Note: Verifies weekday/weekend schedules, holiday overrides, temporary aggressive mode, and boundary calculations.

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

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
    - name: "off"
      start: "00:00"
      end: "10:00"
      interval_seconds:
    - name: relaxed
      start: "10:00"
      end: "24:00"
      interval_seconds: 300
  holiday:
    - name: fast
      start: "00:00"
      end: "24:00"
      interval_seconds: 90

holiday_overrides:
  - date: "2026-05-05"
    schedule: holiday

temporary_aggressive:
  name: aggressive
  interval_seconds: 45
  duration_hours: 2
"""


class TimeProfileTests(unittest.TestCase):
    def make_engine(self) -> SchedulePolicyEngine:
        self.temp_dir = tempfile.TemporaryDirectory()
        policy_path = Path(self.temp_dir.name) / "schedule_policy.yaml"
        policy_path.write_text(TEST_POLICY, encoding="utf-8")
        return SchedulePolicyEngine.from_file(policy_path)

    def tearDown(self) -> None:
        temp_dir = getattr(self, "temp_dir", None)
        if temp_dir is not None:
            temp_dir.cleanup()

    def test_weekday_and_weekend_profiles(self) -> None:
        engine = self.make_engine()

        weekday_decision = engine.resolve(datetime(2026, 4, 24, 9, 30, tzinfo=SEOUL))
        weekend_decision = engine.resolve(datetime(2026, 4, 25, 9, 30, tzinfo=SEOUL))

        self.assertEqual(weekday_decision.profile.schedule_name, "weekday")
        self.assertEqual(weekday_decision.profile.name, "aggressive")
        self.assertEqual(weekday_decision.profile.interval_seconds, 45)

        self.assertEqual(weekend_decision.profile.schedule_name, "weekend")
        self.assertEqual(weekend_decision.profile.name, "off")
        self.assertIsNone(weekend_decision.profile.interval_seconds)

    def test_holiday_override(self) -> None:
        engine = self.make_engine()

        decision = engine.resolve(datetime(2026, 5, 5, 9, 30, tzinfo=SEOUL))

        self.assertEqual(decision.profile.schedule_name, "holiday")
        self.assertEqual(decision.profile.name, "fast")
        self.assertEqual(decision.profile.interval_seconds, 90)

    def test_temporary_aggressive_override_for_two_hours(self) -> None:
        engine = self.make_engine()
        current_dt = datetime(2026, 4, 24, 21, 30, tzinfo=SEOUL)
        until_dt = engine.compute_temporary_aggressive_until(current_dt)

        decision = engine.resolve(current_dt, temporary_aggressive_until=until_dt)

        self.assertTrue(decision.temporary_aggressive_active)
        self.assertEqual(decision.profile.schedule_name, "temporary_aggressive")
        self.assertEqual(decision.profile.name, "aggressive")
        self.assertEqual(decision.profile.interval_seconds, 45)
        self.assertEqual(int((decision.next_boundary - current_dt).total_seconds()), 7200)

    def test_manual_boost_override_uses_fixed_20_second_interval(self) -> None:
        engine = self.make_engine()
        current_dt = datetime(2026, 4, 24, 10, 30, tzinfo=SEOUL)
        boost_until = engine.compute_manual_boost_until(current_dt, 60)
        aggressive_until = engine.compute_temporary_aggressive_until(current_dt)

        decision = engine.resolve(
            current_dt,
            manual_boost_until=boost_until,
            temporary_aggressive_until=aggressive_until,
        )

        self.assertEqual(decision.profile.schedule_name, "manual_boost")
        self.assertEqual(decision.profile.name, "boost")
        self.assertEqual(decision.profile.interval_seconds, 20)
        self.assertFalse(decision.profile.use_jitter)
        self.assertEqual(int((decision.next_boundary - current_dt).total_seconds()), 3600)

    def test_seconds_until_next_boundary(self) -> None:
        engine = self.make_engine()
        current_dt = datetime(2026, 4, 24, 10, 59, 30, tzinfo=SEOUL)

        self.assertEqual(engine.seconds_until_next_boundary(current_dt), 30)


if __name__ == "__main__":
    unittest.main()
