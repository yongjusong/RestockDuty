# Title: Configuration loader tests
# Version: 0.1.0
# Note: Verifies selector settings are loaded from config/selectors.yaml and influence the default fetch backend.

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from restock_monitor.config import load_config


class ConfigTests(unittest.TestCase):
    def test_load_config_uses_selector_file_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "config").mkdir()
            (root / ".env").write_text(
                "PRODUCT_URL=https://example.com/product\nWATCH_TITLE=Example product\n",
                encoding="utf-8",
            )
            (root / "config" / "selectors.yaml").write_text(
                "\n".join(
                    [
                        "rendering_required: false",
                        "recommended_fetch_backend: html_requests",
                        "include_filters:",
                        '  - ".buyBtn.product_buyBtn > a#prdCartBtn"',
                        '  - ".buyBtn.product_buyBtn > span.btn_type4.col4"',
                    ]
                ),
                encoding="utf-8",
            )

            with mock.patch.dict(os.environ, {}, clear=True):
                config = load_config(root)

            self.assertEqual(config.fetch_backend, "html_requests")
            self.assertEqual(config.browser_fetch_backend, "html_webdriver")
            self.assertEqual(
                config.watch_include_filters,
                [
                    ".buyBtn.product_buyBtn > a#prdCartBtn",
                    ".buyBtn.product_buyBtn > span.btn_type4.col4",
                ],
            )


if __name__ == "__main__":
    unittest.main()
