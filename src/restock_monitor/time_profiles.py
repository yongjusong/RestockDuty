# Title: Monitoring schedule profiles
# Version: 0.1.0
# Note: Resolves Korea-time monitoring windows and computes the next schedule boundary for the scheduler loop.

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta


@dataclass(frozen=True, slots=True)
class MonitoringProfile:
    name: str
    start: time
    end: time
    interval_seconds: int | None

    @property
    def monitoring_enabled(self) -> bool:
        return self.interval_seconds is not None


PROFILES: tuple[MonitoringProfile, ...] = (
    MonitoringProfile(name="off", start=time(0, 0), end=time(9, 0), interval_seconds=None),
    MonitoringProfile(name="aggressive", start=time(9, 0), end=time(11, 0), interval_seconds=45),
    MonitoringProfile(name="normal", start=time(11, 0), end=time(12, 0), interval_seconds=180),
    MonitoringProfile(name="aggressive", start=time(12, 0), end=time(14, 0), interval_seconds=45),
    MonitoringProfile(name="normal", start=time(14, 0), end=time(18, 0), interval_seconds=180),
    MonitoringProfile(name="relaxed", start=time(18, 0), end=time(22, 0), interval_seconds=300),
    MonitoringProfile(name="fast", start=time(22, 0), end=time(23, 59, 59, 999999), interval_seconds=90),
)


def resolve_profile(current_dt: datetime) -> MonitoringProfile:
    current_time = current_dt.timetz().replace(tzinfo=None)
    for profile in PROFILES:
        if profile.start <= current_time < profile.end:
            return profile
    return PROFILES[-1]


def seconds_until_next_boundary(current_dt: datetime) -> int:
    current_time = current_dt.timetz().replace(tzinfo=None)

    boundary_candidates: list[datetime] = []
    for profile in PROFILES[1:]:
        candidate = current_dt.replace(
            hour=profile.start.hour,
            minute=profile.start.minute,
            second=profile.start.second,
            microsecond=profile.start.microsecond,
        )
        if candidate <= current_dt:
            candidate += timedelta(days=1)
        boundary_candidates.append(candidate)

    midnight = current_dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    boundary_candidates.append(midnight)

    next_boundary = min(boundary_candidates)
    delta = next_boundary - current_dt
    return max(1, int(delta.total_seconds()))
