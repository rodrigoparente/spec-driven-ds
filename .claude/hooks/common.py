"""Shared lifecycle hook helpers for Claude Code."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SPEC_FILE_RE = re.compile(r"^\d{2}-.+\.md$")
PLAN_FILE_RE = re.compile(r"^\d{2}-.+\.md$")


def _parse_header_status(text: str, allowed: tuple[str, ...]) -> str | None:
    """Return status from a markdown header (before `## `) when in `allowed`, else None."""
    for raw in text.splitlines():
        if raw.startswith("## "):
            break
        line = raw.strip().lstrip("-* ").replace("*", "").replace("`", "")
        if line.lower().startswith("status:"):
            value = line.split(":", 1)[1].split("·", 1)[0].strip().lower()
            return value if value in allowed else None
    return None


def parse_spec_status(text: str) -> str | None:
    """Return `draft`, `approved`, or `done` from a spec's header (before `## `), else None."""
    return _parse_header_status(text, ("draft", "approved", "done"))


def parse_plan_status(text: str) -> str | None:
    """Return `active`, `done`, or `dropped` from a plan's header (before `## `), else None."""
    return _parse_header_status(text, ("active", "done", "dropped"))


@dataclass
class HookContext:
    root: Path
    file_path: str = ""
    raw_tool_input: dict[str, Any] = field(default_factory=dict)
    parse_error: bool = False

    def __post_init__(self) -> None:
        self.root = self.root.resolve()

    def raw_path(self) -> Path | None:
        """Return lexically normalized path without resolving symlinks, or None if unset."""
        if not self.file_path:
            return None
        expanded = Path(self.file_path).expanduser()
        path = expanded if expanded.is_absolute() else self.root / expanded
        return Path(os.path.normpath(path))

    def abs_path(self) -> Path | None:
        """Return resolved absolute path for `file_path`, or None if unset."""
        raw = self.raw_path()
        return raw.resolve() if raw is not None else None

    def raw_rel_path(self) -> str:
        """Return non-symlink-resolved project-relative forward-slash path, or empty string."""
        raw = self.raw_path()
        if raw is None:
            return ""
        try:
            return raw.relative_to(self.root).as_posix()
        except ValueError:
            return ""

    def rel_path(self) -> str:
        """Return resolved project-relative forward-slash path, or empty string."""
        abs_p = self.abs_path()
        if abs_p is None:
            return ""
        try:
            return abs_p.relative_to(self.root).as_posix()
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


def _venv_dirs(root: Path) -> list[Path]:
    dirs = [root / ".venv", root / "venv"]
    if active := os.environ.get("VIRTUAL_ENV"):
        dirs.append(Path(active))
    return dirs


def find_venv_tool(root: Path, tool: str) -> str | None:
    """Locate an executable inside project venvs only (`.venv/`, `venv/`, `VIRTUAL_ENV`)."""
    for venv_dir in _venv_dirs(root):
        candidate = venv_dir / "bin" / tool
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def find_project_tool(root: Path, tool: str) -> str | None:
    """Locate a CLI executable in `.venv/`, `venv/`, `VIRTUAL_ENV`, or `PATH`."""
    import shutil

    return find_venv_tool(root, tool) or shutil.which(tool)


def _extract_path(mapping: Any, *keys: str) -> str:
    if not isinstance(mapping, dict):
        return ""
    for key in keys:
        val = mapping.get(key)
        if isinstance(val, str) and val:
            return val
    return ""


def parse_payload() -> HookContext:
    """Parse stdin JSON into a normalized HookContext."""
    raw_text = sys.stdin.read().strip()
    if not raw_text:
        return HookContext(root=_detect_root({}))
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError:
        return HookContext(root=_detect_root({}), parse_error=True)
    if not isinstance(data, dict):
        return HookContext(root=_detect_root({}), parse_error=True)

    tool_input = data.get("tool_input")
    raw_input = tool_input if isinstance(tool_input, dict) else {}
    return HookContext(
        root=_detect_root(data),
        file_path=_extract_path(raw_input, "file_path", "notebook_path", "path"),
        raw_tool_input=raw_input,
    )


def run_project_tool(
    root: Path,
    tool: str,
    *args: str,
    env: dict[str, str] | None = None,
    timeout: int = 60,
) -> subprocess.CompletedProcess[str] | None:
    """Run a CLI tool via `.venv/`, `venv/`, `VIRTUAL_ENV`, or PATH; None if missing."""
    exe = find_project_tool(root, tool)
    if exe is None:
        return None
    cmd = (exe, *args)
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=root,
            env=env,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            cmd, returncode=124, stdout="", stderr=f"{tool} timed out after {timeout}s."
        )


def _join_streams(*streams: str) -> str:
    parts = [s.strip() for s in streams if s and s.strip()]
    return "\n".join(parts)


def _run_ruff_subcmd(
    cmd: tuple[str, ...], root: Path, timeout: int = 30
) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=root,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None


def run_ruff(root: Path, target: str, ruff_exe: str | None = None) -> tuple[bool, list[str]]:
    """Run ruff check --fix and format. Return `(fatal_format_error, errors)`."""
    exe = ruff_exe or find_project_tool(root, "ruff")
    if exe is None:
        return False, ["ruff is not installed (run `uv sync`)."]
    cache_flags = () if os.access(root, os.W_OK) else ("--no-cache",)
    chk = _run_ruff_subcmd(
        (exe, "check", "--fix", "--unfixable", "F401", "--quiet", *cache_flags, target), root
    )
    if chk is None:
        return True, ["ruff check timed out after 30s."]
    fmt = _run_ruff_subcmd((exe, "format", "--quiet", *cache_flags, target), root)
    if fmt is None:
        return True, ["ruff format timed out after 30s."]
    if fmt.returncode != 0:
        out = _join_streams(fmt.stderr, fmt.stdout, chk.stdout, chk.stderr)
        return True, [f"ruff format:\n{out}"]
    if chk.returncode != 0:
        out = _join_streams(chk.stdout, chk.stderr)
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
        combined = f"{error_text}\n\n{warning_text}" if warning_text else error_text
        print(combined, file=sys.stderr)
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
