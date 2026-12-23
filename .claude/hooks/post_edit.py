#!/usr/bin/env python3
"""PostToolUse hook: formats/lints edited Python files and syncs notebooks."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from common import (  # noqa: E402
    HookContext,
    emit_post_tool_feedback,
    find_project_tool,
    find_venv_tool,
    parse_payload,
    run_ruff,
)


def _extract_warnings(stdout: str) -> list[str]:
    """Collect `WARNING:` lines and any indented continuation lines following them."""
    warnings: list[str] = []
    in_warn = False
    for line in stdout.splitlines():
        if line.startswith("WARNING:"):
            warnings.append(line)
            in_warn = True
        elif in_warn and line.startswith((" ", "\t")):
            warnings.append(line)
        else:
            in_warn = False
    return warnings


def _check_notebook(ctx: HookContext, rel: str, target: Path, ruff_exe: str) -> tuple[str, str]:
    jupytext_exe = find_project_tool(ctx.root, "jupytext")
    if jupytext_exe is None:
        _, errs = run_ruff(ctx.root, str(target), ruff_exe=ruff_exe)
        err_text = f"Lint issues in {rel}:\n" + "\n".join(errs) if errs else ""
        warn_text = f"Skipped jupytext sync for {rel}: jupytext is not installed (run `uv sync`)."
        return (err_text, warn_text)

    python_exe = find_venv_tool(ctx.root, "python") or sys.executable
    try:
        r = subprocess.run(
            [python_exe, str(ctx.root / ".claude/tools/check_notebook.py"), str(target)],
            capture_output=True,
            text=True,
            cwd=ctx.root,
            check=False,
            timeout=80,
        )
    except subprocess.TimeoutExpired:
        return (f"check_notebook.py timed out on {rel}.", "")

    if r.returncode != 0:
        return ((r.stdout + "\n" + r.stderr).strip(), "")
    warn_lines = _extract_warnings(r.stdout)
    if warn_lines:
        return ("", f"Notebook warnings in {rel}:\n" + "\n".join(warn_lines))
    return ("", "")


def check_edited_file(ctx: HookContext) -> tuple[str, str]:
    """Run static checks on edited Python files and return `(error_text, warning_text)`."""
    rel = ctx.rel_path()
    if not rel or not rel.endswith(".py"):
        return ("", "")
    target = ctx.root / rel
    if not target.is_file():
        return ("", "")

    ruff_exe = find_project_tool(ctx.root, "ruff")
    if ruff_exe is None:
        return ("", f"Skipped ruff lint/sync for {rel}: ruff is not installed (run `uv sync`).")

    if rel.startswith("notebooks/py/"):
        return _check_notebook(ctx, rel, target, ruff_exe)

    _, errs = run_ruff(ctx.root, str(target), ruff_exe=ruff_exe)
    return (f"Lint issues in {rel}:\n" + "\n".join(errs), "") if errs else ("", "")


def main() -> None:
    ctx = parse_payload()
    err_text, warn_text = check_edited_file(ctx)
    emit_post_tool_feedback(err_text, warn_text)


if __name__ == "__main__":
    main()
