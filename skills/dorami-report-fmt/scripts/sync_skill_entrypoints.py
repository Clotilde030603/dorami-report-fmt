#!/usr/bin/env python3
"""Synchronize project skill entrypoints and their reference documents."""
from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCE_DIR = ROOT / "skills" / "dorami-report-fmt"
SOURCE = SOURCE_DIR / "SKILL.md"
REFERENCES = ("style-guide.md", "ai-like-phrasing-guide.md", "report-template.md", "do-not.md", "memo-source-lock.md")
RUNTIME_SCRIPTS = ("check_rewrite.py", "proofread.py", "macos_spellcheck.swift")
TARGETS = [
    ROOT / ".agents" / "skills" / "dorami-report-fmt",
    ROOT / ".claude" / "skills" / "dorami-report-fmt",
]


def main() -> int:
    if not SOURCE.is_file():
        print(f"Missing source skill: {SOURCE}")
        return 1
    for target in TARGETS:
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE, target / "SKILL.md")
        (target / "references").mkdir(exist_ok=True)
        for name in REFERENCES:
            shutil.copy2(SOURCE_DIR / "references" / name, target / "references" / name)
        (target / "scripts").mkdir(exist_ok=True)
        for name in RUNTIME_SCRIPTS:
            shutil.copy2(SOURCE_DIR / "scripts" / name, target / "scripts" / name)
        shutil.copy2(SOURCE_DIR / "requirements-proofread.txt", target / "requirements-proofread.txt")
        print(f"synced: {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
