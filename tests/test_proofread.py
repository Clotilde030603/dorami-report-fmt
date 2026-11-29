"""Local spelling backend contract and synthetic cross-platform tests."""
from __future__ import annotations

import importlib.util
import io
import json
import platform
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/dorami-report-fmt/scripts/proofread.py"
SWIFT_SCRIPT = SCRIPT.with_name("macos_spellcheck.swift")
SPEC = importlib.util.spec_from_file_location("proofread", SCRIPT)
assert SPEC and SPEC.loader
proofread = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(proofread)


class FakeEnglishChecker:
    def __init__(self, language: str):
        if language != "en":
            raise AssertionError(language)

    def unknown(self, words):
        return {word.lower() for word in words if word.lower() == "mispeling"}

    def correction(self, word):
        return "misspelling"

    def candidates(self, word):
        return {"misspelling", "dispelling"}


class FakeKoreanKiwi:
    def space(self, text: str) -> str:
        return text.replace("문장을작성", "문장을 작성")

    def tokenize(self, text: str, **kwargs):
        if kwargs != {"typos": "basic_with_continual_and_lengthening"}:
            raise AssertionError(kwargs)
        typo = "입니댜"
        start = text.find(typo)
        if start < 0:
            return []
        return [SimpleNamespace(start=start, len=len(typo), form="입니다", typo_cost=1.0)]


class FragmentingKoreanKiwi:
    def space(self, text: str) -> str:
        return "이 문장은 잘못 작성되었 습 니댜."

    def tokenize(self, text: str, **kwargs):
        return []


def fake_importer(module_name: str):
    if module_name == "spellchecker":
        return SimpleNamespace(SpellChecker=FakeEnglishChecker)
    if module_name == "kiwipiepy":
        return SimpleNamespace(Kiwi=FakeKoreanKiwi)
    raise ImportError(module_name)


class ProofreadTests(unittest.TestCase):
    def test_portable_korean_rejects_oversized_input_before_loading_model(self):
        def importer(name):
            self.fail("large input must be rejected before importing Kiwi")
        with self.assertRaisesRegex(RuntimeError, "split the report into sections"):
            proofread.run_spellchecker(
                "가" * 20_001, "ko", backend="portable", system="Linux", importer=importer
            )

    def test_cli_rejects_invalid_utf8_without_traceback(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--language", "ko"],
            input=b"\xff",
            capture_output=True,
        )
        self.assertEqual(2, result.returncode)
        self.assertNotIn(b"Traceback", result.stderr)
        self.assertIn(b"valid UTF-8", result.stderr)

    def test_native_subprocess_receives_text_and_language(self):
        expected = {
            "version": 1,
            "engine": "macos-nsspellchecker",
            "language": "en",
            "range_unit": "utf16",
            "suggestions": [
                {"original": "mispeling", "location": 0, "length": 9, "suggestions": ["misspelling"]}
            ],
        }
        calls = []

        def runner(command, **kwargs):
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps(expected), stderr="")

        actual = proofread.run_spellchecker(
            "mispeling", "en", backend="native", system="Darwin", runner=runner
        )
        self.assertEqual(expected, actual)
        command, kwargs = calls[0]
        self.assertEqual(["swift", str(SWIFT_SCRIPT), "--language", "en"], command)
        self.assertEqual("mispeling", kwargs["input"])
        self.assertEqual(60, kwargs["timeout"])

    def test_auto_uses_native_on_macos_when_available(self):
        payload = {
            "version": 1, "engine": "macos-nsspellchecker", "language": "en",
            "range_unit": "utf16", "suggestions": [],
        }

        def runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps(payload), stderr="")

        def importer(name):
            self.fail("portable backend should not be imported")

        result = proofread.run_spellchecker(
            "correct", "en", system="Darwin", runner=runner, importer=importer
        )
        self.assertEqual("macos-nsspellchecker", result["engine"])

    def test_auto_falls_back_to_portable_on_macos(self):
        def runner(command, **kwargs):
            return subprocess.CompletedProcess(
                command, 2, stdout="", stderr='{"error":"dictionary unavailable"}'
            )

        result = proofread.run_spellchecker(
            "mispeling", "en", system="Darwin", runner=runner, importer=fake_importer
        )
        self.assertEqual("portable-pyspellchecker", result["engine"])
        self.assertEqual("mispeling", result["suggestions"][0]["original"])

    def test_auto_does_not_hide_corrupt_native_output(self):
        def runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, stdout="not-json", stderr="")
        def importer(name):
            self.fail("portable backend must not mask native corruption")
        with self.assertRaisesRegex(RuntimeError, "invalid JSON"):
            proofread.run_spellchecker(
                "text", "en", system="Darwin", runner=runner, importer=importer
            )

    def test_linux_auto_selects_portable_english_with_utf16_ranges(self):
        result = proofread.run_spellchecker(
            "😀 mispeling works", "en", system="Linux", importer=fake_importer
        )
        self.assertEqual("portable-pyspellchecker", result["engine"])
        self.assertEqual(
            {
                "original": "mispeling",
                "location": 3,
                "length": 9,
                "suggestions": ["misspelling", "dispelling"],
            },
            result["suggestions"][0],
        )

    def test_windows_auto_selects_portable_korean_spacing_and_typo(self):
        text = "이문장을작성한결과입니댜."
        result = proofread.run_spellchecker(
            text, "ko", system="Windows", importer=fake_importer
        )
        self.assertEqual("portable-kiwipiepy", result["engine"])
        self.assertEqual(text, result["suggestions"][0]["original"])
        self.assertEqual("이문장을 작성한결과입니댜.", result["suggestions"][0]["suggestions"][0])
        self.assertEqual("입니댜", result["suggestions"][1]["original"])
        self.assertEqual(["입니다"], result["suggestions"][1]["suggestions"])

    def test_portable_korean_rejects_fragmenting_spacing_candidate(self):
        importer = lambda name: SimpleNamespace(Kiwi=FragmentingKoreanKiwi)
        result = proofread.run_spellchecker(
            "이 문장은 잘못 작성되었습니댜.",
            "ko",
            backend="portable",
            system="Linux",
            importer=importer,
        )
        self.assertEqual([], result["suggestions"])

    def test_explicit_native_rejects_non_macos(self):
        with self.assertRaisesRegex(RuntimeError, "only available on macOS"):
            proofread.run_spellchecker("text", "en", backend="native", system="Linux")

    def test_portable_reports_missing_language_dependency(self):
        def missing(name):
            raise ModuleNotFoundError(name)

        for language, dependency in (("en", "pyspellchecker"), ("ko", "kiwipiepy")):
            with self.subTest(language=language):
                with self.assertRaisesRegex(RuntimeError, dependency):
                    proofread.run_spellchecker(
                        "text", language, backend="portable", system="Linux", importer=missing
                    )

    def test_native_surfaces_timeout(self):
        def runner(command, **kwargs):
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])

        with self.assertRaisesRegex(RuntimeError, "timed out"):
            proofread.run_spellchecker(
                "text", "ko", backend="native", system="Darwin", runner=runner
            )

    def test_rejects_invalid_native_contract(self):
        def runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, stdout='{"language":"en"}', stderr="")

        with self.assertRaisesRegex(RuntimeError, "invalid result"):
            proofread.run_spellchecker(
                "text", "en", backend="native", system="Darwin", runner=runner
            )

    def test_cli_missing_portable_dependency_is_json_error(self):
        stderr = io.StringIO()
        with (
            patch.object(proofread.sys, "stdin", io.StringIO("text")),
            patch.object(
                proofread,
                "run_spellchecker",
                side_effect=RuntimeError(
                    "portable backend requires optional dependency 'pyspellchecker'"
                ),
            ),
            redirect_stderr(stderr),
        ):
            self.assertEqual(
                2, proofread.main(["--language", "en", "--backend", "portable"])
            )
        self.assertEqual(
            {"error": "portable backend requires optional dependency 'pyspellchecker'"},
            json.loads(stderr.getvalue()),
        )

    def test_cli_rejects_invalid_language_and_backend(self):
        for arguments in (
            ("--language", "fr"),
            ("--language", "en", "--backend", "remote"),
        ):
            with self.subTest(arguments=arguments):
                result = subprocess.run(
                    [sys.executable, str(SCRIPT), *arguments],
                    input="synthetic",
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(2, result.returncode)
                self.assertIn("invalid choice", result.stderr)


class MacOSNativeSmokeTests(unittest.TestCase):
    def _run_language_cases(self, language: str, cases):
        try:
            probe = subprocess.run(
                ["swift", str(SWIFT_SCRIPT), "--language", language],
                input="",
                text=True,
                capture_output=True,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.skipTest(f"macOS native spellchecker probe unavailable: {exc}")
        if probe.returncode != 0:
            self.skipTest(f"macOS '{language}' dictionary unavailable: {probe.stderr.strip()}")
        for text, expected in cases:
            with self.subTest(text=text, expected=expected):
                result = subprocess.run(
                    [
                        sys.executable,
                        str(SCRIPT),
                        "--language",
                        language,
                        "--backend",
                        "native",
                    ],
                    input=text,
                    text=True,
                    capture_output=True,
                    timeout=60,
                )
                self.assertEqual(0, result.returncode, result.stderr)
                payload = json.loads(result.stdout)
                self.assertEqual("macos-nsspellchecker", payload["engine"])
                originals = [item["original"] for item in payload["suggestions"]]
                if expected is None:
                    self.assertEqual([], originals)
                else:
                    if expected not in originals:
                        self.skipTest(f"installed macOS {language} dictionary missed synthetic typo")

    @unittest.skipUnless(platform.system() == "Darwin", "requires macOS NSSpellChecker")
    def test_real_macos_english_positive_and_negative(self):
        self._run_language_cases("en", [
            ("This sentnce has a misspeling.", "sentnce"),
            ("This sentence is correct.", None),
        ])

    @unittest.skipUnless(platform.system() == "Darwin", "requires macOS NSSpellChecker")
    def test_real_macos_korean_positive_and_negative(self):
        self._run_language_cases("ko", [
            ("이 문장은 잘못 작성되었습니댜.", "작성되었습니댜"),
            ("이 문장은 올바른 문장입니다.", None),
        ])


@unittest.skipUnless(
    importlib.util.find_spec("kiwipiepy"),
    "requires optional kiwipiepy dependency",
)
class RealKiwiRegressionTests(unittest.TestCase):
    def test_fragmented_spacing_candidate_is_not_emitted(self):
        bad_candidate = "이 문장은 잘못 작성되었 습 니댜."
        result = proofread.run_spellchecker(
            "이 문장은 잘못 작성되었습니댜.", "ko", backend="portable"
        )
        emitted = [
            suggestion
            for finding in result["suggestions"]
            for suggestion in finding["suggestions"]
        ]
        self.assertNotIn(bad_candidate, emitted)


@unittest.skipUnless(
    importlib.util.find_spec("spellchecker"),
    "requires optional pyspellchecker dependency",
)
class RealPortableEnglishTests(unittest.TestCase):
    def test_detects_synthetic_typo(self):
        result = proofread.run_spellchecker(
            "This sentnce needs review.", "en", backend="portable"
        )
        self.assertEqual("portable-pyspellchecker", result["engine"])
        self.assertIn("sentnce", [item["original"] for item in result["suggestions"]])


if __name__ == "__main__":
    unittest.main()
