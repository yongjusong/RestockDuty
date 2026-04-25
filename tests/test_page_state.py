# Title: Product page state tests
# Version: 0.1.0
# Note: Verifies buy-now button, restock/sold-out signals, and price extraction from Lotte-style HTML snapshots.

from __future__ import annotations

import unittest

from restock_monitor.page_state import ProductPageState, detect_alert_reasons, parse_product_page_state


OUT_OF_STOCK_HTML = """
<div class="buyBtn product_buyBtn notDealAlsobuyConts newJjimcongInfoWrap">
  <a href="javascript:ga_evtTagScript('PC_상품상세','재입고알림','재입고알림');"
     class="btn_type4 col4"
     onclick="loginClick('restock', this)">재입고알림</a>
  <span class="btn_type4 col4">일시품절 상품입니다.</span>
</div>
<script>
var prd = {"prdNm":"KHAKI FIELD MECHANICAL 38mm","saleUntPrc":"710.00","srpCrcCd":"USD"};
var onOff = null;
</script>
"""


IN_STOCK_HTML = """
<div class="buyBtn product_buyBtn">
  <a href="javascript:;" id="prdCartBtn" onclick="cartLayerPop(this, '1', '20000555273');">장바구니</a>
  <a href="javascript:;" class="btn_type4 col1 gaEvtTg" onclick="cartLayerPop(this, '2', '20000555273');">바로구매</a>
</div>
<script>
var prd = {"prdNm":"KHAKI FIELD MECHANICAL 38mm","saleUntPrc":"699.00","srpCrcCd":"USD"};
var onOff = null;
</script>
"""


ADD_CART_ONLY_HTML = """
<div class="buyBtn product_buyBtn">
  <a href="javascript:;" id="prdCartBtn" onclick="cartLayerPop(this, '1', '20000555273');">장바구니</a>
</div>
<script>
var prd = {"prdNm":"KHAKI FIELD MECHANICAL 38mm","saleUntPrc":"699.00","srpCrcCd":"USD"};
var onOff = null;
</script>
"""


class ProductPageStateTests(unittest.TestCase):
    def test_parse_out_of_stock_html(self) -> None:
        page_state = parse_product_page_state(OUT_OF_STOCK_HTML, fallback_title="fallback")
        self.assertEqual(page_state.product_name, "KHAKI FIELD MECHANICAL 38mm")
        self.assertFalse(page_state.buy_button_present)
        self.assertTrue(page_state.sold_out_text_present)
        self.assertEqual(page_state.price_text, "USD 710.00")

    def test_parse_in_stock_html(self) -> None:
        page_state = parse_product_page_state(IN_STOCK_HTML, fallback_title="fallback")
        self.assertEqual(page_state.product_name, "KHAKI FIELD MECHANICAL 38mm")
        self.assertTrue(page_state.buy_button_present)
        self.assertFalse(page_state.sold_out_text_present)
        self.assertEqual(page_state.price_text, "USD 699.00")

    def test_add_cart_only_is_not_buyable(self) -> None:
        page_state = parse_product_page_state(ADD_CART_ONLY_HTML, fallback_title="fallback")
        self.assertFalse(page_state.buy_button_present)
        self.assertFalse(page_state.sold_out_text_present)

    def test_detect_alert_reasons(self) -> None:
        previous = ProductPageState(
            product_name="KHAKI FIELD MECHANICAL 38mm",
            buy_button_present=False,
            sold_out_text_present=True,
            price_text="USD 710.00",
        )
        current = ProductPageState(
            product_name="KHAKI FIELD MECHANICAL 38mm",
            buy_button_present=True,
            sold_out_text_present=False,
            price_text="USD 699.00",
        )

        self.assertEqual(
            detect_alert_reasons(previous, current),
            [
                "button appeared",
                "sold-out text removed",
                "price changed (USD 710.00 -> USD 699.00)",
            ],
        )


if __name__ == "__main__":
    unittest.main()
