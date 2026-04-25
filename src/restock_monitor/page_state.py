# Title: Product page state parser
# Version: 0.1.0
# Note: Extracts the stock-related page state needed for alert reasoning from Lotte Duty Free HTML snapshots.

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html import unescape


PRODUCT_DATA_PATTERN = re.compile(r"var prd = (\{.*?\});\s*var onOff", re.DOTALL)
BUY_CONTROLS_PATTERN = re.compile(
    r"<div\b[^>]*class=[\"'][^\"']*(?:\bbuyBtn\b[^\"']*\bproduct_buyBtn\b|\bproduct_buyBtn\b[^\"']*\bbuyBtn\b)[^\"']*[\"'][^>]*>"
    r"(?P<body>.*?)"
    r"</div>",
    re.IGNORECASE | re.DOTALL,
)
BUY_NOW_ACTION_PATTERN = re.compile(
    r"<a\b[^>]*(?:cartPopup\(\s*'cartForm'\s*,\s*'2'\s*\)|cartLayerPop\([^>]*,\s*'2'\s*,)[^>]*>",
    re.IGNORECASE | re.DOTALL,
)
BUY_NOW_TEXT_PATTERN = re.compile(r"<a\b[^>]*>.*?(?:바로\s*구매|Order\s*now).*?</a>", re.IGNORECASE | re.DOTALL)
RESTOCK_ACTION_PATTERN = re.compile(r"<a\b[^>]*loginClick\(\s*'restock'", re.IGNORECASE | re.DOTALL)
SOLD_OUT_TEXT_PATTERN = re.compile(r"(?:일시\s*품절|Temporarily\s+out\s+of\s+stock)", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ProductPageState:
    product_name: str
    buy_button_present: bool
    sold_out_text_present: bool
    price_text: str | None


def _extract_product_payload(html: str) -> dict:
    match = PRODUCT_DATA_PATTERN.search(html)
    if not match:
        return {}

    try:
        loaded = json.loads(match.group(1))
    except json.JSONDecodeError:
        return {}

    return loaded if isinstance(loaded, dict) else {}


def _extract_price_text(product_payload: dict) -> str | None:
    price_value = str(product_payload.get("saleUntPrc") or product_payload.get("saleUntPrcGlbl") or "").strip()
    if not price_value:
        return None

    currency = str(product_payload.get("srpCrcCd") or product_payload.get("glblCrcCd") or "").strip()
    return f"{currency} {price_value}".strip()


def _extract_buy_controls_html(html: str) -> str:
    match = BUY_CONTROLS_PATTERN.search(html)
    if not match:
        return ""
    return unescape(match.group("body"))


def _has_buy_now_button(buy_controls_html: str) -> bool:
    return bool(BUY_NOW_ACTION_PATTERN.search(buy_controls_html) or BUY_NOW_TEXT_PATTERN.search(buy_controls_html))


def _has_unavailable_signal(buy_controls_html: str) -> bool:
    return bool(RESTOCK_ACTION_PATTERN.search(buy_controls_html) or SOLD_OUT_TEXT_PATTERN.search(buy_controls_html))


def parse_product_page_state(html: str, *, fallback_title: str) -> ProductPageState:
    product_payload = _extract_product_payload(html)
    product_name = str(product_payload.get("prdNm") or fallback_title).strip() or fallback_title
    buy_controls_html = _extract_buy_controls_html(html)

    buy_button_present = _has_buy_now_button(buy_controls_html)
    sold_out_text_present = _has_unavailable_signal(buy_controls_html)
    price_text = _extract_price_text(product_payload)

    return ProductPageState(
        product_name=product_name,
        buy_button_present=buy_button_present,
        sold_out_text_present=sold_out_text_present,
        price_text=price_text,
    )


def detect_alert_reasons(previous: ProductPageState | None, current: ProductPageState) -> list[str]:
    if previous is None:
        return []

    reasons: list[str] = []

    if not previous.buy_button_present and current.buy_button_present:
        reasons.append("button appeared")

    if previous.sold_out_text_present and not current.sold_out_text_present:
        reasons.append("sold-out text removed")

    if previous.price_text and current.price_text and previous.price_text != current.price_text:
        reasons.append(f"price changed ({previous.price_text} -> {current.price_text})")

    return reasons
