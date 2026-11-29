#!/usr/bin/env python3
"""Flag changed numbers, quotes, and URLs in a draft rewrite for human review.

This is a deterministic review aid, not a semantic-equivalence proof.
"""
from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path

PATTERNS = {
    "numbers": re.compile(r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)*(?:\s?[%％])?"),
    "quotes": re.compile(r"“[^”\n]+”|‘[^’\n]+’"),
    "urls": re.compile(r"https?://[^\s)]+"),
}


def compare(original: str, rewritten: str) -> dict[str, tuple[int, int]]:
    """Return category -> (removed count, added count), without exposing content."""
    changes = {}
    for category, pattern in PATTERNS.items():
        before = Counter(pattern.findall(original))
        after = Counter(pattern.findall(rewritten))
        removed = sum((before - after).values())
        added = sum((after - before).values())
        if removed or added:
            changes[category] = (removed, added)
    return changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Flag factual-token changes in a report rewrite.")
    parser.add_argument("original", type=Path)
    parser.add_argument("rewritten", type=Path)
    args = parser.parse_args(argv)
    changes = compare(args.original.read_text(encoding="utf-8"), args.rewritten.read_text(encoding="utf-8"))
    if not changes:
        print("No number, quotation, or URL changes detected. Review meaning manually.")
        return 0
    for category, (removed, added) in changes.items():
        print(f"Review {category}: {removed} removed, {added} added")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
