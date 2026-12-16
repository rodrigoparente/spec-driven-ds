"""Standalone offline HTML serializer injecting canonical JSON into viewer.html."""

from __future__ import annotations

import json
from pathlib import Path

from model import ProjectGraph

_PLACEHOLDER = "__CODE_GRAPH_JSON__"
_DEFAULT_TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "viewer.html"


def safe_json_for_html(payload: dict) -> str:
    """Serialize payload deterministically and escape HTML script breakout sequences."""
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return (
        raw.replace("</", "<\\/")
        .replace("<!--", "<\\!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_html(
    graph: ProjectGraph,
    out_path: Path,
    template_path: Path = _DEFAULT_TEMPLATE,
) -> None:
    """Write standalone offline HTML to `out_path`, aborting if `out_path` is a symlink."""
    if out_path.is_symlink():
        raise RuntimeError(f"Refusing to overwrite symlink destination: {out_path}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    template = template_path.read_text(encoding="utf-8")
    if _PLACEHOLDER not in template:
        raise RuntimeError(f"Template missing placeholder {_PLACEHOLDER}: {template_path}")
    html_text = template.replace(_PLACEHOLDER, safe_json_for_html(graph.to_dict()), 1)
    out_path.write_text(html_text, encoding="utf-8", newline="\n")
