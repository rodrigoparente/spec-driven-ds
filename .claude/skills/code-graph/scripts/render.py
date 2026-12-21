"""Serialize a ProjectGraph to the offline HTML viewer and a Markdown summary."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.model import Flow, FlowNode, ProjectGraph, StepItem, Symbol

PLACEHOLDER = "__CODE_GRAPH_JSON__"
VIEWER_TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "viewer.html"
_CTRL = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}


# -- HTML ---------------------------------------------------------------------------


def safe_json_for_html(payload: dict[str, Any]) -> str:
    """Deterministic ASCII JSON that cannot break out of a `<script>` element.

    Both escapes stay valid JSON, so the viewer can `JSON.parse` the text unchanged
    (`ensure_ascii` already escapes U+2028/U+2029).
    """
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return raw.replace("</", "<\\/").replace("<!--", "\\u003c!--")


def render_html(graph: ProjectGraph, template_path: Path = VIEWER_TEMPLATE) -> str:
    template = template_path.read_text(encoding="utf-8")
    if template.count(PLACEHOLDER) != 1:
        raise RuntimeError(f"Template must contain {PLACEHOLDER} exactly once: {template_path}")
    return template.replace(PLACEHOLDER, safe_json_for_html(graph.to_dict()))


# -- Markdown -----------------------------------------------------------------------


def _esc(text: str) -> str:
    """Escape control characters so every Markdown entry stays on one line."""
    return "".join(
        _CTRL.get(c) or (f"\\x{ord(c):02x}" if ord(c) < 0x20 or ord(c) == 0x7F else c) for c in text
    )


def _signature(sym: Symbol) -> str:
    star = {"vararg": "*", "kwarg": "**"}
    parts: list[str] = []
    seen_posonly = False
    seen_kwonly_sep = False
    for p in sym.params:
        if p.kind == "posonly":
            seen_posonly = True
        elif seen_posonly:
            parts.append("/")
            seen_posonly = False
        if p.kind == "kwonly" and not seen_kwonly_sep:
            if not any(prev == "*" or prev.startswith("*") for prev in parts):
                parts.append("*")
            seen_kwonly_sep = True
        parts.append(
            star.get(p.kind, "")
            + p.name
            + (f": {p.annotation}" if p.annotation else "")
            + (f" = {p.default}" if p.default else "")
        )
    if seen_posonly:
        parts.append("/")
    return f"({', '.join(parts)})" + (f" -> {sym.returns}" if sym.returns else "")


def _step_lines(steps: list[StepItem], depth: int, out: list[str]) -> None:
    for s in steps:
        assigned = f" -> {_esc(s.assigned_to)}" if s.assigned_to else ""
        cond = f" [if {_esc(s.condition)}]" if s.condition else ""
        tags = (" [cycle]" if s.is_cycle else "") + (f" [via {_esc(s.via)}]" if s.via else "")
        tags += "" if s.is_internal else " [ext]"
        out.append(
            f"{'  ' * depth}- {_esc(s.label)}(){assigned}{cond}{tags} ({_esc(s.file)}:{s.line})"
        )
        _step_lines(s.children, depth + 1, out)


def _node_meta(node: FlowNode) -> str:
    parts = [_esc(node.operator)] if node.operator else []
    if node.condition:
        parts.append(f"if {_esc(node.condition)}")
    if node.target_file:
        parts.append(f"file={_esc(node.target_file)}")
    if node.sub_flow_id:
        parts.append(f"sub_flow={_esc(node.sub_flow_id)}")
    return f" [{' | '.join(parts)}]" if parts else ""


def _flow_lines(flow: Flow, out: list[str]) -> None:
    out.append(f"### {_esc(flow.file)}:{flow.line} — {_esc(flow.title)} ({flow.kind})")
    if flow.kind == "dag" and flow.edges:
        label = {n.id: _esc(n.label) for n in flow.nodes}
        wiring = [
            f"{label.get(e.source, e.source)} -> {label.get(e.target, e.target)}"
            + (" (cycle)" if e.kind == "cycle" else "")
            for e in flow.edges
        ]
        out.append(f"wiring: {', '.join(wiring)}")
    for idx, node in enumerate(flow.nodes, start=1):
        out.append(f"{idx}. {_esc(node.label)}{_node_meta(node)} ({_esc(node.file)}:{node.line})")
        _step_lines(node.steps, 1, out)
    out.append("")


def render_markdown(graph: ProjectGraph) -> str:
    """Prose-free summary whose second line equals the payload's `meta.summary`."""
    out = [f"# {_esc(graph.name)} — code graph", graph.summary_line, "", "## Flows"]
    for flow in graph.flows:
        _flow_lines(flow, out)
    out.append("## Symbols")
    for sym in graph.sorted_symbols():
        out.append(f"- {_esc(sym.qualname)}{_esc(_signature(sym))} [{_esc(sym.file)}:{sym.line}]")
        if sym.calls:
            calls = (("await " if c.is_await else "") + c.callee for c in sym.calls)
            out.append("  calls: " + ", ".join(_esc(c) for c in calls))
        if sym.called_by:
            callers = (f"{_esc(cb.label)} ({_esc(cb.file)}:{cb.line})" for cb in sym.called_by)
            out.append("  called_by: " + ", ".join(callers))
    return "\n".join(out).rstrip() + "\n"
