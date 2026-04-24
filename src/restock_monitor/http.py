# Title: Retrying HTTP client
# Version: 0.1.0
# Note: Wraps requests with exponential backoff, bounded retries, and simple JSON handling for API integrations.

from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Any

import requests


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    attempts: int
    base_delay_seconds: float
    max_delay_seconds: float
    timeout_seconds: float


class RetryingHttpClient:
    def __init__(self, retry_policy: RetryPolicy) -> None:
        self.retry_policy = retry_policy
        self.session = requests.Session()

    def close(self) -> None:
        self.session.close()

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | list[Any] | None = None,
        data: Any = None,
        expected_statuses: set[int] | None = None,
    ) -> requests.Response:
        allowed_statuses = expected_statuses or {200}
        last_error: Exception | None = None

        for attempt in range(1, self.retry_policy.attempts + 1):
            try:
                response = self.session.request(
                    method=method,
                    url=url,
                    headers=headers,
                    params=params,
                    json=json_body,
                    data=data,
                    timeout=self.retry_policy.timeout_seconds,
                )

                if response.status_code in allowed_statuses:
                    return response

                if response.status_code < 500 and response.status_code != 429:
                    response.raise_for_status()

                last_error = requests.HTTPError(
                    f"Unexpected status {response.status_code} for {method} {url}: {response.text[:500]}",
                    response=response,
                )
            except requests.RequestException as exc:
                last_error = exc

            if attempt >= self.retry_policy.attempts:
                break

            backoff_seconds = min(
                self.retry_policy.base_delay_seconds * (2 ** (attempt - 1)),
                self.retry_policy.max_delay_seconds,
            )
            backoff_seconds += random.uniform(0, min(1.0, backoff_seconds / 4))
            time.sleep(backoff_seconds)

        assert last_error is not None
        raise last_error
