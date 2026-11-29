#!/usr/bin/env python3
"""Repository entrypoint for the skill's canonical rewrite checker."""
from __future__ import annotations

import importlib.util
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "skills/dorami-report-fmt/scripts/check_rewrite.py"
spec = importlib.util.spec_from_file_location("dorami_check_rewrite", SOURCE)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

PATTERNS = module.PATTERNS
SCOPE_NOTICE = module.SCOPE_NOTICE
compare = module.compare
report = module.report
unified_diff = module.unified_diff
main = module.main

if __name__ == "__main__":
    raise SystemExit(main())
