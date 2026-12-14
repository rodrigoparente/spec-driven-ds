"""Shared lifecycle hook helpers for Claude Code."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class HookContext:
    root: Path
    file_path: str = ""

    def abs_path(self) -> Path | None:
        """Return resolved absolute path for `file_path`, or None if unset."""
        if not self.file_path:
            return None
        expanded = os.path.expanduser(self.file_path)
        return (
            Path(expanded).resolve()
            if os.path.isabs(expanded)
            else (self.root / expanded).resolve()
        )

    def rel_path(self) -> str:
        """Return project-relative forward-slash path, or empty string."""
        abs_p = self.abs_path()
        if abs_p is None:
            return ""
        try:
            return abs_p.relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return ""


def _detect_root(payload: dict[str, Any]) -> Path:
    if env_root := os.environ.get("CLAUDE_PROJECT_DIR"):
        return Path(env_root).resolve()
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        p = Path(cwd).resolve()
        for parent in [p, *p.parents]:
            if (parent / "pyproject.toml").exists():
                return parent
        return p
    return Path(__file__).resolve().parents[2]


def find_project_tool(root: Path, tool: str) -> str | None:
    """Locate a CLI executable in `.venv/`, `venv/`, `VIRTUAL_ENV`, or `PATH`."""
    venv_dirs = [root / ".venv", root / "venv"]
    if active := os.environ.get("VIRTUAL_ENV"):
        venv_dirs.append(Path(active))
    for venv_dir in venv_dirs:
        candidate = venv_dir / "bin" / tool
        if candidate.is_file():
            return str(candidate)
    return shutil.which(tool)


def _extract_path(mapping: Any, *keys: str) -> str:
    if not isinstance(mapping, dict):
        return ""
    for key in keys:
        if val := mapping.get(key):
            return str(val)
    return ""


def parse_payload() -> HookContext:
    """Parse stdin JSON into a normalized HookContext."""
    raw_text = sys.stdin.read().strip()
    try:
        data = json.loads(raw_text) if raw_text else {}
    except json.JSONDecodeError:
        data = {}

    return HookContext(
        root=_detect_root(data),
        file_path=_extract_path(data.get("tool_input"), "file_path", "notebook_path", "path"),
    )


def run_project_tool(
    root: Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str] | None:
    """Run a CLI tool via `.venv/`, `venv/`, `VIRTUAL_ENV`, or PATH; None if missing."""
    exe = find_project_tool(root, args[0])
    if exe is None:
        return None
    cmd = (exe, *args[1:])
    return subprocess.run(cmd, capture_output=True, text=True, cwd=root, env=env)


def run_ruff(root: Path, target: str) -> tuple[bool, list[str]]:
    """Run ruff check --fix and format. Return `(fatal_format_error, errors)`."""
    chk = run_project_tool(root, "ruff", "check", "--fix", "--unfixable", "F401", "--quiet", target)
    if chk is None:
        return False, ["ruff is not installed (run `uv sync`)."]
    fmt = run_project_tool(root, "ruff", "format", "--quiet", target)
    if fmt is not None and fmt.returncode != 0:
        out = (fmt.stderr or fmt.stdout).strip()
        return True, [f"ruff format:\n{out}"]
    if chk.returncode != 0:
        out = (chk.stdout or chk.stderr).strip()
        return False, [f"ruff check:\n{out}"]
    return False, []


def emit_pre_tool_decision(reason: str = "") -> None:
    """Emit PreToolUse decision (deny/block when `reason` is non-empty) and exit."""
    if reason:
        print(reason, file=sys.stderr)
        sys.exit(2)
    sys.exit(0)


def emit_post_tool_feedback(error_text: str = "", warning_text: str = "") -> None:
    """Emit PostToolUse result (feedback on check errors or warnings) and exit."""
    if error_text:
        print(error_text, file=sys.stderr)
        sys.exit(2)
    if warning_text:
        payload = {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": warning_text,
            }
        }
        print(json.dumps(payload))
    sys.exit(0)


def emit_session_start(message: str) -> None:
    """Emit SessionStart context injection and exit."""
    if msg := message.strip():
        print(msg)
    sys.exit(0)
