#!/usr/bin/env python3
"""PreToolUse hook: blocks Claude Code from accessing secrets or raw .ipynb files."""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import HookContext, emit_pre_tool_decision, parse_payload  # noqa: E402

ALLOWED_ENV_TEMPLATES = {".env.example", ".env.template"}


def _is_secret_env(name: str) -> bool:
    low = name.lower()
    return (low == ".env" or low.startswith(".env.")) and low not in ALLOWED_ENV_TEMPLATES


def denial_reason(ctx: HookContext) -> str:
    """Return a denial message if `ctx.file_path` is restricted, else empty string."""
    abs_p = ctx.abs_path()
    if abs_p is None:
        return ""
    raw_name = Path(os.path.expanduser(ctx.file_path)).name

    if _is_secret_env(raw_name) or _is_secret_env(abs_p.name):
        return f"Blocked access to secret file {raw_name} (per CLAUDE.md)."

    ssh_dir = (Path.home() / ".ssh").resolve()
    if abs_p == ssh_dir or ssh_dir in abs_p.parents:
        return "Blocked access to ~/.ssh (per CLAUDE.md)."

    rel = ctx.rel_path()
    rel_low = rel.lower()
    if rel_low.startswith("notebooks/") and rel_low.endswith(".ipynb"):
        return (
            f"Blocked direct access to {rel}. Edit notebooks/py/<NN-name>.py "
            "or inspect outputs via `uv run --no-sync python .claude/tools/nb_summary.py`."
        )
    return ""


def main() -> None:
    ctx = parse_payload()
    emit_pre_tool_decision(denial_reason(ctx))


if __name__ == "__main__":
    main()
