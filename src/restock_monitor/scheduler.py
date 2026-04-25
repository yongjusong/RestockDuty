# Title: Restock scheduler
# Version: 0.1.0
# Note: Orchestrates time-windowed monitoring, interval jitter, duplicate alert suppression, retries, and Telegram notifications.

from __future__ import annotations

import argparse
import json
import logging
import random
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from .changedetection import ChangeDetectionClient
from .config import AppConfig, load_config
from .dashboard import DashboardService
from .http import RetryPolicy, RetryingHttpClient
from .page_state import ProductPageState, detect_alert_reasons, parse_product_page_state
from .resilience import FetchBackendDecision, decide_fetch_backend_transition, detect_anti_bot_html, detect_watch_block_reason
from .state import StateStore, trim_error_event_epochs
from .telegram import TelegramNotifier
from .time_profiles import MonitoringProfile, PolicyDecision, SchedulePolicyEngine


logger = logging.getLogger("restock_monitor")
COMMAND_PATTERN = re.compile(r"^/(test|status)(?:@\w+)?(?:\s|$)", re.IGNORECASE)


def configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )


def compute_jittered_interval(base_seconds: int, jitter_percent: float) -> int:
    spread = max(1, round(base_seconds * jitter_percent))
    return max(1, base_seconds + random.randint(-spread, spread))


@dataclass(frozen=True, slots=True)
class PageRefreshResult:
    page_state: ProductPageState | None
    page_state_updated: bool
    healthy_snapshot: bool
    blocked_reason: str | None = None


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
        self.policy_engine = SchedulePolicyEngine.from_file(self.config.schedule_policy_path)
        self.dashboard_service = DashboardService(
            config=self.config,
            state_store=self.state_store,
            policy_engine=self.policy_engine,
        )
        self.dashboard_start_attempted = False
        self.startup_reconciled = False
        self.last_logged_policy_key: str | None = None

    def close(self) -> None:
        self.dashboard_service.stop()
        self.changedetection_http.close()
        self.telegram_http.close()

    def current_time(self) -> datetime:
        return datetime.now(ZoneInfo(self.config.schedule_timezone))

    def current_fetch_backend(self) -> str:
        backend = (self.state.active_fetch_backend or self.config.fetch_backend).strip() or self.config.fetch_backend
        self.state.active_fetch_backend = backend
        return backend

    def persist_state(self) -> None:
        self.state_store.save(self.state)

    def ensure_dashboard_started(self) -> None:
        if self.dashboard_start_attempted or not self.config.dashboard_enabled:
            return

        self.dashboard_start_attempted = True
        try:
            self.dashboard_service.start()
        except OSError as exc:
            logger.exception(
                "Dashboard failed to start on %s:%s: %s",
                self.config.dashboard_host,
                self.config.dashboard_port,
                exc,
            )

    def record_error(self, message: str, *, timestamp_epoch: int | None = None) -> None:
        event_epoch = timestamp_epoch or int(time.time())
        self.state.error_event_epochs = trim_error_event_epochs(
            [*self.state.error_event_epochs, event_epoch],
            now_epoch=event_epoch,
        )
        self.state.last_error_message = message[:500]
        self.persist_state()

    def run(self, once: bool = False) -> None:
        if not self.config.changedetection_api_key:
            raise RuntimeError("CHD_API_KEY is required in .env before the scheduler can call changedetection.io.")

        self.ensure_dashboard_started()

        while True:
            try:
                self.run_cycle()
            except Exception as exc:
                self.record_error(f"Scheduler cycle failed: {exc}")
                logger.exception("Scheduler cycle failed: %s", exc)

            if once:
                return

            time.sleep(self.sleep_seconds_for_current_window())

    def run_cycle(self) -> None:
        self.refresh_external_policy_overrides()
        now = self.current_time()
        decision = self.resolve_policy(now)
        profile = decision.profile
        desired_interval = profile.interval_seconds or 300
        active_fetch_backend = self.current_fetch_backend()

        watch = self.changedetection_client.ensure_watch(
            paused=not profile.monitoring_enabled,
            interval_seconds=desired_interval,
            known_watch_uuid=self.state.watch_uuid,
            synchronize_existing=not self.startup_reconciled,
            fetch_backend=active_fetch_backend,
        )

        watch_uuid = str(watch["uuid"])
        watch_url = str(watch.get("url") or self.config.product_url)
        self.state.watch_uuid = watch_uuid
        self.state.watch_url = watch_url
        self.state.active_fetch_backend = active_fetch_backend
        self.persist_state()

        expected_paused = not profile.monitoring_enabled
        watch_paused = bool(watch.get("paused", False))
        needs_profile_apply = (
            not self.startup_reconciled
            or self.state.last_policy_key != decision.policy_key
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

        previous_page_state = self.page_state_from_state()
        refresh_result = self.refresh_page_state(watch=watch)
        watch = self.reconcile_fetch_backend(watch=watch, refresh_result=refresh_result)
        current_page_state = refresh_result.page_state
        reasons = detect_alert_reasons(previous_page_state, current_page_state) if current_page_state else []

        self.handle_alert(
            watch=watch,
            profile=profile,
            page_state=current_page_state,
            page_state_updated=refresh_result.page_state_updated,
            reasons=reasons,
        )
        self.process_telegram_commands(watch=watch, profile=profile, page_state=current_page_state)
        self.persist_state()

    def apply_profile(self, *, watch_uuid: str, profile: MonitoringProfile) -> dict:
        self.state.last_profile_name = profile.name
        self.state.last_policy_key = profile.policy_key

        if not profile.monitoring_enabled:
            logger.info(
                "Applying policy %s (%s %s-%s): watch paused.",
                profile.name,
                profile.schedule_name,
                profile.starts_at,
                profile.ends_at,
            )
            updated_watch = self.changedetection_client.pause_watch(watch_uuid)
            self.state.last_applied_interval_seconds = None
            self.persist_state()
            return updated_watch

        interval_seconds = (
            compute_jittered_interval(profile.interval_seconds, self.config.check_jitter_percent)
            if profile.use_jitter
            else profile.interval_seconds
        )
        logger.info(
            "Applying policy %s (%s %s-%s) with interval %ss.",
            profile.name,
            profile.schedule_name,
            profile.starts_at,
            profile.ends_at,
            interval_seconds,
        )
        updated_watch = self.changedetection_client.set_watch_interval(
            watch_uuid,
            interval_seconds=interval_seconds,
            paused=False,
        )
        self.state.last_applied_interval_seconds = interval_seconds
        self.persist_state()
        return updated_watch

    def page_state_from_state(self) -> ProductPageState | None:
        if self.state.last_observed_product_name is None:
            return None

        return ProductPageState(
            product_name=self.state.last_observed_product_name,
            buy_button_present=bool(self.state.last_observed_buy_button_present),
            sold_out_text_present=bool(self.state.last_observed_sold_out_text_present),
            price_text=self.state.last_observed_price_text,
        )

    def store_page_state(self, page_state: ProductPageState, *, last_checked: int) -> None:
        self.state.last_processed_last_checked = last_checked
        self.state.last_snapshot_last_checked = last_checked
        self.state.last_observed_product_name = page_state.product_name
        self.state.last_observed_buy_button_present = page_state.buy_button_present
        self.state.last_observed_sold_out_text_present = page_state.sold_out_text_present
        self.state.last_observed_price_text = page_state.price_text

    def refresh_page_state(self, *, watch: dict) -> PageRefreshResult:
        last_checked = int(watch.get("last_checked") or 0)
        current_page_state = self.page_state_from_state()
        watch_block_reason = detect_watch_block_reason(watch)

        if last_checked <= 0:
            return PageRefreshResult(page_state=current_page_state, page_state_updated=False, healthy_snapshot=False)

        if self.state.last_processed_last_checked == last_checked:
            return PageRefreshResult(page_state=current_page_state, page_state_updated=False, healthy_snapshot=False)

        snapshot_html = self.changedetection_client.get_watch_snapshot(str(watch["uuid"]), "latest", html=True)
        if not snapshot_html:
            if watch_block_reason:
                logger.warning("Fetch backend failure detected for watch %s: %s", watch["uuid"], watch_block_reason)
                self.state.last_processed_last_checked = last_checked
                self.state.last_fetch_backend_blocked_at_epoch = int(time.time())
                self.record_error(f"Fetch backend failure for watch {watch['uuid']}: {watch_block_reason}")
                self.persist_state()
                return PageRefreshResult(
                    page_state=current_page_state,
                    page_state_updated=False,
                    healthy_snapshot=False,
                    blocked_reason=watch_block_reason,
                )

            logger.warning("Latest HTML snapshot is not available for watch %s.", watch["uuid"])
            return PageRefreshResult(page_state=current_page_state, page_state_updated=False, healthy_snapshot=False)

        anti_bot_reason = detect_anti_bot_html(snapshot_html)
        if anti_bot_reason:
            blocked_reason = f"snapshot matched {anti_bot_reason}"
            logger.warning("Blocked product response detected for watch %s: %s", watch["uuid"], blocked_reason)
            self.state.last_processed_last_checked = last_checked
            self.state.last_fetch_backend_blocked_at_epoch = int(time.time())
            self.record_error(f"Blocked product response for watch {watch['uuid']}: {blocked_reason}")
            self.persist_state()
            return PageRefreshResult(
                page_state=current_page_state,
                page_state_updated=False,
                healthy_snapshot=False,
                blocked_reason=blocked_reason,
            )

        try:
            parsed_state = parse_product_page_state(snapshot_html, fallback_title=self.config.watch_title)
        except Exception as exc:
            logger.exception("Failed to parse product page snapshot: %s", exc)
            self.state.last_processed_last_checked = last_checked
            self.record_error(f"Snapshot parse failed for watch {watch['uuid']}: {exc}")
            self.persist_state()
            return PageRefreshResult(page_state=current_page_state, page_state_updated=False, healthy_snapshot=False)

        self.store_page_state(parsed_state, last_checked=last_checked)
        self.state.last_fetch_backend_success_at_epoch = int(time.time())
        self.persist_state()
        return PageRefreshResult(page_state=parsed_state, page_state_updated=True, healthy_snapshot=True)

    def reconcile_fetch_backend(self, *, watch: dict, refresh_result: PageRefreshResult) -> dict:
        current_backend = self.current_fetch_backend()
        now_epoch = int(time.time())

        if refresh_result.blocked_reason:
            self.state.last_fetch_backend_blocked_at_epoch = now_epoch

        decision = decide_fetch_backend_transition(
            primary_backend=self.config.fetch_backend,
            browser_backend=self.config.browser_fetch_backend,
            active_backend=current_backend,
            blocked_reason=refresh_result.blocked_reason,
            healthy_snapshot=refresh_result.healthy_snapshot,
            last_switch_at_epoch=self.state.last_fetch_backend_switch_at_epoch,
            now_epoch=now_epoch,
            recovery_seconds=self.config.browser_mode_recovery_seconds,
            auto_switch_enabled=self.config.auto_switch_browser_mode,
        )

        if not decision.should_switch or decision.target_backend == current_backend:
            return watch

        return self.switch_fetch_backend(
            watch_uuid=str(watch["uuid"]),
            current_backend=current_backend,
            decision=decision,
        )

    def switch_fetch_backend(
        self,
        *,
        watch_uuid: str,
        current_backend: str,
        decision: FetchBackendDecision,
    ) -> dict:
        logger.warning(
            "Fetch backend switch: %s -> %s | reason=%s",
            current_backend,
            decision.target_backend,
            decision.reason or "unspecified",
        )
        updated_watch = self.changedetection_client.set_watch_fetch_backend(
            watch_uuid,
            fetch_backend=decision.target_backend,
        )
        self.state.active_fetch_backend = decision.target_backend
        self.state.last_fetch_backend_switch_at_epoch = int(time.time())
        self.state.last_fetch_backend_switch_reason = decision.reason
        self.persist_state()
        return updated_watch

    def build_alert_signature(self, *, watch_url: str, product_name: str, reasons: list[str], price_text: str | None) -> str:
        return json.dumps(
            {
                "watch_url": watch_url,
                "product_name": product_name,
                "reasons": reasons,
                "price_text": price_text,
            },
            sort_keys=True,
        )

    def should_suppress_duplicate(self, *, signature: str, detected_at_epoch: int) -> bool:
        last_signature = self.state.last_alert_signature
        last_sent_at_epoch = int(self.state.last_alert_sent_at_epoch or 0)
        if not last_signature or signature != last_signature or last_sent_at_epoch <= 0:
            return False

        return detected_at_epoch - last_sent_at_epoch < self.config.telegram_duplicate_window_seconds

    def handle_alert(
        self,
        *,
        watch: dict,
        profile: MonitoringProfile,
        page_state: ProductPageState | None,
        page_state_updated: bool,
        reasons: list[str],
    ) -> None:
        last_changed = int(watch.get("last_changed") or 0)
        detected_at_epoch = last_changed or int(watch.get("last_checked") or 0) or int(time.time())

        if not self.state.alert_baselined:
            self.state.last_alerted_last_changed = last_changed or None
            self.state.alert_baselined = True
            logger.info("Initialized alert baseline from changed_at=%s.", detected_at_epoch)
            return

        if not page_state_updated or page_state is None or not reasons:
            return

        signature = self.build_alert_signature(
            watch_url=str(watch.get("url") or self.config.product_url),
            product_name=page_state.product_name,
            reasons=reasons,
            price_text=page_state.price_text,
        )
        if self.should_suppress_duplicate(signature=signature, detected_at_epoch=detected_at_epoch):
            logger.info("Suppressing duplicate Telegram alert within %ss.", self.config.telegram_duplicate_window_seconds)
            return

        logger.info("Detected alertable product change at %s: %s", detected_at_epoch, ", ".join(reasons))

        if self.telegram_notifier.enabled:
            self.telegram_notifier.send_restock_alert(
                product_name=page_state.product_name,
                watch_url=str(watch.get("url") or self.config.product_url),
                changed_at_epoch=detected_at_epoch,
                profile_name=profile.name,
                reasons=reasons,
            )
            logger.info("Telegram alert delivered for changed_at=%s.", detected_at_epoch)
        else:
            logger.warning("Telegram is disabled or incomplete. Marking alert as handled without delivery.")

        self.state.last_alerted_last_changed = last_changed or self.state.last_alerted_last_changed
        self.state.last_alert_sent_at_epoch = detected_at_epoch
        self.state.last_alert_signature = signature
        self.state.last_alert_reasons = list(reasons)

    def refresh_external_policy_overrides(self) -> None:
        disk_state = self.state_store.load()
        disk_override = disk_state.temporary_aggressive_until_epoch
        memory_override = self.state.temporary_aggressive_until_epoch
        if disk_override != memory_override:
            self.state.temporary_aggressive_until_epoch = disk_override
            if disk_override:
                logger.info("Loaded external temporary aggressive override until %s.", self.format_epoch_kst(disk_override))
            else:
                logger.info("External temporary aggressive override cleared.")

        disk_boost = disk_state.manual_boost_until_epoch
        memory_boost = self.state.manual_boost_until_epoch
        if disk_boost != memory_boost:
            self.state.manual_boost_until_epoch = disk_boost
            if disk_boost:
                logger.info("Loaded external manual boost override until %s.", self.format_epoch_kst(disk_boost))
            else:
                logger.info("External manual boost override cleared.")

    def resolve_policy(self, current_dt: datetime) -> PolicyDecision:
        manual_boost_until = self.current_manual_boost_until(current_dt)
        temporary_until = self.current_temporary_aggressive_until(current_dt)
        decision = self.policy_engine.resolve(
            current_dt,
            manual_boost_until=manual_boost_until,
            temporary_aggressive_until=temporary_until,
        )
        self.log_policy_change(decision)
        return decision

    def current_manual_boost_until(self, current_dt: datetime) -> datetime | None:
        if self.state.manual_boost_until_epoch is None:
            return None

        current_epoch = int(current_dt.timestamp())
        if self.state.manual_boost_until_epoch <= current_epoch:
            logger.info(
                "Manual boost override expired at %s.",
                self.format_epoch_kst(self.state.manual_boost_until_epoch),
            )
            self.state.manual_boost_until_epoch = None
            return None

        return datetime.fromtimestamp(self.state.manual_boost_until_epoch, tz=current_dt.tzinfo)

    def current_temporary_aggressive_until(self, current_dt: datetime) -> datetime | None:
        if self.state.temporary_aggressive_until_epoch is None:
            return None

        current_epoch = int(current_dt.timestamp())
        if self.state.temporary_aggressive_until_epoch <= current_epoch:
            logger.info(
                "Temporary aggressive override expired at %s.",
                self.format_epoch_kst(self.state.temporary_aggressive_until_epoch),
            )
            self.state.temporary_aggressive_until_epoch = None
            return None

        return datetime.fromtimestamp(self.state.temporary_aggressive_until_epoch, tz=current_dt.tzinfo)

    def activate_temporary_aggressive_mode(self) -> None:
        now = self.current_time()
        until_dt = self.policy_engine.compute_temporary_aggressive_until(now)
        self.state.temporary_aggressive_until_epoch = int(until_dt.timestamp())
        logger.info("Temporary aggressive override enabled until %s.", self.format_epoch_kst(self.state.temporary_aggressive_until_epoch))
        self.state_store.save(self.state)

    def activate_manual_boost_mode(self, duration_minutes: int) -> None:
        if duration_minutes <= 0:
            raise ValueError("Boost duration must be positive minutes.")

        now = self.current_time()
        disk_state = self.state_store.load()
        active_until_epoch = disk_state.manual_boost_until_epoch
        current_epoch = int(now.timestamp())
        if active_until_epoch and active_until_epoch > current_epoch:
            raise RuntimeError(
                "Manual boost is already active until "
                f"{self.format_epoch_kst(active_until_epoch)}. Wait for it to expire before starting another boost."
            )

        until_dt = self.policy_engine.compute_manual_boost_until(now, duration_minutes)
        self.state.manual_boost_until_epoch = int(until_dt.timestamp())
        logger.info(
            "Manual boost override enabled for %sm until %s at a fixed 20s interval.",
            duration_minutes,
            self.format_epoch_kst(self.state.manual_boost_until_epoch),
        )
        self.state_store.save(self.state)

    def log_policy_change(self, decision: PolicyDecision) -> None:
        if decision.policy_key == self.last_logged_policy_key:
            return

        logger.info(
            "Policy change: %s -> %s | schedule=%s | interval=%s | window=%s-%s | reason=%s",
            self.last_logged_policy_key or "none",
            decision.policy_key,
            decision.profile.schedule_name,
            decision.profile.interval_seconds,
            decision.profile.starts_at,
            decision.profile.ends_at,
            decision.profile.policy_reason,
        )
        self.last_logged_policy_key = decision.policy_key

    def format_epoch_kst(self, timestamp_epoch: int) -> str:
        return datetime.fromtimestamp(timestamp_epoch, tz=ZoneInfo("Asia/Seoul")).strftime("%Y-%m-%d %H:%M:%S KST")

    def process_telegram_commands(
        self,
        *,
        watch: dict,
        profile: MonitoringProfile,
        page_state: ProductPageState | None,
    ) -> None:
        if not self.telegram_notifier.enabled:
            return

        updates = self.telegram_notifier.get_updates(offset=self.state.telegram_update_offset)
        for update in updates:
            update_id = int(update.get("update_id") or 0)
            if update_id > 0:
                self.state.telegram_update_offset = update_id + 1

            message = update.get("message") or {}
            chat = message.get("chat") or {}
            if str(chat.get("id") or "") != self.config.telegram_chat_id:
                continue

            text = str(message.get("text") or "").strip()
            match = COMMAND_PATTERN.match(text)
            if not match:
                continue

            command = match.group(1).lower()
            if command == "test":
                self.telegram_notifier.send_message(
                    self.telegram_notifier.build_test_alert_text(
                        product_name=(page_state.product_name if page_state else self.config.watch_title),
                        watch_url=str(watch.get("url") or self.config.product_url),
                        timestamp_epoch=int(time.time()),
                    ),
                    disable_web_page_preview=True,
                )
            elif command == "status":
                self.telegram_notifier.send_message(
                    self.telegram_notifier.build_status_text(
                        product_name=(page_state.product_name if page_state else self.config.watch_title),
                        watch_url=str(watch.get("url") or self.config.product_url),
                        current_time_epoch=int(time.time()),
                        profile_name=profile.name,
                        watch_paused=bool(watch.get("paused", False)),
                        last_checked_epoch=int(watch.get("last_checked") or 0) or None,
                        buy_button_present=(page_state.buy_button_present if page_state else None),
                        sold_out_text_present=(page_state.sold_out_text_present if page_state else None),
                        price_text=(page_state.price_text if page_state else None),
                        last_alert_epoch=self.state.last_alert_sent_at_epoch,
                        last_alert_reasons=self.state.last_alert_reasons,
                    ),
                    disable_web_page_preview=True,
                )

    def sleep_seconds_for_current_window(self) -> int:
        now = self.current_time()
        decision = self.resolve_policy(now)
        profile = decision.profile
        boundary_seconds = max(1, int((decision.next_boundary - now).total_seconds()))
        loop_seconds = self.config.scheduler_poll_seconds if profile.monitoring_enabled else self.config.off_window_poll_seconds
        return max(1, min(loop_seconds, boundary_seconds))


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Local changedetection.io restock monitor")
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=("run", "boost"),
        help="Run the scheduler or activate manual boost mode.",
    )
    parser.add_argument(
        "boost_minutes",
        nargs="?",
        type=int,
        help="Boost duration in minutes when using the 'boost' command.",
    )
    parser.add_argument(
        "--aggressive-for-2h",
        action="store_true",
        help="Enable a temporary aggressive policy override for the next two hours.",
    )
    parser.add_argument("--once", action="store_true", help="Run one scheduler cycle and exit.")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_argument_parser().parse_args(argv)
    configure_logging(verbose=args.verbose)

    scheduler = RestockScheduler(load_config())
    try:
        if args.command == "boost":
            if args.boost_minutes is None:
                raise RuntimeError("The boost command requires a duration in minutes, for example: boost 60")
            scheduler.activate_manual_boost_mode(args.boost_minutes)
            return

        if args.aggressive_for_2h:
            scheduler.activate_temporary_aggressive_mode()
        scheduler.run(once=args.once)
    except KeyboardInterrupt:
        logger.info("Received interrupt. Stopping scheduler.")
    finally:
        scheduler.close()


if __name__ == "__main__":
    main(sys.argv[1:])
