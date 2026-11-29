"""Synthetic examples only; no user reports are stored in tests."""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tools/check_rewrite.py"
spec = importlib.util.spec_from_file_location("check_rewrite", TOOL)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class RewriteSafetyTests(unittest.TestCase):
    def test_style_only_change_keeps_factual_tokens(self):
        original = "가상 항목 3개를 검토했다. “검토 중”으로 표시했다."
        rewritten = "가상 항목 3개를 검토하고 “검토 중”으로 표시했다."
        self.assertEqual({}, module.compare(original, rewritten))

    def test_changed_quantity_is_flagged(self):
        self.assertEqual({"numbers": (1, 1)}, module.compare("항목 3개", "항목 4개"))

    def test_changed_quote_is_flagged(self):
        self.assertEqual({"quotes": (1, 1)}, module.compare("“확인 필요”", "“확인 완료”"))

    def test_changed_url_is_flagged(self):
        self.assertEqual({"urls": (1, 1)}, module.compare("https://example.org/a", "https://example.org/b"))


if __name__ == "__main__":
    unittest.main()
