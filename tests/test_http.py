# Title: HTTP retry tests
# Version: 0.1.0
# Note: Verifies exponential backoff retries transient server failures before succeeding.

from __future__ import annotations

import unittest
from unittest import mock

import requests

from restock_monitor.http import RetryPolicy, RetryingHttpClient


class DummyResponse:
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code = status_code
        self.text = text

    def raise_for_status(self) -> None:
        raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


class RetryingHttpClientTests(unittest.TestCase):
    def test_retries_transient_server_error_with_backoff(self) -> None:
        client = RetryingHttpClient(
            RetryPolicy(
                attempts=3,
                base_delay_seconds=1.0,
                max_delay_seconds=10.0,
                timeout_seconds=5.0,
            )
        )

        try:
            with (
                mock.patch.object(
                    client.session,
                    "request",
                    side_effect=[DummyResponse(500, "upstream error"), DummyResponse(200, "ok")],
                ),
                mock.patch("restock_monitor.http.random.uniform", return_value=0.0),
                mock.patch("restock_monitor.http.time.sleep") as sleep_mock,
            ):
                response = client.request("GET", "https://example.com")
        finally:
            client.close()

        self.assertEqual(response.status_code, 200)
        sleep_mock.assert_called_once_with(1.0)


if __name__ == "__main__":
    unittest.main()
