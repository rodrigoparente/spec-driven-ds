#!/usr/bin/env python3
"""Build an editorial presentation deck (.pptx) from a JSON specification.

Usage:
  uv run --no-sync python .claude/skills/presentation/scripts/deck.py \
    docs/presentations/json/<name>.json [out.pptx] [--check] [--strict]
"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from deck.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
