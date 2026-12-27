#!/usr/bin/env python3
"""PostToolUse hook: formats/lints edited Python files, checks src/ AST, syncs notebooks, lints specs."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
_TOOLS_DIR = str(Path(__file__).resolve().parents[1] / "tools")
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)
from ast_checks import check_python_source  # noqa: E402
from common import (  # noqa: E402
    PLAN_FILE_RE,
    SPEC_FILE_RE,
    HookContext,
    emit_post_tool_feedback,
    find_project_tool,
    find_venv_tool,
    parse_format_arg,
    parse_payload,
    parse_plan_status,
    parse_spec_status,
    run_ruff,
)

_COMMENT_RE = re.compile(r"<!--.*?-->", flags=re.S)
_OPEN_RE = re.compile(r"\[open(?::|\])", flags=re.IGNORECASE)
_TBD_RE = re.compile(r"\bTBD\b")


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


def _has_nonempty_checks_section(text: str) -> bool:
    in_checks = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            if in_checks:
                return False
            if line[3:].strip().lower() == "checks":
                in_checks = True
            continue
        if in_checks and line:
            return True
    return False


def _check_spec(rel: str, target: Path) -> tuple[str, str]:
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ("", "")
    status = parse_spec_status(text)
    if status == "done":
        return ("", "")
    if status is None:
        return (
            "",
            f"Spec warnings in {rel}:\n- {rel} is missing a valid Status header "
            "(expected draft, approved, or done).",
        )

    stripped = _COMMENT_RE.sub("", text)
    warnings: list[str] = []
    if status == "approved":
        if _OPEN_RE.search(stripped):
            warnings.append(f"{rel} is Status: approved but still contains `[OPEN]` items.")
        if "*(proposed)*" in stripped:
            warnings.append(f"{rel} is Status: approved but still contains `*(proposed)*` tags.")
    if not _has_nonempty_checks_section(stripped):
        warnings.append(f"{rel} is missing concrete verification items under `## Checks`.")
    if _TBD_RE.search(stripped):
        warnings.append(
            f"{rel} contains `TBD` placeholder(s); replace with concrete values or `[OPEN: ...]`."
        )

    if warnings:
        return ("", f"Spec warnings in {rel}:\n" + "\n".join(f"- {w}" for w in warnings))
    return ("", "")


def _check_plan(rel: str, target: Path) -> tuple[str, str]:
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ("", "")
    status = parse_plan_status(text)
    if status in ("done", "dropped"):
        return ("", "")

    stripped = _COMMENT_RE.sub("", text)
    warnings: list[str] = []
    if status is None:
        warnings.append(
            f"{rel} is missing a valid Status header (expected active, done, or dropped)."
        )
    if _TBD_RE.search(stripped):
        warnings.append(
            f"{rel} contains `TBD` placeholder(s); replace with concrete values or mark provisional."
        )

    if warnings:
        return ("", f"Plan warnings in {rel}:\n" + "\n".join(f"- {w}" for w in warnings))
    return ("", "")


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
            [python_exe, str(ctx.root / ".agents/tools/check_notebook.py"), str(target)],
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


def _src_ast_warning(rel: str, target: Path) -> str:
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    if warnings := check_python_source(text, include_src_checks=True):
        return f"Code warnings in {rel}:\n" + "\n".join(f"WARNING: {w}" for w in warnings)
    return ""


def check_edited_file(ctx: HookContext) -> tuple[str, str]:
    """Run static checks on edited Python files or specs and return `(error_text, warning_text)`."""
    if ctx.tool_error:
        return ("", "")
    rel = ctx.rel_path()
    if not rel:
        return ("", "")
    target = ctx.root / rel
    if not target.is_file():
        return ("", "")
    if rel.startswith("specs/") and SPEC_FILE_RE.match(target.name):
        return _check_spec(rel, target)
    if rel.startswith("plans/") and PLAN_FILE_RE.match(target.name):
        return _check_plan(rel, target)
    if not rel.endswith(".py"):
        return ("", "")

    ruff_exe = find_project_tool(ctx.root, "ruff")
    if ruff_exe is None:
        warns = [f"Skipped ruff lint/sync for {rel}: ruff is not installed (run `uv sync`)."]
        if rel.startswith("src/") and (ast_warn := _src_ast_warning(rel, target)):
            warns.append(ast_warn)
        return ("", "\n".join(warns))

    if rel.startswith("notebooks/py/"):
        return _check_notebook(ctx, rel, target, ruff_exe)

    fatal, errs = run_ruff(ctx.root, str(target), ruff_exe=ruff_exe)
    err_text = f"Lint issues in {rel}:\n" + "\n".join(errs) if errs else ""
    warn_text = _src_ast_warning(rel, target) if rel.startswith("src/") and not fatal else ""
    return (err_text, warn_text)


def main(argv: list[str] | None = None) -> None:
    fmt = parse_format_arg(argv)
    ctx = parse_payload(fmt)
    err_text, warn_text = check_edited_file(ctx)
    emit_post_tool_feedback(err_text, warn_text, fmt=fmt, rel_path=ctx.rel_path())


if __name__ == "__main__":
    main()
