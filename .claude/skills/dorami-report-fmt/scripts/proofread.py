#!/usr/bin/env python3
"""Return local spelling suggestions without modifying the input text."""
from __future__ import annotations

import argparse
import importlib
import json
import platform
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Sequence

SWIFT_SCRIPT = Path(__file__).with_name("macos_spellcheck.swift")
SUPPORTED_LANGUAGES = ("ko", "en")
SUPPORTED_BACKENDS = ("auto", "native", "portable")
PORTABLE_KO_MAX_CHARS = 20_000
FINDING_KEYS = {"original", "location", "length", "suggestions"}
ENGINES = {
    "macos-nsspellchecker",
    "portable-kiwipiepy",
    "portable-pyspellchecker",
}
ENGLISH_WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
HANGUL_TOKEN = re.compile(r"[가-힣]+")


class BackendUnavailable(RuntimeError):
    """The requested local engine or dictionary is not installed."""


def _utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _conservative_spacing_candidate(original: str, candidate: str) -> bool:
    """Reject spacing output that visibly fragments one original Hangul token."""
    original_chars = [(index, char) for index, char in enumerate(original) if not char.isspace()]
    candidate_chars = [(index, char) for index, char in enumerate(candidate) if not char.isspace()]
    if [char for _, char in original_chars] != [char for _, char in candidate_chars]:
        return False

    inserted_boundaries: dict[tuple[int, int], int] = {}
    token_ranges = [(match.start(), match.end()) for match in HANGUL_TOKEN.finditer(original)]
    for offset in range(len(original_chars) - 1):
        original_left = original_chars[offset][0]
        original_right = original_chars[offset + 1][0]
        candidate_left = candidate_chars[offset][0]
        candidate_right = candidate_chars[offset + 1][0]
        if not any(start <= original_left < original_right < end for start, end in token_ranges):
            continue
        original_gap = original[original_left + 1:original_right]
        candidate_gap = candidate[candidate_left + 1:candidate_right]
        if not any(char.isspace() for char in original_gap) and any(
            char.isspace() for char in candidate_gap
        ):
            token_range = next(
                token_range
                for token_range in token_ranges
                if token_range[0] <= original_left < original_right < token_range[1]
            )
            inserted_boundaries[token_range] = inserted_boundaries.get(token_range, 0) + 1
            if inserted_boundaries[token_range] >= 2:
                return False
    return True


def _valid_finding(value: object) -> bool:
    return (
        isinstance(value, dict)
        and set(value) == FINDING_KEYS
        and isinstance(value["original"], str)
        and isinstance(value["location"], int)
        and value["location"] >= 0
        and isinstance(value["length"], int)
        and value["length"] > 0
        and isinstance(value["suggestions"], list)
        and all(isinstance(suggestion, str) for suggestion in value["suggestions"])
    )


def _validate_result(result: object, language: str) -> dict[str, object]:
    suggestions = result.get("suggestions") if isinstance(result, dict) else None
    if (
        not isinstance(result, dict)
        or result.get("version") != 1
        or result.get("engine") not in ENGINES
        or result.get("language") != language
        or result.get("range_unit") != "utf16"
        or not isinstance(suggestions, list)
        or not all(_valid_finding(finding) for finding in suggestions)
    ):
        raise RuntimeError("spellchecker backend returned an invalid result")
    return result


def _result(engine: str, language: str, suggestions: list[dict[str, object]]) -> dict[str, object]:
    return {
        "version": 1,
        "engine": engine,
        "language": language,
        "range_unit": "utf16",
        "suggestions": suggestions,
    }


def _run_native(
    text: str,
    language: str,
    system: str,
    runner: Callable[..., subprocess.CompletedProcess[str]],
) -> dict[str, object]:
    if system != "Darwin":
        raise BackendUnavailable("native NSSpellChecker backend is only available on macOS")
    try:
        completed = runner(
            ["swift", str(SWIFT_SCRIPT), "--language", language],
            input=text,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=60,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("local NSSpellChecker timed out") from exc
    except OSError as exc:
        raise BackendUnavailable(f"unable to start the local NSSpellChecker bridge: {exc}") from exc
    if completed.returncode != 0:
        detail = completed.stderr.strip() or "NSSpellChecker bridge failed"
        try:
            detail = json.loads(detail)["error"]
        except (json.JSONDecodeError, KeyError, TypeError):
            pass
        if "dictionary" in str(detail).lower() and "unavailable" in str(detail).lower():
            raise BackendUnavailable(str(detail))
        raise RuntimeError(str(detail))
    try:
        result = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("NSSpellChecker bridge returned invalid JSON") from exc
    return _validate_result(result, language)


def _import_optional(importer: Callable[[str], Any], module_name: str, package_name: str) -> Any:
    try:
        return importer(module_name)
    except (ImportError, ModuleNotFoundError) as exc:
        raise RuntimeError(
            f"portable backend requires optional dependency '{package_name}'"
        ) from exc


def _run_portable_english(
    text: str, importer: Callable[[str], Any]
) -> dict[str, object]:
    module = _import_optional(importer, "spellchecker", "pyspellchecker")
    try:
        checker = module.SpellChecker(language="en")
        findings: list[dict[str, object]] = []
        for match in ENGLISH_WORD.finditer(text):
            original = match.group(0)
            unknown = checker.unknown([original])
            if original.casefold() not in {str(word).casefold() for word in unknown}:
                continue
            candidates = checker.candidates(original) or set()
            best = checker.correction(original)
            ordered = ([best] if isinstance(best, str) else []) + sorted(
                str(candidate) for candidate in candidates if isinstance(candidate, str)
            )
            suggestions = list(dict.fromkeys(
                candidate for candidate in ordered if candidate.casefold() != original.casefold()
            ))
            findings.append({
                "original": original,
                "location": _utf16_length(text[:match.start()]),
                "length": _utf16_length(original),
                "suggestions": suggestions,
            })
    except Exception as exc:
        raise RuntimeError(f"portable English backend failed: {exc}") from exc
    return _result("portable-pyspellchecker", "en", findings)


def _run_portable_korean(
    text: str, importer: Callable[[str], Any]
) -> dict[str, object]:
    if len(text) > PORTABLE_KO_MAX_CHARS:
        raise RuntimeError(
            f"portable Korean backend accepts at most {PORTABLE_KO_MAX_CHARS} characters; "
            "split the report into sections"
        )
    module = _import_optional(importer, "kiwipiepy", "kiwipiepy")
    try:
        kiwi = module.Kiwi()
        findings: list[dict[str, object]] = []
        spaced = kiwi.space(text)
        if text and spaced != text and _conservative_spacing_candidate(text, spaced):
            findings.append({
                "original": text,
                "location": 0,
                "length": _utf16_length(text),
                "suggestions": [spaced],
            })

        seen: set[tuple[int, int, str]] = set()
        for token in kiwi.tokenize(text, typos="basic_with_continual_and_lengthening"):
            if not getattr(token, "typo_cost", 0):
                continue
            start = int(token.start)
            end = start + int(token.len)
            original = text[start:end]
            suggestion = str(token.form)
            key = (start, end, suggestion)
            if not original or original == suggestion or key in seen:
                continue
            seen.add(key)
            findings.append({
                "original": original,
                "location": _utf16_length(text[:start]),
                "length": _utf16_length(original),
                "suggestions": [suggestion],
            })
    except Exception as exc:
        raise RuntimeError(f"portable Korean backend failed: {exc}") from exc
    return _result("portable-kiwipiepy", "ko", findings)


def _run_portable(
    text: str, language: str, importer: Callable[[str], Any]
) -> dict[str, object]:
    result = (
        _run_portable_korean(text, importer)
        if language == "ko"
        else _run_portable_english(text, importer)
    )
    return _validate_result(result, language)


def run_spellchecker(
    text: str,
    language: str,
    *,
    backend: str = "auto",
    system: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    importer: Callable[[str], Any] = importlib.import_module,
) -> dict[str, object]:
    """Select a local backend and return suggestions without applying them."""
    if language not in SUPPORTED_LANGUAGES:
        raise RuntimeError(f"unsupported language: {language}; expected ko or en")
    if backend not in SUPPORTED_BACKENDS:
        raise RuntimeError(f"unsupported backend: {backend}")
    current_system = platform.system() if system is None else system
    if backend == "native":
        return _run_native(text, language, current_system, runner)
    if backend == "portable":
        return _run_portable(text, language, importer)
    if current_system == "Darwin":
        try:
            return _run_native(text, language, current_system, runner)
        except BackendUnavailable as native_error:
            try:
                return _run_portable(text, language, importer)
            except RuntimeError as portable_error:
                raise RuntimeError(
                    f"native backend unavailable ({native_error}); "
                    f"portable fallback unavailable ({portable_error})"
                ) from portable_error
    return _run_portable(text, language, importer)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Suggest Korean or English spelling corrections using local backends."
    )
    parser.add_argument("--language", required=True, choices=SUPPORTED_LANGUAGES)
    parser.add_argument("--backend", default="auto", choices=SUPPORTED_BACKENDS)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        raw = sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else sys.stdin.read().encode("utf-8")
        text = raw.decode("utf-8")
    except UnicodeError:
        print(json.dumps({"error": "stdin must be valid UTF-8"}), file=sys.stderr)
        return 2
    try:
        result = run_spellchecker(text, args.language, backend=args.backend)
    except RuntimeError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
