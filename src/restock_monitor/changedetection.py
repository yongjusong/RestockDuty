# Title: changedetection.io API client
# Version: 0.1.0
# Note: Ensures the target watch exists, applies selector-focused watch configuration, and updates monitoring state.

from __future__ import annotations

from typing import Any

from .config import AppConfig
from .http import RetryingHttpClient


def _interval_payload(total_seconds: int) -> dict[str, int]:
    return {
        "weeks": 0,
        "days": 0,
        "hours": 0,
        "minutes": 0,
        "seconds": max(1, total_seconds),
    }


def _clean_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if value is not None}


class ChangeDetectionClient:
    def __init__(self, config: AppConfig, http_client: RetryingHttpClient) -> None:
        self.config = config
        self.http_client = http_client
        self.api_base_url = f"{self.config.changedetection_base_url}/api/v1"
        self.api_headers = {
            "Content-Type": "application/json",
            "x-api-key": self.config.changedetection_api_key,
        }

    def list_watches(self) -> dict[str, dict[str, Any]]:
        response = self.http_client.request(
            "GET",
            f"{self.api_base_url}/watch",
            headers=self.api_headers,
            expected_statuses={200},
        )
        return response.json()

    def get_watch(self, watch_uuid: str) -> dict[str, Any]:
        response = self.http_client.request(
            "GET",
            f"{self.api_base_url}/watch/{watch_uuid}",
            headers=self.api_headers,
            expected_statuses={200},
        )
        return response.json()

    def get_watch_snapshot(self, watch_uuid: str, timestamp: str | int, *, html: bool = False) -> str | None:
        response = self.http_client.request(
            "GET",
            f"{self.api_base_url}/watch/{watch_uuid}/history/{timestamp}",
            headers=self.api_headers,
            params={"html": "1"} if html else None,
            expected_statuses={200, 404},
        )
        if response.status_code == 404:
            return None
        return response.text

    def create_watch(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = self.http_client.request(
            "POST",
            f"{self.api_base_url}/watch",
            headers=self.api_headers,
            json_body=payload,
            expected_statuses={200, 201},
        )
        return response.json()

    def update_watch(self, watch_uuid: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.http_client.request(
            "PUT",
            f"{self.api_base_url}/watch/{watch_uuid}",
            headers=self.api_headers,
            json_body=payload,
            expected_statuses={200},
        )
        return self.get_watch(watch_uuid)

    def build_full_watch_payload(
        self,
        *,
        paused: bool,
        interval_seconds: int,
        fetch_backend: str | None = None,
    ) -> dict[str, Any]:
        resolved_fetch_backend = fetch_backend or self.config.fetch_backend
        webdriver_delay = self._webdriver_delay_for_backend(resolved_fetch_backend)

        payload = {
            "url": self.config.product_url,
            "title": self.config.watch_title,
            "paused": paused,
            "notification_muted": True,
            "fetch_backend": resolved_fetch_backend,
            "headers": self.config.watch_headers,
            "webdriver_delay": webdriver_delay,
            "include_filters": self.config.watch_include_filters or None,
            "time_between_check_use_default": False,
            "time_between_check": _interval_payload(interval_seconds),
            "processor": "text_json_diff",
        }
        return _clean_payload(payload)

    def build_static_watch_payload(self, *, fetch_backend: str | None = None) -> dict[str, Any]:
        resolved_fetch_backend = fetch_backend or self.config.fetch_backend
        webdriver_delay = self._webdriver_delay_for_backend(resolved_fetch_backend)

        payload = {
            "url": self.config.product_url,
            "title": self.config.watch_title,
            "notification_muted": True,
            "fetch_backend": resolved_fetch_backend,
            "headers": self.config.watch_headers,
            "webdriver_delay": webdriver_delay,
            "include_filters": self.config.watch_include_filters or None,
            "processor": "text_json_diff",
        }
        return _clean_payload(payload)

    def find_existing_watch(self) -> dict[str, Any] | None:
        watches = self.list_watches()
        for watch_uuid, watch in watches.items():
            normalized_watch = dict(watch)
            normalized_watch.setdefault("uuid", str(watch_uuid))
            if watch.get("url") == self.config.product_url or watch.get("link") == self.config.product_url:
                return normalized_watch
        return None

    def _webdriver_delay_for_backend(self, fetch_backend: str) -> int | None:
        if fetch_backend == "html_webdriver":
            return self.config.webdriver_delay_seconds
        return None

    def ensure_watch(
        self,
        *,
        paused: bool,
        interval_seconds: int,
        known_watch_uuid: str | None = None,
        synchronize_existing: bool = False,
        fetch_backend: str | None = None,
    ) -> dict[str, Any]:
        watch: dict[str, Any] | None = None

        if known_watch_uuid:
            try:
                watch = self.get_watch(known_watch_uuid)
            except Exception:
                watch = None

        if watch is None:
            watch = self.find_existing_watch()

        if watch is None:
            created = self.create_watch(
                self.build_full_watch_payload(
                    paused=paused,
                    interval_seconds=interval_seconds,
                    fetch_backend=fetch_backend,
                )
            )
            watch_uuid = created.get("uuid")
            if not watch_uuid:
                raise RuntimeError("changedetection.io did not return a watch UUID after create.")
            return self.get_watch(watch_uuid)

        watch_uuid = str(watch["uuid"])
        if synchronize_existing:
            return self.update_watch(watch_uuid, self.build_static_watch_payload(fetch_backend=fetch_backend))
        return self.get_watch(watch_uuid)

    def pause_watch(self, watch_uuid: str) -> dict[str, Any]:
        return self.update_watch(
            watch_uuid,
            {
                "paused": True,
                "time_between_check_use_default": False,
            },
        )

    def set_watch_interval(self, watch_uuid: str, *, interval_seconds: int, paused: bool = False) -> dict[str, Any]:
        return self.update_watch(
            watch_uuid,
            {
                "paused": paused,
                "time_between_check_use_default": False,
                "time_between_check": _interval_payload(interval_seconds),
            },
        )

    def set_watch_fetch_backend(self, watch_uuid: str, *, fetch_backend: str) -> dict[str, Any]:
        return self.update_watch(
            watch_uuid,
            _clean_payload(
                {
                    "fetch_backend": fetch_backend,
                    "webdriver_delay": self._webdriver_delay_for_backend(fetch_backend),
                }
            ),
        )
