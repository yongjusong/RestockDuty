# Title: Schedule profile tests
# Version: 0.1.0
# Note: Verifies Korea-time profile selection and schedule boundary calculations for the monitoring windows.

from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from restock_monitor.time_profiles import resolve_profile, seconds_until_next_boundary


SEOUL = ZoneInfo("Asia/Seoul")


class TimeProfileTests(unittest.TestCase):
    def test_profile_boundaries(self) -> None:
        cases = [
            (datetime(2026, 4, 24, 0, 0, tzinfo=SEOUL), "off", None),
            (datetime(2026, 4, 24, 8, 59, 59, tzinfo=SEOUL), "off", None),
            (datetime(2026, 4, 24, 9, 0, tzinfo=SEOUL), "aggressive", 45),
            (datetime(2026, 4, 24, 10, 59, 59, tzinfo=SEOUL), "aggressive", 45),
            (datetime(2026, 4, 24, 11, 0, tzinfo=SEOUL), "normal", 180),
            (datetime(2026, 4, 24, 12, 0, tzinfo=SEOUL), "aggressive", 45),
            (datetime(2026, 4, 24, 14, 0, tzinfo=SEOUL), "normal", 180),
            (datetime(2026, 4, 24, 18, 0, tzinfo=SEOUL), "relaxed", 300),
            (datetime(2026, 4, 24, 22, 0, tzinfo=SEOUL), "fast", 90),
            (datetime(2026, 4, 24, 23, 59, 58, tzinfo=SEOUL), "fast", 90),
        ]

        for current_dt, expected_name, expected_interval in cases:
            with self.subTest(current_dt=current_dt.isoformat()):
                profile = resolve_profile(current_dt)
                self.assertEqual(profile.name, expected_name)
                self.assertEqual(profile.interval_seconds, expected_interval)

    def test_seconds_until_next_boundary(self) -> None:
        current_dt = datetime(2026, 4, 24, 10, 59, 30, tzinfo=SEOUL)
        self.assertEqual(seconds_until_next_boundary(current_dt), 30)


if __name__ == "__main__":
    unittest.main()
