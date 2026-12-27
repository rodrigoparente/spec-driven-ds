"""Modular presentation deck builder (pure-Python validation + python-pptx rendering)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .cli import default_output_path
from .validate import check


def build(spec: dict[str, Any], base: Path) -> Any:
    """Build a python-pptx Presentation from `spec` (requires `uv sync --group docs`)."""
    from .renderers import build_presentation

    return build_presentation(spec, base)


__all__ = ["build", "check", "default_output_path"]
