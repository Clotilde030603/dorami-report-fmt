"""Synthetic examples only; no user reports are stored in tests."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tools/check_rewrite.py"
spec = importlib.util.spec_from_file_location("check_rewrite", TOOL)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class RewriteSafetyTests(unittest.TestCase):
    def test_korean_polarity_reversal_is_flagged(self):
        self.assertIn("negations", module.compare("예약이 가능하다.", "예약이 불가능하다."))
        self.assertIn("negations", module.compare("적용이 필요하다.", "적용이 불필요하다."))

    def test_quantity_unit_change_is_flagged(self):
        self.assertIn("quantities", module.compare("좌석 20석", "이용자 20명"))

    def test_formal_and_attached_korean_negations_are_flagged(self):
        for rewritten in ("처리하지 않았습니다.", "처리 내역이 없습니다.", "처리 못했습니다."):
            with self.subTest(rewritten=rewritten):
                self.assertIn("negations", module.compare("처리했습니다.", rewritten))

    def test_formal_korean_and_uppercase_english_modality_are_flagged(self):
        for rewritten in (
            "처리가 가능할 것으로 판단됩니다.",
            "처리할 필요가 있습니다.",
            "Synthetic output MAY change.",
        ):
            with self.subTest(rewritten=rewritten):
                self.assertIn("modality_risk", module.compare("처리 결과를 기록했습니다.", rewritten))

    def test_data_and_measurement_unit_changes_are_flagged(self):
        for original, rewritten in (
            ("용량은 10 MB이다.", "용량은 10 GB이다."),
            ("온도는 20℃이다.", "온도는 20℉이다."),
            ("거리는 5킬로미터이다.", "거리는 5미터이다."),
        ):
            with self.subTest(original=original, rewritten=rewritten):
                self.assertIn("quantities", module.compare(original, rewritten))

    def test_ascii_single_guillemet_and_empty_quotes_are_flagged(self):
        for original, rewritten in (
            ("'alpha'", "'beta'"),
            ("«alpha»", "«beta»"),
            ('""', '"filled"'),
        ):
            with self.subTest(original=original, rewritten=rewritten):
                self.assertIn("quotes", module.compare(original, rewritten))
        self.assertIn("quotes", module.compare("결과는 '보류'다.", "결과는 '승인'이다."))

    def test_equivalent_possibility_inflection_does_not_raise_warning(self):
        self.assertEqual({}, module.compare("변경 가능하다.", "변경 가능함."))

    def test_uppercase_scheme_and_parenthesized_url_changes_are_flagged(self):
        self.assertIn(
            "urls",
            module.compare("HTTPS://example.org/a_(one)", "HTTPS://example.org/a_(two)"),
        )

    def test_number_reassignment_between_tokens_is_flagged(self):
        self.assertIn("numbers", module.compare("A 1 / B 2", "A 2 / B 1"))

    def test_labeled_clause_value_reassignments_are_flagged(self):
        cases = (
            ("quantities", "A는 1개, B는 2개", "A는 2개, B는 1개"),
            ("quotes", "가는 “승인”, 나는 “보류”", "가는 “보류”, 나는 “승인”"),
            (
                "urls",
                "A: https://example.org/a. B: https://example.org/b.",
                "A: https://example.org/b. B: https://example.org/a.",
            ),
            ("negations", "A: 하지 않았다. B: 했다.", "A: 했다. B: 하지 않았다."),
        )
        for category, original, rewritten in cases:
            with self.subTest(category=category):
                self.assertIn(category, module.compare(original, rewritten))

    def test_labeled_clause_reordering_is_not_flagged(self):
        cases = (
            ("A는 1개, B는 2개", "B는 2개, A는 1개"),
            ("가는 “승인”, 나는 “보류”", "나는 “보류”, 가는 “승인”"),
            (
                "A: https://example.org/a. B: https://example.org/b.",
                "B: https://example.org/b. A: https://example.org/a.",
            ),
            ("A: 하지 않았다. B: 했다.", "B: 했다. A: 하지 않았다."),
        )
        for original, rewritten in cases:
            with self.subTest(original=original):
                self.assertEqual({}, module.compare(original, rewritten))

    def test_harmless_surface_equivalents_are_normalized(self):
        self.assertEqual({}, module.compare("항목 １２개", "항목 12개"))
        self.assertEqual({}, module.compare("비율 10 %", "비율 10%"))
        self.assertEqual({}, module.compare("“동일”", "'동일'"))

    def test_stdin_json_cli_keeps_input_off_disk(self):
        completed = subprocess.run(
            [sys.executable, str(TOOL), "--stdin-json", "--json"],
            input=json.dumps({"original": "항목 2개", "rewritten": "항목 3개"}),
            text=True,
            capture_output=True,
        )
        self.assertEqual(1, completed.returncode)
        self.assertEqual("numbers", json.loads(completed.stdout)["issues"][0]["category"])

    def test_style_only_change_keeps_factual_tokens(self):
        original = "가상 항목 3개를 검토했다. “검토 중”으로 표시했다."
        rewritten = "가상 항목 3개를 검토하고 “검토 중”으로 표시했다."
        self.assertEqual({}, module.compare(original, rewritten))

    def test_changed_quantity_is_flagged(self):
        self.assertEqual({"numbers": (1, 1)}, module.compare("항목 3개", "항목 4개"))

    def test_changed_quote_is_flagged(self):
        self.assertEqual({"quotes": (1, 1)}, module.compare("“확인 필요”", "“확인 완료”"))

    def test_changed_straight_quote_is_flagged(self):
        self.assertEqual({"quotes": (1, 1)}, module.compare('"alpha"', '"beta"'))

    def test_changed_url_is_flagged(self):
        self.assertEqual(
            {"urls": (1, 1)},
            module.compare("https://example.org/a", "https://example.org/b"),
        )

    def test_added_negation_is_flagged(self):
        self.assertEqual(
            {"negations": (0, 1)},
            module.compare("가상 항목을 확인했다.", "가상 항목을 확인하지 않았다."),
        )

    def test_changed_modality_and_risk_phrases_are_flagged(self):
        self.assertEqual(
            {"modality_risk": (1, 1)},
            module.compare("오류 가능성이 있다.", "오류 위험이 있다."),
        )

    def test_added_english_modality_is_flagged(self):
        self.assertEqual(
            {"modality_risk": (0, 1)},
            module.compare("Synthetic output is stable.", "Synthetic output may be stable."),
        )

    def test_added_inflected_risk_phrase_is_flagged(self):
        self.assertEqual(
            {"modality_risk": (0, 1)},
            module.compare("가상 결과를 기록했다.", "가상 결과가 위험하다고 기록했다."),
        )

    def test_substrings_do_not_create_negation_or_modality_false_positives(self):
        original = "notebook과 안건, 위험물을 정리했다."
        rewritten = "notepad와 안내, 예상치를 정리했다."
        self.assertEqual({}, module.compare(original, rewritten))

    def test_url_terminal_punctuation_is_not_treated_as_url_content(self):
        self.assertEqual(
            {},
            module.compare("참조: https://example.org/a.", "참조: https://example.org/a"),
        )

    def test_report_has_deterministic_machine_readable_issue_counts(self):
        result = module.report("표본 2개는 위험이 있다.", "표본 3개는 위험이 있다.")
        self.assertEqual(
            [
                {
                    "category": "numbers",
                    "before_count": 1,
                    "after_count": 1,
                    "removed": 1,
                    "added": 1,
                }
            ],
            result["issues"],
        )
        self.assertIn("not assessed", result["notice"])

    def test_unified_diff_is_exact_and_opt_in(self):
        expected = (
            "--- before.txt\n"
            "+++ after.txt\n"
            "@@ -1,2 +1,2 @@\n"
            " 가상 제목\n"
            "-항목 2개\n"
            "+항목 3개\n"
        )
        self.assertEqual(
            expected,
            module.unified_diff(
                "가상 제목\n항목 2개\n",
                "가상 제목\n항목 3개\n",
                original_label="before.txt",
                rewritten_label="after.txt",
            ),
        )

    def test_unified_diff_marks_missing_final_newlines(self):
        self.assertEqual(
            "--- original\n"
            "+++ rewritten\n"
            "@@ -1 +1 @@\n"
            "-alpha\n"
            "\\ No newline at end of file\n"
            "+beta\n"
            "\\ No newline at end of file\n",
            module.unified_diff("alpha", "beta"),
        )

    def test_json_cli_omits_diff_unless_requested(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "before.txt"
            rewritten = Path(directory) / "after.txt"
            original.write_text("항목 2개\n", encoding="utf-8")
            rewritten.write_text("항목 3개\n", encoding="utf-8")

            without_diff = subprocess.run(
                [sys.executable, str(TOOL), "--json", str(original), str(rewritten)],
                check=False,
                capture_output=True,
                text=True,
            )
            with_diff = subprocess.run(
                [sys.executable, str(TOOL), "--json", "--diff", str(original), str(rewritten)],
                check=False,
                capture_output=True,
                text=True,
            )

        self.assertEqual(1, without_diff.returncode)
        self.assertNotIn("diff", json.loads(without_diff.stdout))
        self.assertEqual(1, with_diff.returncode)
        self.assertIn("-항목 2개\n+항목 3개", json.loads(with_diff.stdout)["diff"])


if __name__ == "__main__":
    unittest.main()
