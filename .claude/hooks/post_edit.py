#!/usr/bin/env python3
"""PostToolUse hook: formats/lints edited Python files and syncs notebooks."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    HookContext,
    emit_post_tool_feedback,
    find_project_tool,
    parse_payload,
    run_ruff,
)


def check_edited_file(ctx: HookContext) -> tuple[str, str]:
    """Run static checks on edited Python files and return `(error_text, warning_text)`."""
    rel = ctx.rel_path()
    if not rel or not rel.endswith(".py"):
        return ("", "")
    target = ctx.root / rel
    if not target.exists():
        return ("", "")

    if rel.startswith("notebooks/py/"):
        if (
            find_project_tool(ctx.root, "jupytext") is None
            or find_project_tool(ctx.root, "ruff") is None
        ):
            return ("", "")
        python_exe = find_project_tool(ctx.root, "python") or sys.executable
        r = subprocess.run(
            [python_exe, str(ctx.root / ".claude/tools/check_notebook.py"), str(target)],
            capture_output=True,
            text=True,
            cwd=ctx.root,
        )
        if r.returncode != 0:
            return ((r.stdout + "\n" + r.stderr).strip(), "")
        warn_lines = [ln for ln in r.stdout.splitlines() if ln.startswith("WARNING:")]
        if warn_lines:
            return ("", f"Notebook warnings in {rel}:\n" + "\n".join(warn_lines))
        return ("", "")

    if find_project_tool(ctx.root, "ruff") is None:
        return ("", "")
    _, errs = run_ruff(ctx.root, str(target))
    return (f"Lint issues in {rel}:\n" + "\n".join(errs), "") if errs else ("", "")


def main() -> None:
    ctx = parse_payload()
    err_text, warn_text = check_edited_file(ctx)
    emit_post_tool_feedback(err_text, warn_text)


if __name__ == "__main__":
    main()
