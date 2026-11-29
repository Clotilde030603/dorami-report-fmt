#!/usr/bin/env python3
"""Flag deterministic token and phrase changes for human review.

This tool compares selected surface features. It does not assess or establish
semantic equivalence between the original and rewritten text.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path

NUMBER_PATTERN = r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)*(?:\s?[%％])?"
UNIT_PATTERN = (
    r"(?:킬로미터|센티미터|밀리미터|개월|시간|km|cm|mm|kg|KB|MB|GB|TB|"
    r"건|명|석|개|회|원|일|주|년|분|미터|그램|리터|℃|℉|°C|°F|[%％])"
)

PATTERNS = {
    "numbers": re.compile(NUMBER_PATTERN),
    "quantities": re.compile(rf"(?<![A-Za-z0-9])\d+(?:[.,]\d+)*\s*{UNIT_PATTERN}", re.I),
    "quotes": re.compile(
        r"“[^”\n]*”|‘[^’\n]*’|\"[^\"\n]*\"|(?<!\w)'[^'\n]*'|"
        r"「[^」\n]*」|『[^』\n]*』|«[^»\n]*»|‹[^›\n]*›"
    ),
    "urls": re.compile(r"https?://\S+", re.I),
    "negations": re.compile(
        r"\b(?:no|not|never|without|neither|nor|cannot|can't|won't|didn't|isn't|aren't)\b"
        r"|(?<![가-힣A-Za-z0-9_])(?:안|못)(?=\s|[.,!?;:)\]}\"'”’]|$)"
        r"|(?<![가-힣])못(?:했|합|하|됩|된|될|됨|해)[가-힣]*"
        r"|(?<![가-힣])(?:불가능|불필요|불가|금지)(?=[가-힣\s.,!?;:)]|$)"
        r"|(?<![가-힣])(?:않(?:았|는|습|다|고|으며|으면|음|은|을|아|지)[가-힣]*"
        r"|없(?:었|습|다|는|고|으며|으면|음|이|을)[가-힣]*"
        r"|아니(?:었|다|며|고|라|라고|어서|면)[가-힣]*)(?![가-힣])",
        re.I,
    ),
    "modality_risk": re.compile(
        r"\b(?:can|cannot|could|may|might|must|shall|should|will|would|likely|unlikely|"
        r"possible|possibly|potential|risk|risky|uncertain)\b"
        r"|수\s+있(?:었다|었고|었으며|다|는|음|으며|으면)"
        r"|해야\s+한(?:다|다는|다고|다면)"
        r"|(?:가능|위험|필요)하(?:다|며|고|면|다고|다는)"
        r"|(?:우려|추정|예상)(?:된다|되었다|되며|되고|되면|하다|하며|하고|하면)"
        r"|(?:가능성|불가능성|위험|우려|추정|예상|불확실성|필요성)"
        r"(?=[이가은는을를의도에과와,.;:!?\s]|$)",
        re.I,
    ),
}

ASSIGNMENT_PATTERN = re.compile(
    rf"(?<![A-Za-z0-9_])(?P<label>[A-Za-z][A-Za-z0-9_-]*)\s*(?::|=|\s)\s*"
    rf"(?P<number>{NUMBER_PATTERN})"
)

CLAUSE_LABEL_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_가-힣])"
    r"(?P<label>[A-Za-z][A-Za-z0-9_-]*|[가-힣]{1,20})"
    r"\s*(?:(?:은|는)\s*|:\s+)"
)

MODALITY_MARKERS = re.compile(
    r"(?P<english>\b(?:can|cannot|could|may|might|must|shall|should|will|would|likely|"
    r"unlikely|possible|possibly|potential|risk|risky|uncertain)\b)"
    r"|(?P<ability>수\s+있[가-힣]*)"
    r"|(?P<obligation>해야\s+한[가-힣]*)"
    r"|(?P<possibility>(?:불)?가능(?:성|하|할|한|해|합|함|했|될|됩|됨)[가-힣]*(?:\s+것으로\s+판단[가-힣]*)?)"
    r"|(?P<necessity>필요(?:성|하|할|한|해|합|했|가\s+있)[가-힣\s]*)"
    r"|(?P<danger>위험(?:성)?(?=[이가은는을를의도에과와,.;:!?\s]|$)|"
    r"위험(?:하|할|한|해|합|했)[가-힣]*)"
    r"|(?P<concern>우려(?:된다|되었다|되며|되고|되면|하다|하며|하고|하면|가)?[가-힣]*)"
    r"|(?P<estimate>추정(?:된다|되었다|되며|되고|되면|하다|하며|하고|하면)?[가-힣]*)"
    r"|(?P<forecast>예상(?:된다|되었다|되며|되고|되면|하다|하며|하고|하면)[가-힣]*)"
    r"|(?P<uncertainty>불확실성)",
    re.I,
)

SCOPE_NOTICE = (
    "Deterministic surface-feature comparison only; semantic equivalence was not assessed."
)


def _normalize_number(value: str) -> str:
    value = unicodedata.normalize("NFKC", value)
    return re.sub(r"\s+(?=%)", "", value)


def _extract_numbers(text: str) -> Iterable[str]:
    values = [_normalize_number(match.group()) for match in PATTERNS["numbers"].finditer(text)]
    values.extend(
        f"assignment:{match.group('label')}={_normalize_number(match.group('number'))}"
        for match in ASSIGNMENT_PATTERN.finditer(text)
    )
    return values


def _extract_quantities(text: str) -> Iterable[str]:
    for match in PATTERNS["quantities"].finditer(unicodedata.normalize("NFKC", text)):
        yield re.sub(r"\s+", "", match.group()).replace("％", "%")


def _normalize_quantity(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value)).replace("％", "%")


def _extract_quotes(text: str) -> Iterable[str]:
    for match in PATTERNS["quotes"].finditer(text):
        yield match.group()[1:-1]


def _extract_urls(text: str) -> Iterable[str]:
    for match in PATTERNS["urls"].finditer(text):
        value = match.group().rstrip(".,;:!?\"'”’»›")
        for opening, closing in (("(", ")"), ("[", "]"), ("{", "}")):
            while value.endswith(closing) and value.count(closing) > value.count(opening):
                value = value[:-1]
        scheme, separator, remainder = value.partition("://")
        yield f"{scheme.lower()}{separator}{remainder}"


def _normalize_url(value: str) -> str:
    return next(iter(_extract_urls(value)))


def _labeled_clauses(text: str) -> Iterable[tuple[str, str]]:
    """Yield explicit topic/colon labels and their local clause text.

    Requiring at least two distinct labels keeps association checks focused on
    list-like clauses rather than treating ordinary Korean topics as records.
    """
    matches = list(CLAUSE_LABEL_PATTERN.finditer(text))
    if len({match.group("label") for match in matches}) < 2:
        return
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        yield match.group("label"), text[match.end() : end]


def _extract_associations(
    text: str,
    pattern: re.Pattern[str],
    normalize: Callable[[str], str],
) -> Iterable[str]:
    for label, clause in _labeled_clauses(text):
        for match in pattern.finditer(clause):
            yield f"{label}\0{normalize(match.group())}"


def _extract_quantity_associations(text: str) -> Iterable[str]:
    return _extract_associations(text, PATTERNS["quantities"], _normalize_quantity)


def _extract_quote_associations(text: str) -> Iterable[str]:
    return _extract_associations(text, PATTERNS["quotes"], lambda value: value[1:-1])


def _extract_url_associations(text: str) -> Iterable[str]:
    return _extract_associations(text, PATTERNS["urls"], _normalize_url)


def _extract_negation_associations(text: str) -> Iterable[str]:
    return _extract_associations(text, PATTERNS["negations"], lambda _value: "negated")


def _extract_modality(text: str) -> Iterable[str]:
    for match in MODALITY_MARKERS.finditer(text):
        marker = match.lastgroup
        if marker == "english":
            yield match.group().lower()
        else:
            yield marker or match.group()


EXTRACTORS: dict[str, Callable[[str], Iterable[str]]] = {
    "numbers": _extract_numbers,
    "quantities": _extract_quantities,
    "quotes": _extract_quotes,
    "urls": _extract_urls,
    "negations": lambda text: PATTERNS["negations"].findall(text),
    "modality_risk": _extract_modality,
}

ASSOCIATION_EXTRACTORS: dict[str, Callable[[str], Iterable[str]]] = {
    "quantities": _extract_quantity_associations,
    "quotes": _extract_quote_associations,
    "urls": _extract_url_associations,
    "negations": _extract_negation_associations,
}


def _association_parts(values: Counter[str], index: int) -> Counter[str]:
    parts: Counter[str] = Counter()
    for value, count in values.items():
        parts[value.split("\0", 1)[index]] += count
    return parts


def _label_counts(text: str) -> Counter[str]:
    return Counter(match.group("label") for match in CLAUSE_LABEL_PATTERN.finditer(text))


def _comparable_reassignment(
    before: Counter[str],
    after: Counter[str],
    original_labels: Counter[str],
    rewritten_labels: Counter[str],
) -> bool:
    if not before or before == after or sum(before.values()) != sum(after.values()):
        return False
    return (
        len(original_labels) >= 2
        and original_labels == rewritten_labels
        and _association_parts(before, 1) == _association_parts(after, 1)
    )


def _counters(original: str, rewritten: str) -> dict[str, tuple[Counter[str], Counter[str]]]:
    counters = {
        category: (Counter(extract(original)), Counter(extract(rewritten)))
        for category, extract in EXTRACTORS.items()
    }
    original_labels = _label_counts(original)
    rewritten_labels = _label_counts(rewritten)
    for category, extract in ASSOCIATION_EXTRACTORS.items():
        before, after = counters[category]
        if before != after:
            continue
        associated_before = Counter(extract(original))
        associated_after = Counter(extract(rewritten))
        if _comparable_reassignment(
            associated_before,
            associated_after,
            original_labels,
            rewritten_labels,
        ):
            counters[category] = associated_before, associated_after
    # A changed number already has a dedicated warning; avoid a duplicate quantity warning.
    if counters["numbers"][0] != counters["numbers"][1]:
        counters.pop("quantities")
    return counters


def compare(original: str, rewritten: str) -> dict[str, tuple[int, int]]:
    """Return category -> (removed count, added count), without exposing content.

    The public return shape is retained for callers of the original comparison API.
    """
    changes = {}
    for category, (before, after) in _counters(original, rewritten).items():
        removed = sum((before - after).values())
        added = sum((after - before).values())
        if removed or added:
            changes[category] = (removed, added)
    return changes


def report(original: str, rewritten: str) -> dict[str, object]:
    """Return a deterministic, machine-readable pre/post issue report."""
    issues = []
    for category, (before, after) in _counters(original, rewritten).items():
        removed = sum((before - after).values())
        added = sum((after - before).values())
        if removed or added:
            issues.append(
                {
                    "category": category,
                    "before_count": sum(before.values()),
                    "after_count": sum(after.values()),
                    "removed": removed,
                    "added": added,
                }
            )
    return {"issues": issues, "notice": SCOPE_NOTICE}


def unified_diff(
    original: str,
    rewritten: str,
    *,
    original_label: str = "original",
    rewritten_label: str = "rewritten",
) -> str:
    """Return an unredacted unified diff with deterministic labels and no timestamps."""
    lines = difflib.unified_diff(
        original.splitlines(keepends=True),
        rewritten.splitlines(keepends=True),
        fromfile=original_label,
        tofile=rewritten_label,
        lineterm="\n",
    )
    output = []
    for line in lines:
        output.append(line)
        if not line.endswith(("\n", "\r")):
            output.append("\n\\ No newline at end of file\n")
    return "".join(output)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Flag deterministic surface-feature changes in a report rewrite."
    )
    parser.add_argument("original", type=Path, nargs="?")
    parser.add_argument("rewritten", type=Path, nargs="?")
    parser.add_argument("--stdin-json", action="store_true", help="read original/rewritten strings as JSON from stdin")
    parser.add_argument("--json", action="store_true", help="emit a machine-readable issue report")
    parser.add_argument(
        "--diff",
        action="store_true",
        help="include the exact, unredacted unified diff (opt-in)",
    )
    args = parser.parse_args(argv)

    if args.stdin_json:
        if args.original or args.rewritten:
            parser.error("file paths cannot be combined with --stdin-json")
        try:
            payload = json.load(sys.stdin)
            original, rewritten = payload["original"], payload["rewritten"]
            if not isinstance(original, str) or not isinstance(rewritten, str):
                raise ValueError("both fields must be strings")
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            parser.error(f"invalid stdin JSON: {exc}")
        original_label, rewritten_label = "original", "rewritten"
    else:
        if args.original is None or args.rewritten is None:
            parser.error("original and rewritten file paths are required")
        original = args.original.read_text(encoding="utf-8")
        rewritten = args.rewritten.read_text(encoding="utf-8")
        original_label, rewritten_label = str(args.original), str(args.rewritten)
    result = report(original, rewritten)
    if args.diff:
        result["diff"] = unified_diff(
            original,
            rewritten,
            original_label=original_label,
            rewritten_label=rewritten_label,
        )

    if args.json:
        print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    else:
        issues = result["issues"]
        if issues:
            for issue in issues:
                print(
                    f"Review {issue['category']}: {issue['removed']} removed, "
                    f"{issue['added']} added "
                    f"({issue['before_count']} before, {issue['after_count']} after)"
                )
        else:
            print("No tracked token or phrase changes detected.")
        print(SCOPE_NOTICE)
        if args.diff and result["diff"]:
            print(result["diff"], end="")

    return 1 if result["issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
