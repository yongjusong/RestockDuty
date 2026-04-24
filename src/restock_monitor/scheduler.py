# Title: Restock scheduler
# Version: 0.1.0
# Note: Orchestrates time-windowed monitoring, interval jitter, duplicate alert suppression, retries, and Telegram notifications.

from __future__ import annotations

import argparse
import logging
import random
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from .changedetection import ChangeDetectionClient
from .config import AppConfig, load_config
from .http import RetryPolicy, RetryingHttpClient
from .state import StateStore
from .telegram import TelegramNotifier
from .time_profiles import MonitoringProfile, resolve_profile, seconds_until_next_boundary


logger = logging.getLogger("restock_monitor")


def configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )


def compute_jittered_interval(base_seconds: int, jitter_percent: float) -> int:
    spread = max(1, round(base_seconds * jitter_percent))
    return max(1, base_seconds + random.randint(-spread, spread))


class RestockScheduler:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.retry_policy = RetryPolicy(
            attempts=self.config.retry_attempts,
            base_delay_seconds=self.config.retry_base_delay_seconds,
            max_delay_seconds=self.config.retry_max_delay_seconds,
            timeout_seconds=self.config.request_timeout_seconds,
        )
        self.state_store = StateStore(self.config.state_file)
        self.state = self.state_store.load()
        self.changedetection_http = RetryingHttpClient(self.retry_policy)
        self.telegram_http = RetryingHttpClient(self.retry_policy)
        self.changedetection_client = ChangeDetectionClient(self.config, self.changedetection_http)
        self.telegram_notifier = TelegramNotifier(self.config, self.telegram_http)
        self.startup_reconciled = False

    def close(self) -> None:
        self.changedetection_http.close()
        self.telegram_http.close()

    def current_time(self) -> datetime:
        return datetime.now(ZoneInfo(self.config.schedule_timezone))

    def run(self, once: bool = False) -> None:
        if not self.config.changedetection_api_key:
            raise RuntimeError("CHD_API_KEY is required in .env before the scheduler can call changedetection.io.")

        while True:
            try:
                self.run_cycle()
            except Exception as exc:
                logger.exception("Scheduler cycle failed: %s", exc)

            if once:
                return

            time.sleep(self.sleep_seconds_for_current_window())

    def run_cycle(self) -> None:
        now = self.current_time()
        profile = resolve_profile(now)
        desired_interval = profile.interval_seconds or 300

        watch = self.changedetection_client.ensure_watch(
            paused=not profile.monitoring_enabled,
            interval_seconds=desired_interval,
            known_watch_uuid=self.state.watch_uuid,
            synchronize_existing=not self.startup_reconciled,
        )

        watch_uuid = str(watch["uuid"])
        watch_url = str(watch.get("url") or self.config.product_url)
        self.state.watch_uuid = watch_uuid
        self.state.watch_url = watch_url

        expected_paused = not profile.monitoring_enabled
        watch_paused = bool(watch.get("paused", False))
        needs_profile_apply = (
            not self.startup_reconciled
            or self.state.last_profile_name != profile.name
            or watch_paused != expected_paused
        )

        if needs_profile_apply:
            watch = self.apply_profile(watch_uuid=watch_uuid, profile=profile)
            self.startup_reconciled = True
            self.state.last_seen_last_checked = int(watch.get("last_checked") or 0)

        last_checked = int(watch.get("last_checked") or 0)
        if self.state.last_seen_last_checked is None:
            self.state.last_seen_last_checked = last_checked
        elif profile.monitoring_enabled and last_checked != self.state.last_seen_last_checked:
            logger.info("Watch check observed at %s. Applying a new jittered interval.", last_checked)
            self.state.last_seen_last_checked = last_checked
            watch = self.apply_profile(watch_uuid=watch_uuid, profile=profile)

        self.handle_alert(watch=watch, profile=profile)
        self.state_store.save(self.state)

    def apply_profile(self, *, watch_uuid: str, profile: MonitoringProfile) -> dict:
        self.state.last_profile_name = profile.name

        if not profile.monitoring_enabled:
            logger.info("Applying profile %s: watch paused.", profile.name)
            updated_watch = self.changedetection_client.pause_watch(watch_uuid)
            self.state.last_applied_interval_seconds = None
            return updated_watch

        interval_seconds = compute_jittered_interval(profile.interval_seconds, self.config.check_jitter_percent)
        logger.info("Applying profile %s with interval %ss.", profile.name, interval_seconds)
        updated_watch = self.changedetection_client.set_watch_interval(
            watch_uuid,
            interval_seconds=interval_seconds,
            paused=False,
        )
        self.state.last_applied_interval_seconds = interval_seconds
        return updated_watch

    def handle_alert(self, *, watch: dict, profile: MonitoringProfile) -> None:
        last_changed = int(watch.get("last_changed") or 0)
        if not self.state.alert_baselined:
            self.state.last_alerted_last_changed = last_changed
            self.state.alert_baselined = True
            logger.info("Initialized alert baseline from last_changed=%s.", last_changed)
            return

        last_alerted = int(self.state.last_alerted_last_changed or 0)
        if last_changed <= 0 or last_changed <= last_alerted:
            return

        logger.info("Detected new restock change at %s.", last_changed)

        if self.telegram_notifier.enabled:
            self.telegram_notifier.send_restock_alert(
                watch_url=str(watch.get("url") or self.config.product_url),
                changed_at_epoch=last_changed,
                profile_name=profile.name,
            )
            logger.info("Telegram alert delivered for last_changed=%s.", last_changed)
        else:
            logger.warning("Telegram is disabled or incomplete. Marking alert as handled without delivery.")

        self.state.last_alerted_last_changed = last_changed

    def sleep_seconds_for_current_window(self) -> int:
        now = self.current_time()
        profile = resolve_profile(now)
        boundary_seconds = seconds_until_next_boundary(now)
        loop_seconds = self.config.scheduler_poll_seconds if profile.monitoring_enabled else self.config.off_window_poll_seconds
        return max(1, min(loop_seconds, boundary_seconds))


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Local changedetection.io restock monitor")
    parser.add_argument("--once", action="store_true", help="Run one scheduler cycle and exit.")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_argument_parser().parse_args(argv)
    configure_logging(verbose=args.verbose)

    scheduler = RestockScheduler(load_config())
    try:
        scheduler.run(once=args.once)
    except KeyboardInterrupt:
        logger.info("Received interrupt. Stopping scheduler.")
    finally:
        scheduler.close()


if __name__ == "__main__":
    main(sys.argv[1:])
