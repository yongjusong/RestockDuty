# Title: Persistent scheduler state
# Version: 0.1.0
# Note: Stores watch identity, last-seen timestamps, and duplicate suppression markers across restarts.

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(slots=True)
class SchedulerState:
    watch_uuid: str | None = None
    watch_url: str | None = None
    last_profile_name: str | None = None
    last_seen_last_checked: int | None = None
    last_alerted_last_changed: int | None = None
    last_applied_interval_seconds: int | None = None
    alert_baselined: bool = False


class StateStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> SchedulerState:
        if not self.path.exists():
            return SchedulerState()

        raw_data = json.loads(self.path.read_text(encoding="utf-8"))
        return SchedulerState(**raw_data)

    def save(self, state: SchedulerState) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_suffix(".tmp")
        temp_path.write_text(json.dumps(asdict(state), indent=2, sort_keys=True), encoding="utf-8")
        temp_path.replace(self.path)
