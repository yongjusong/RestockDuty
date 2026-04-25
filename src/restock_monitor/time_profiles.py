# Title: Policy-driven monitoring schedules
# Version: 0.2.0
# Note: Loads monitoring schedules from YAML, supports calendar overrides, and resolves the effective policy window.

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml


MINUTES_PER_DAY = 24 * 60
MANUAL_BOOST_NAME = "boost"
MANUAL_BOOST_INTERVAL_SECONDS = 20


@dataclass(frozen=True, slots=True)
class MonitoringProfile:
    name: str
    interval_seconds: int | None
    schedule_name: str
    starts_at: str
    ends_at: str
    policy_reason: str
    policy_key: str
    use_jitter: bool = True

    @property
    def monitoring_enabled(self) -> bool:
        return self.interval_seconds is not None


@dataclass(frozen=True, slots=True)
class PolicyWindow:
    name: str
    start_minute: int
    end_minute: int
    interval_seconds: int | None


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    profile: MonitoringProfile
    next_boundary: datetime
    temporary_aggressive_active: bool

    @property
    def policy_key(self) -> str:
        return self.profile.policy_key


class SchedulePolicyEngine:
    def __init__(
        self,
        *,
        policy_path: Path,
        schedules: dict[str, tuple[PolicyWindow, ...]],
        holiday_overrides: dict[date, str],
        temporary_aggressive_name: str,
        temporary_aggressive_interval_seconds: int,
        temporary_aggressive_duration_hours: int,
    ) -> None:
        self.policy_path = policy_path
        self.schedules = schedules
        self.holiday_overrides = holiday_overrides
        self.temporary_aggressive_name = temporary_aggressive_name
        self.temporary_aggressive_interval_seconds = temporary_aggressive_interval_seconds
        self.temporary_aggressive_duration_hours = temporary_aggressive_duration_hours

    @classmethod
    def from_file(cls, policy_path: Path) -> SchedulePolicyEngine:
        loaded = yaml.safe_load(policy_path.read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"{policy_path} must contain a YAML mapping.")

        raw_schedules = loaded.get("schedules")
        if not isinstance(raw_schedules, dict):
            raise ValueError(f"{policy_path} must define a 'schedules' mapping.")

        schedules = {str(name): _load_schedule_windows(policy_path, str(name), raw_windows) for name, raw_windows in raw_schedules.items()}
        if "weekday" not in schedules or "weekend" not in schedules:
            raise ValueError(f"{policy_path} must define both 'weekday' and 'weekend' schedules.")

        raw_holiday_overrides = loaded.get("holiday_overrides", [])
        if raw_holiday_overrides is None:
            raw_holiday_overrides = []
        if not isinstance(raw_holiday_overrides, list):
            raise ValueError(f"{policy_path} 'holiday_overrides' must be a list.")

        holiday_overrides: dict[date, str] = {}
        for entry in raw_holiday_overrides:
            if not isinstance(entry, dict):
                raise ValueError(f"{policy_path} holiday overrides must be mappings.")
            raw_date = str(entry.get("date") or "").strip()
            schedule_name = str(entry.get("schedule") or "").strip()
            if not raw_date or not schedule_name:
                raise ValueError(f"{policy_path} holiday overrides require 'date' and 'schedule'.")
            override_date = date.fromisoformat(raw_date)
            if schedule_name not in schedules:
                raise ValueError(f"{policy_path} holiday override refers to unknown schedule '{schedule_name}'.")
            holiday_overrides[override_date] = schedule_name

        raw_override = loaded.get("temporary_aggressive", {})
        if not isinstance(raw_override, dict):
            raise ValueError(f"{policy_path} 'temporary_aggressive' must be a mapping.")

        temporary_aggressive_name = str(raw_override.get("name") or "aggressive").strip() or "aggressive"
        temporary_aggressive_interval_seconds = int(raw_override.get("interval_seconds", 45))
        temporary_aggressive_duration_hours = int(raw_override.get("duration_hours", 2))
        if temporary_aggressive_duration_hours <= 0:
            raise ValueError(f"{policy_path} temporary aggressive duration must be positive.")

        return cls(
            policy_path=policy_path,
            schedules=schedules,
            holiday_overrides=holiday_overrides,
            temporary_aggressive_name=temporary_aggressive_name,
            temporary_aggressive_interval_seconds=temporary_aggressive_interval_seconds,
            temporary_aggressive_duration_hours=temporary_aggressive_duration_hours,
        )

    def resolve(
        self,
        current_dt: datetime,
        *,
        manual_boost_until: datetime | None = None,
        temporary_aggressive_until: datetime | None = None,
    ) -> PolicyDecision:
        if manual_boost_until is not None and current_dt < manual_boost_until:
            return self._resolve_manual_boost(current_dt, manual_boost_until)

        if temporary_aggressive_until is not None and current_dt < temporary_aggressive_until:
            return self._resolve_temporary_aggressive(current_dt, temporary_aggressive_until)

        schedule_name = self.schedule_name_for_date(current_dt.date())
        window = self.window_for_datetime(schedule_name, current_dt)
        next_boundary = _datetime_at_minute(current_dt, window.end_minute)
        profile = MonitoringProfile(
            name=window.name,
            interval_seconds=window.interval_seconds,
            schedule_name=schedule_name,
            starts_at=_format_minute(window.start_minute),
            ends_at=_format_minute(window.end_minute),
            policy_reason=f"{schedule_name} schedule",
            policy_key=f"schedule:{schedule_name}:{window.name}:{window.start_minute}:{window.end_minute}:{window.interval_seconds}",
        )
        return PolicyDecision(profile=profile, next_boundary=next_boundary, temporary_aggressive_active=False)

    def seconds_until_next_boundary(
        self,
        current_dt: datetime,
        *,
        manual_boost_until: datetime | None = None,
        temporary_aggressive_until: datetime | None = None,
    ) -> int:
        decision = self.resolve(
            current_dt,
            manual_boost_until=manual_boost_until,
            temporary_aggressive_until=temporary_aggressive_until,
        )
        return max(1, int((decision.next_boundary - current_dt).total_seconds()))

    def compute_temporary_aggressive_until(self, current_dt: datetime) -> datetime:
        return current_dt + timedelta(hours=self.temporary_aggressive_duration_hours)

    def compute_manual_boost_until(self, current_dt: datetime, duration_minutes: int) -> datetime:
        if duration_minutes <= 0:
            raise ValueError("Manual boost duration must be positive.")
        return current_dt + timedelta(minutes=duration_minutes)

    def schedule_name_for_date(self, current_date: date) -> str:
        if current_date in self.holiday_overrides:
            return self.holiday_overrides[current_date]
        return "weekend" if current_date.weekday() >= 5 else "weekday"

    def window_for_datetime(self, schedule_name: str, current_dt: datetime) -> PolicyWindow:
        minute_of_day = current_dt.hour * 60 + current_dt.minute
        for window in self.schedules[schedule_name]:
            if window.start_minute <= minute_of_day < window.end_minute:
                return window
        raise RuntimeError(f"No policy window matched minute {minute_of_day} in schedule '{schedule_name}'.")

    def _resolve_temporary_aggressive(self, current_dt: datetime, temporary_aggressive_until: datetime) -> PolicyDecision:
        profile = MonitoringProfile(
            name=self.temporary_aggressive_name,
            interval_seconds=self.temporary_aggressive_interval_seconds,
            schedule_name="temporary_aggressive",
            starts_at=current_dt.strftime("%H:%M"),
            ends_at=temporary_aggressive_until.astimezone(current_dt.tzinfo).strftime("%H:%M"),
            policy_reason=f"temporary aggressive override until {temporary_aggressive_until.isoformat()}",
            policy_key=(
                "temporary_aggressive:"
                f"{self.temporary_aggressive_name}:{self.temporary_aggressive_interval_seconds}:{temporary_aggressive_until.isoformat()}"
            ),
        )
        return PolicyDecision(profile=profile, next_boundary=temporary_aggressive_until, temporary_aggressive_active=True)

    def _resolve_manual_boost(self, current_dt: datetime, manual_boost_until: datetime) -> PolicyDecision:
        profile = MonitoringProfile(
            name=MANUAL_BOOST_NAME,
            interval_seconds=MANUAL_BOOST_INTERVAL_SECONDS,
            schedule_name="manual_boost",
            starts_at=current_dt.strftime("%H:%M"),
            ends_at=manual_boost_until.astimezone(current_dt.tzinfo).strftime("%H:%M"),
            policy_reason=f"manual boost override until {manual_boost_until.isoformat()}",
            policy_key=f"manual_boost:{MANUAL_BOOST_NAME}:{MANUAL_BOOST_INTERVAL_SECONDS}:{manual_boost_until.isoformat()}",
            use_jitter=False,
        )
        return PolicyDecision(profile=profile, next_boundary=manual_boost_until, temporary_aggressive_active=False)


def _load_schedule_windows(policy_path: Path, schedule_name: str, raw_windows: Any) -> tuple[PolicyWindow, ...]:
    if not isinstance(raw_windows, list) or not raw_windows:
        raise ValueError(f"{policy_path} schedule '{schedule_name}' must be a non-empty list.")

    windows: list[PolicyWindow] = []
    for index, raw_window in enumerate(raw_windows, start=1):
        if not isinstance(raw_window, dict):
            raise ValueError(f"{policy_path} schedule '{schedule_name}' window {index} must be a mapping.")

        name = _normalize_policy_name(raw_window.get("name")).strip()
        start_minute = _parse_hhmm(str(raw_window.get("start") or "").strip())
        end_minute = _parse_hhmm(str(raw_window.get("end") or "").strip(), allow_24_hour=True)
        interval_seconds = raw_window.get("interval_seconds")
        if interval_seconds is not None:
            interval_seconds = int(interval_seconds)
            if interval_seconds <= 0:
                raise ValueError(f"{policy_path} schedule '{schedule_name}' window {index} must have a positive interval.")

        if not name:
            raise ValueError(f"{policy_path} schedule '{schedule_name}' window {index} requires 'name'.")
        if end_minute <= start_minute:
            raise ValueError(f"{policy_path} schedule '{schedule_name}' window {index} must have end after start.")

        windows.append(
            PolicyWindow(
                name=name,
                start_minute=start_minute,
                end_minute=end_minute,
                interval_seconds=interval_seconds,
            )
        )

    _validate_windows(policy_path, schedule_name, windows)
    return tuple(windows)


def _validate_windows(policy_path: Path, schedule_name: str, windows: list[PolicyWindow]) -> None:
    if windows[0].start_minute != 0:
        raise ValueError(f"{policy_path} schedule '{schedule_name}' must start at 00:00.")
    if windows[-1].end_minute != MINUTES_PER_DAY:
        raise ValueError(f"{policy_path} schedule '{schedule_name}' must end at 24:00.")

    for previous, current in zip(windows, windows[1:]):
        if previous.end_minute != current.start_minute:
            raise ValueError(f"{policy_path} schedule '{schedule_name}' must not contain gaps or overlaps.")


def _parse_hhmm(raw_value: str, *, allow_24_hour: bool = False) -> int:
    try:
        hour_text, minute_text = raw_value.split(":", 1)
        hour = int(hour_text)
        minute = int(minute_text)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Invalid time value '{raw_value}'. Expected HH:MM.") from exc

    if minute < 0 or minute >= 60:
        raise ValueError(f"Invalid minute in time value '{raw_value}'.")
    if hour == 24 and minute == 0 and allow_24_hour:
        return MINUTES_PER_DAY
    if hour < 0 or hour >= 24:
        raise ValueError(f"Invalid hour in time value '{raw_value}'.")
    return hour * 60 + minute


def _format_minute(total_minutes: int) -> str:
    if total_minutes >= MINUTES_PER_DAY:
        return "24:00"
    return f"{total_minutes // 60:02d}:{total_minutes % 60:02d}"


def _datetime_at_minute(current_dt: datetime, total_minutes: int) -> datetime:
    if total_minutes >= MINUTES_PER_DAY:
        midnight = current_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        return midnight + timedelta(days=1)

    return current_dt.replace(
        hour=total_minutes // 60,
        minute=total_minutes % 60,
        second=0,
        microsecond=0,
    )


def _normalize_policy_name(raw_value: Any) -> str:
    if raw_value is False:
        return "off"
    if raw_value is True:
        return "on"
    if raw_value is None:
        return ""
    return str(raw_value)
