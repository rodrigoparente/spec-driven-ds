#!/usr/bin/env python3
"""PreToolUse hook: blocks Claude Code from accessing secrets or raw .ipynb files."""

from __future__ import annotations

import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from common import HookContext, emit_pre_tool_decision, parse_payload  # noqa: E402

ALLOWED_ENV_TEMPLATES = {".env.example", ".env.template"}


def _is_secret_env(name: str) -> bool:
    low = name.lower()
    return low.startswith(".env") and low not in ALLOWED_ENV_TEMPLATES


def _has_secret_env_part(path: Path) -> str | None:
    for part in path.parts:
        if _is_secret_env(part):
            return part
    return None


def _is_blocked_glob(glob_pattern: str) -> str | None:
    low = glob_pattern.lower()
    if ".env" in low and not any(t in low for t in ALLOWED_ENV_TEMPLATES):
        return f"Blocked glob pattern targeting secret files: {glob_pattern} (per CLAUDE.md)."
    if ".ipynb" in low:
        return (
            f"Blocked glob pattern targeting raw notebooks: {glob_pattern}. "
            "Search notebooks/py/ or inspect outputs via nb_summary.py."
        )
    return None


def _is_blocked_notebook_path(rel: str) -> bool:
    rel_low = rel.lower().rstrip("/")
    if not rel_low:
        return False
    if rel_low.startswith("notebooks/") and rel_low.endswith(".ipynb"):
        return True
    # Block directory-wide Grep directly over notebooks/ (allow notebooks/py/).
    return rel_low == "notebooks"


def denial_reason(ctx: HookContext) -> str:
    """Return a denial message if `ctx` targets a restricted path or pattern, else empty."""
    if ctx.parse_error:
        return "Blocked tool call: malformed PreToolUse hook payload."

    glob_pat = ctx.raw_tool_input.get("glob")
    if isinstance(glob_pat, str) and (reason := _is_blocked_glob(glob_pat)):
        return reason

    raw_p = ctx.raw_path()
    abs_p = ctx.abs_path()
    if raw_p is None or abs_p is None:
        return ""

    if secret := _has_secret_env_part(raw_p) or _has_secret_env_part(abs_p):
        return f"Blocked access to secret file {secret} (per CLAUDE.md)."

    try:
        ssh_dir = (Path.home() / ".ssh").resolve()
    except RuntimeError:
        return "Blocked tool call: cannot resolve HOME to verify ~/.ssh restriction."
    if abs_p.is_relative_to(ssh_dir):
        return "Blocked access to ~/.ssh (per CLAUDE.md)."

    for rel in (ctx.rel_path(), ctx.raw_rel_path()):
        if _is_blocked_notebook_path(rel):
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
