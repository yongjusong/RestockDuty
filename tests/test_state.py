# Title: State store tests
# Version: 0.1.0
# Note: Verifies that scheduler state persists correctly and can be loaded back without losing values.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from restock_monitor.state import SchedulerState, StateStore


class StateStoreTests(unittest.TestCase):
    def test_state_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            state_path = Path(temp_dir) / "scheduler_state.json"
            store = StateStore(state_path)

            original = SchedulerState(
                watch_uuid="watch-123",
                watch_url="https://example.com",
                last_profile_name="aggressive",
                last_seen_last_checked=100,
                last_alerted_last_changed=200,
                last_applied_interval_seconds=45,
                alert_baselined=True,
            )
            store.save(original)

            loaded = store.load()
            self.assertEqual(original, loaded)


if __name__ == "__main__":
    unittest.main()
