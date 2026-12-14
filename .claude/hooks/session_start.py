#!/usr/bin/env python3
"""SessionStart hook (read-only): checks tools, nbstripout filter, and lists open specs."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    emit_session_start,
    find_project_tool,
    parse_payload,
)

SPEC_FILE_RE = re.compile(r"^\d{2}-.+\.md$")


def _has_nbstripout_filter(root: Path) -> bool:
    r = subprocess.run(
        ["git", "config", "--get", "filter.nbstripout.clean"],
        capture_output=True,
        text=True,
        cwd=root,
    )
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
    if (root / ".git").exists() and shutil.which("git") and not _has_nbstripout_filter(root):
        warnings.append(
            "Warning: `nbstripout` git filter is not configured; run `uv run nbstripout --install`."
        )
    return warnings


def _spec_status(text: str) -> str | None:
    """Return `draft`, `approved`, or `done` from a spec's header (before `## `), else None."""
    for raw in text.splitlines():
        if raw.startswith("## "):
            break
        line = raw.strip().lstrip("-* ").replace("*", "").replace("`", "")
        if line.lower().startswith("status:"):
            value = line.split(":", 1)[1].split("·", 1)[0].strip().lower()
            return value if value in ("draft", "approved", "done") else None
    return None


def _open_spec_summaries(root: Path) -> list[str]:
    """Return `stem (status)` labels for draft or approved numbered specs under `specs/`."""
    specs_dir = root / "specs"
    if not specs_dir.is_dir():
        return []
    summaries: list[str] = []
    for path in sorted(specs_dir.glob("*.md")):
        if not SPEC_FILE_RE.match(path.name):
            continue
        try:
            status = _spec_status(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        if status in ("draft", "approved"):
            summaries.append(f"{path.stem} ({status})")
    return summaries


def main() -> None:
    ctx = parse_payload()
    messages = _toolchain_warnings(ctx.root)
    if (ctx.root / "specs" / "context.md").is_file():
        messages.append("Project overview: specs/context.md")
    if open_specs := _open_spec_summaries(ctx.root):
        messages.append(f"Open specs: {', '.join(open_specs)}")
    emit_session_start("\n".join(messages))


if __name__ == "__main__":
    main()
