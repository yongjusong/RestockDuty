# Title: Local dashboard
# Version: 0.1.0
# Note: Serves a lightweight local HTML dashboard backed by the persisted scheduler state and policy engine.

from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict, dataclass
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from zoneinfo import ZoneInfo

from .config import AppConfig
from .state import SchedulerState, StateStore, trim_error_event_epochs
from .time_profiles import SchedulePolicyEngine


logger = logging.getLogger("restock_monitor.dashboard")


@dataclass(frozen=True, slots=True)
class DashboardSnapshot:
    product_name: str
    watch_url: str
    current_monitoring_mode: str
    current_fetch_backend: str
    last_successful_check_time: str
    last_stock_status: str
    last_alert_sent: str
    error_count_24h: int
    next_scheduled_mode_change: str
    generated_at: str

    def to_payload(self) -> dict[str, Any]:
        return asdict(self)


def build_dashboard_snapshot(
    *,
    config: AppConfig,
    state_store: StateStore,
    policy_engine: SchedulePolicyEngine,
    current_dt: datetime | None = None,
) -> DashboardSnapshot:
    timezone = ZoneInfo(config.schedule_timezone)
    now = current_dt or datetime.now(timezone)
    state = state_store.load()
    manual_boost_until = _manual_boost_until(state=state, timezone=timezone, now_epoch=int(now.timestamp()))
    temporary_until = _temporary_aggressive_until(state=state, timezone=timezone, now_epoch=int(now.timestamp()))
    current_decision = policy_engine.resolve(
        now,
        manual_boost_until=manual_boost_until,
        temporary_aggressive_until=temporary_until,
    )
    next_decision = policy_engine.resolve(
        current_decision.next_boundary,
        manual_boost_until=manual_boost_until,
        temporary_aggressive_until=temporary_until,
    )

    error_count_24h = len(trim_error_event_epochs(state.error_event_epochs, now_epoch=int(now.timestamp())))
    profile_label = current_decision.profile.name
    if current_decision.temporary_aggressive_active:
        profile_label = f"{profile_label} (temporary override)"

    next_change_label = (
        f"{_format_datetime(current_decision.next_boundary)}"
        f" -> {next_decision.profile.name} [{_format_label(next_decision.profile.schedule_name)}]"
    )

    return DashboardSnapshot(
        product_name=state.last_observed_product_name or config.watch_title,
        watch_url=state.watch_url or config.product_url,
        current_monitoring_mode=f"{profile_label} [{_format_label(current_decision.profile.schedule_name)}]",
        current_fetch_backend=state.active_fetch_backend or config.fetch_backend,
        last_successful_check_time=_format_optional_epoch(
            state.last_fetch_backend_success_at_epoch or state.last_seen_last_checked,
            timezone=timezone,
        ),
        last_stock_status=_stock_status_label(state),
        last_alert_sent=_format_optional_epoch(state.last_alert_sent_at_epoch, timezone=timezone),
        error_count_24h=error_count_24h,
        next_scheduled_mode_change=next_change_label,
        generated_at=_format_datetime(now),
    )


class DashboardService:
    def __init__(
        self,
        *,
        config: AppConfig,
        state_store: StateStore,
        policy_engine: SchedulePolicyEngine,
    ) -> None:
        self.config = config
        self.state_store = state_store
        self.policy_engine = policy_engine
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        if self.httpd is not None:
            return

        service = self

        class DashboardRequestHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                service.handle_get(self)

            def log_message(self, format: str, *args: object) -> None:
                logger.debug("Dashboard request: " + format, *args)

        self.httpd = ThreadingHTTPServer((self.config.dashboard_host, self.config.dashboard_port), DashboardRequestHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="restock-dashboard", daemon=True)
        self.thread.start()
        logger.info(
            "Dashboard available at http://%s:%s",
            self.config.dashboard_host,
            self.config.dashboard_port,
        )

    def stop(self) -> None:
        if self.httpd is None:
            return

        self.httpd.shutdown()
        self.httpd.server_close()
        if self.thread is not None:
            self.thread.join(timeout=2)
        self.httpd = None
        self.thread = None

    def handle_get(self, handler: BaseHTTPRequestHandler) -> None:
        if handler.path in {"/", "/index.html"}:
            snapshot = build_dashboard_snapshot(
                config=self.config,
                state_store=self.state_store,
                policy_engine=self.policy_engine,
            )
            self._write_html(handler, render_dashboard_html(snapshot))
            return

        if handler.path == "/api/status.json":
            snapshot = build_dashboard_snapshot(
                config=self.config,
                state_store=self.state_store,
                policy_engine=self.policy_engine,
            )
            self._write_json(handler, snapshot.to_payload())
            return

        self._write_not_found(handler)

    @staticmethod
    def _write_html(handler: BaseHTTPRequestHandler, html: str) -> None:
        encoded = html.encode("utf-8")
        handler.send_response(200)
        handler.send_header("Content-Type", "text/html; charset=utf-8")
        handler.send_header("Content-Length", str(len(encoded)))
        handler.end_headers()
        handler.wfile.write(encoded)

    @staticmethod
    def _write_json(handler: BaseHTTPRequestHandler, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        handler.send_response(200)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(encoded)))
        handler.end_headers()
        handler.wfile.write(encoded)

    @staticmethod
    def _write_not_found(handler: BaseHTTPRequestHandler) -> None:
        handler.send_response(404)
        handler.send_header("Content-Type", "text/plain; charset=utf-8")
        handler.end_headers()
        handler.wfile.write(b"Not found")


def render_dashboard_html(snapshot: DashboardSnapshot) -> str:
    cards = [
        ("Current Monitoring Mode", snapshot.current_monitoring_mode),
        ("Last Successful Check", snapshot.last_successful_check_time),
        ("Last Stock Status", snapshot.last_stock_status),
        ("Last Alert Sent", snapshot.last_alert_sent),
        ("Error Count (24h)", str(snapshot.error_count_24h)),
        ("Next Scheduled Mode Change", snapshot.next_scheduled_mode_change),
    ]
    cards_html = "".join(
        (
            '<section class="card">'
            f'<h2>{escape(label)}</h2>'
            f'<p>{escape(value)}</p>'
            "</section>"
        )
        for label, value in cards
    )

    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>RestockDuty Dashboard</title>
    <style>
      :root {{
        --bg-top: #f3efe4;
        --bg-bottom: #d9e4ef;
        --card: rgba(255, 252, 247, 0.88);
        --ink: #18222d;
        --muted: #536272;
        --line: rgba(24, 34, 45, 0.12);
        --accent: #9c4f2d;
      }}
      * {{ box-sizing: border-box; }}
      body {{
        margin: 0;
        min-height: 100vh;
        font-family: "Avenir Next", "Helvetica Neue", sans-serif;
        color: var(--ink);
        background:
          radial-gradient(circle at top left, rgba(156, 79, 45, 0.16), transparent 32%),
          linear-gradient(180deg, var(--bg-top), var(--bg-bottom));
      }}
      main {{
        width: min(1040px, calc(100% - 32px));
        margin: 40px auto;
      }}
      header {{
        margin-bottom: 20px;
        padding: 24px 28px;
        border: 1px solid var(--line);
        border-radius: 24px;
        background: rgba(255, 255, 255, 0.56);
        backdrop-filter: blur(16px);
      }}
      h1 {{
        margin: 0;
        font-size: clamp(28px, 4vw, 42px);
        line-height: 1;
        letter-spacing: -0.03em;
      }}
      .meta {{
        margin-top: 10px;
        color: var(--muted);
        font-size: 14px;
      }}
      .meta a {{
        color: var(--accent);
        text-decoration: none;
      }}
      .grid {{
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
        gap: 16px;
      }}
      .card {{
        min-height: 152px;
        padding: 20px;
        border: 1px solid var(--line);
        border-radius: 22px;
        background: var(--card);
        box-shadow: 0 18px 40px rgba(24, 34, 45, 0.06);
      }}
      .card h2 {{
        margin: 0 0 12px;
        font-size: 12px;
        text-transform: uppercase;
        letter-spacing: 0.12em;
        color: var(--muted);
      }}
      .card p {{
        margin: 0;
        font-size: 22px;
        line-height: 1.25;
        word-break: break-word;
      }}
      @media (max-width: 640px) {{
        main {{ width: min(100% - 20px, 1040px); margin: 20px auto; }}
        header {{ padding: 20px; border-radius: 20px; }}
        .card {{ min-height: auto; border-radius: 18px; }}
        .card p {{ font-size: 20px; }}
      }}
    </style>
  </head>
  <body>
    <main>
      <header>
        <h1>{escape(snapshot.product_name)}</h1>
        <div class="meta">
          Dashboard generated at {escape(snapshot.generated_at)} ·
          Fetch backend: {escape(snapshot.current_fetch_backend)} ·
          <a href="{escape(snapshot.watch_url)}">Product page</a> ·
          <a href="/api/status.json">JSON</a>
        </div>
      </header>
      <div class="grid">
        {cards_html}
      </div>
    </main>
  </body>
</html>
"""


def _stock_status_label(state: SchedulerState) -> str:
    if state.last_observed_buy_button_present:
        return "In stock"
    if state.last_observed_sold_out_text_present:
        return "Out of stock"
    if state.last_observed_product_name:
        return "Unknown"
    return "Never observed"


def _temporary_aggressive_until(
    *,
    state: SchedulerState,
    timezone: ZoneInfo,
    now_epoch: int,
) -> datetime | None:
    if state.temporary_aggressive_until_epoch is None:
        return None
    if state.temporary_aggressive_until_epoch <= now_epoch:
        return None
    return datetime.fromtimestamp(state.temporary_aggressive_until_epoch, tz=timezone)


def _manual_boost_until(
    *,
    state: SchedulerState,
    timezone: ZoneInfo,
    now_epoch: int,
) -> datetime | None:
    if state.manual_boost_until_epoch is None:
        return None
    if state.manual_boost_until_epoch <= now_epoch:
        return None
    return datetime.fromtimestamp(state.manual_boost_until_epoch, tz=timezone)


def _format_optional_epoch(timestamp_epoch: int | None, *, timezone: ZoneInfo) -> str:
    if not timestamp_epoch:
        return "Never"
    return _format_datetime(datetime.fromtimestamp(timestamp_epoch, tz=timezone))


def _format_datetime(value: datetime) -> str:
    timezone_label = value.tzname() or "KST"
    return f"{value.strftime('%Y-%m-%d %H:%M:%S')} {timezone_label}"


def _format_label(raw_value: str) -> str:
    return raw_value.replace("_", " ")
