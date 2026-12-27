#!/usr/bin/env python3
"""PreToolUse hook: blocks Claude Code from accessing secrets or raw .ipynb files."""

from __future__ import annotations

import re
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from common import HookContext, emit_pre_tool_decision, parse_format_arg, parse_payload  # noqa: E402

ALLOWED_ENV_TEMPLATES = {".env.example", ".env.template"}
_ALLOWED_ENV_GLOB_RE = re.compile(r"^(?:\*\*/)?\.env\.(?:example|template)$")


def _is_secret_env(name: str) -> bool:
    low = name.lower()
    return low.startswith(".env") and low not in ALLOWED_ENV_TEMPLATES


def _has_secret_env_part(path: Path) -> str | None:
    for part in path.parts:
        if _is_secret_env(part):
            return part
    return None


def _is_blocked_glob(glob_pattern: str) -> str | None:
    low = glob_pattern.lower().strip()
    if ".env" in low and not _ALLOWED_ENV_GLOB_RE.match(low):
        return f"Blocked glob pattern targeting secret files: {glob_pattern} (per AGENTS.md)."
    if ".ipynb" in low:
        return (
            f"Blocked glob pattern targeting raw notebooks: {glob_pattern}. "
            "Search notebooks/py/ or inspect outputs via nb_summary.py."
        )
    return None


def _is_blocked_notebook_path(rel: str, *, is_dir: bool = False) -> bool:
    rel_low = rel.lower().rstrip("/")
    if not rel_low:
        return False
    if rel_low.startswith("notebooks/") and rel_low.endswith(".ipynb"):
        return True
    if rel_low == "notebooks":
        return True
    # Block non-`py` subdirectories under `notebooks/` (allow `notebooks/py` and `notebooks/py/...`).
    if rel_low.startswith("notebooks/") and not (
        rel_low == "notebooks/py" or rel_low.startswith("notebooks/py/")
    ):
        return is_dir or Path(rel_low).suffix == ""
    return False


def _blocked_glob_reason(raw_tool_input: dict[str, object]) -> str:
    patterns: list[str] = []
    for key in ("glob", "Pattern"):
        pat = raw_tool_input.get(key)
        if isinstance(pat, str):
            patterns.append(pat)
    includes = raw_tool_input.get("Includes")
    if isinstance(includes, list):
        patterns.extend(pat for pat in includes if isinstance(pat, str))
    for pat in patterns:
        if reason := _is_blocked_glob(pat):
            return reason
    return ""


def denial_reason(ctx: HookContext) -> str:
    """Return a denial message if `ctx` targets a restricted path or pattern, else empty."""
    if ctx.parse_error:
        return "Blocked tool call: malformed PreToolUse hook payload."

    if reason := _blocked_glob_reason(ctx.raw_tool_input):
        return reason

    raw_p = ctx.raw_path()
    abs_p = ctx.abs_path()
    if raw_p is None or abs_p is None:
        return ""

    if secret := _has_secret_env_part(raw_p) or _has_secret_env_part(abs_p):
        return f"Blocked access to secret file {secret} (per AGENTS.md)."

    try:
        ssh_dir = (Path.home() / ".ssh").resolve()
    except RuntimeError:
        return "Blocked tool call: cannot resolve HOME to verify ~/.ssh restriction."
    if abs_p.is_relative_to(ssh_dir):
        return "Blocked access to ~/.ssh (per AGENTS.md)."

    is_dir = raw_p.is_dir() or abs_p.is_dir()
    for rel in (ctx.rel_path(), ctx.raw_rel_path()):
        if _is_blocked_notebook_path(rel, is_dir=is_dir):
            return (
                f"Blocked direct access to {rel}. Edit notebooks/py/<NN-name>.py "
                "or inspect outputs via `uv run --no-sync python .agents/tools/nb_summary.py`."
            )
    return ""


def main(argv: list[str] | None = None) -> None:
    fmt = parse_format_arg(argv)
    ctx = parse_payload(fmt)
    emit_pre_tool_decision(denial_reason(ctx), fmt=fmt)


if __name__ == "__main__":
    main()
