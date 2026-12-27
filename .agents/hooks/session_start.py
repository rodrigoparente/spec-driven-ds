#!/usr/bin/env python3
"""SessionStart hook (read-only): checks tools, nbstripout filter, open specs, and executed runs."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from common import (  # noqa: E402
    PLAN_FILE_RE,
    SPEC_FILE_RE,
    emit_session_start,
    find_project_tool,
    parse_format_arg,
    parse_payload,
    parse_plan_status,
    parse_spec_status,
)


def _has_nbstripout_filter(root: Path, git_exe: str) -> bool:
    try:
        r = subprocess.run(
            [git_exe, "config", "--get", "filter.nbstripout.clean"],
            capture_output=True,
            text=True,
            cwd=root,
            check=False,
            timeout=5,
        )
    except subprocess.TimeoutExpired:
        return False
    return r.returncode == 0 and bool(r.stdout.strip())


def _toolchain_warnings(root: Path) -> list[str]:
    warnings: list[str] = []
    missing = [
        t
        for t in ("ruff", "jupytext", "pytest", "nbstripout")
        if find_project_tool(root, t) is None
    ]
    if missing:
        warnings.append(f"Warning: missing workspace tools ({', '.join(missing)}); run `uv sync`.")
    git_exe = shutil.which("git")
    if (root / ".git").exists() and git_exe and not _has_nbstripout_filter(root, git_exe):
        warnings.append(
            "Warning: `nbstripout` git filter is not configured; "
            "run `uv run nbstripout --install --attributes .gitattributes`."
        )
    return warnings


def _active_plans(root: Path) -> list[str]:
    """Return stems for active numbered plans under `plans/`."""
    plans_dir = root / "plans"
    if not plans_dir.is_dir():
        return []
    active: list[str] = []
    for path in sorted(plans_dir.glob("*.md")):
        if not PLAN_FILE_RE.match(path.name):
            continue
        try:
            status = parse_plan_status(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        if status == "active":
            active.append(path.stem)
    return active


def _open_specs(root: Path) -> tuple[list[str], list[str]]:
    """Return `(summaries, approved_stems)` for draft or approved numbered specs under `specs/`."""
    specs_dir = root / "specs"
    if not specs_dir.is_dir():
        return [], []
    summaries: list[str] = []
    approved: list[str] = []
    for path in sorted(specs_dir.glob("*.md")):
        if not SPEC_FILE_RE.match(path.name):
            continue
        try:
            status = parse_spec_status(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        if status in ("draft", "approved"):
            summaries.append(f"{path.stem} ({status})")
            if status == "approved":
                approved.append(path.stem)
    return summaries, approved


def _notebook_has_outputs(nb_path: Path) -> bool:
    if not nb_path.is_file():
        return False
    try:
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    cells = nb.get("cells") if isinstance(nb, dict) else None
    if not isinstance(cells, list):
        return False
    return any(
        isinstance(cell, dict)
        and cell.get("cell_type") == "code"
        and (cell.get("execution_count") is not None or bool(cell.get("outputs")))
        for cell in cells
    )


def _executed_open_specs(root: Path, approved_stems: list[str]) -> list[str]:
    """Return approved stems with executed `.ipynb` outputs and no report yet."""
    return [
        stem
        for stem in approved_stems
        if _notebook_has_outputs(root / "notebooks" / f"{stem}.ipynb")
        and not (root / "docs" / "reports" / f"{stem}.md").is_file()
    ]


def main(argv: list[str] | None = None) -> None:
    fmt = parse_format_arg(argv)
    ctx = parse_payload(fmt)
    messages = _toolchain_warnings(ctx.root)
    if (ctx.root / "specs" / "context.md").is_file():
        messages.append("Project overview: specs/context.md")
    if active_plans := _active_plans(ctx.root):
        messages.append(f"Active plans: {', '.join(active_plans)}")
    open_specs, approved_stems = _open_specs(ctx.root)
    if open_specs:
        messages.append(f"Open specs: {', '.join(open_specs)}")
    if executed := _executed_open_specs(ctx.root, approved_stems):
        messages.append(f"Executed open specs: {', '.join(executed)}")
    emit_session_start("\n".join(messages), fmt=fmt)


if __name__ == "__main__":
    main()
