# Title: Resilience tests
# Version: 0.1.0
# Note: Verifies anti-bot detection and automatic fetch backend transition decisions.

from __future__ import annotations

import unittest

from restock_monitor.resilience import (
    decide_fetch_backend_transition,
    detect_anti_bot_html,
    detect_watch_block_reason,
)


class ResilienceTests(unittest.TestCase):
    def test_detect_anti_bot_html(self) -> None:
        html = """
        <html>
          <head><title>403 Forbidden</title></head>
          <body>Access Denied</body>
        </html>
        """

        self.assertEqual(detect_anti_bot_html(html), "HTTP 403")

    def test_detect_watch_block_reason_from_nested_error(self) -> None:
        watch = {
            "uuid": "watch-123",
            "last_error": {
                "message": "403 Forbidden - Access Denied by anti-bot policy",
            },
        }

        self.assertIn("HTTP 403", detect_watch_block_reason(watch) or "")

    def test_switches_to_browser_backend_when_primary_is_blocked(self) -> None:
        decision = decide_fetch_backend_transition(
            primary_backend="html_requests",
            browser_backend="html_webdriver",
            active_backend="html_requests",
            blocked_reason="snapshot matched HTTP 403",
            healthy_snapshot=False,
            last_switch_at_epoch=None,
            now_epoch=1_760_000_000,
            recovery_seconds=1800,
            auto_switch_enabled=True,
        )

        self.assertTrue(decision.should_switch)
        self.assertEqual(decision.target_backend, "html_webdriver")

    def test_switches_back_to_primary_after_browser_stabilizes(self) -> None:
        decision = decide_fetch_backend_transition(
            primary_backend="html_requests",
            browser_backend="html_webdriver",
            active_backend="html_webdriver",
            blocked_reason=None,
            healthy_snapshot=True,
            last_switch_at_epoch=1_760_000_000,
            now_epoch=1_760_001_900,
            recovery_seconds=1800,
            auto_switch_enabled=True,
        )

        self.assertTrue(decision.should_switch)
        self.assertEqual(decision.target_backend, "html_requests")


if __name__ == "__main__":
    unittest.main()
