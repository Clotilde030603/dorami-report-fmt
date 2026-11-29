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
from collections import Counter
from pathlib import Path

PATTERNS = {
    "numbers": re.compile(r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)*(?:\s?[%％])?"),
    "quotes": re.compile(
        r"“[^”\n]+”|‘[^’\n]+’|\"[^\"\n]+\"|「[^」\n]+」|『[^』\n]+』"
    ),
    "urls": re.compile(r"https?://[^\s)<>{}\[\]]*[^\s.,;:!?()<>{}\[\]]"),
    "negations": re.compile(
        r"\b(?:no|not|never|without|neither|nor)\b"
        r"|(?<![가-힣A-Za-z0-9_])(?:안|못)(?=\s|[.,!?;:)\]}\"'”’]|$)"
        r"|(?<![가-힣])(?:않(?:았다|았고|았으며|는다|다|는|은|고|으며|으면|음)"
        r"|없(?:었다|었고|었으며|다|는|고|으며|으면|음)"
        r"|아니(?:었다|었고|다|며|고|라|라고|어서))(?![가-힣])"
    ),
    "modality_risk": re.compile(
        r"\b(?:can|cannot|could|may|might|must|shall|should|will|would|likely|unlikely|"
        r"possible|possibly|potential|risk|risky|uncertain)\b"
        r"|수\s+있(?:었다|었고|었으며|다|는|음|으며|으면)"
        r"|해야\s+한(?:다|다는|다고|다면)"
        r"|(?:가능|위험|필요)하(?:다|며|고|면|다고|다는)"
        r"|(?:우려|추정|예상)(?:된다|되었다|되며|되고|되면|하다|하며|하고|하면)"
        r"|(?:가능성|불가능성|위험|우려|추정|예상|불확실성|필요성)"
        r"(?=[이가은는을를의도에과와,.;:!?\s]|$)"
    ),
}

SCOPE_NOTICE = (
    "Deterministic surface-feature comparison only; semantic equivalence was not assessed."
)


def _counters(original: str, rewritten: str) -> dict[str, tuple[Counter[str], Counter[str]]]:
    return {
        category: (Counter(pattern.findall(original)), Counter(pattern.findall(rewritten)))
        for category, pattern in PATTERNS.items()
    }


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
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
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
