"""Deterministic, prose-free Markdown serializer for ProjectGraph."""

from __future__ import annotations

from pathlib import Path

from model import Flow, FlowNode, ProjectGraph, StepItem, escape_ctrl


def _step_lines(steps: list[StepItem], indent: int, out: list[str]) -> None:
    pad = "  " * indent
    for s in steps:
        tgt = f" -> {escape_ctrl(s.assigned_to)}" if s.assigned_to else ""
        cond = f" [if {escape_ctrl(s.condition)}]" if s.condition else ""
        tags = f"{' [cycle]' if s.is_cycle else ''}{'' if s.is_internal else ' [ext]'}"
        out.append(
            f"{pad}- {escape_ctrl(s.label)}(){tgt}{cond}{tags} ({escape_ctrl(s.file)}:{s.line})"
        )
        if s.children:
            _step_lines(s.children, indent + 1, out)


def _node_meta(node: FlowNode) -> str:
    parts = [escape_ctrl(p) for p in (node.operator,) if p]
    if node.condition:
        parts.append(f"if {escape_ctrl(node.condition)}")
    if node.target_file:
        parts.append(f"file={escape_ctrl(node.target_file)}")
    if node.sub_flow_id:
        parts.append(f"sub_flow={escape_ctrl(node.sub_flow_id)}")
    return f" [{' | '.join(parts)}]" if parts else ""


def _flow_lines(flow: Flow, out: list[str]) -> None:
    out.append(
        f"### {escape_ctrl(flow.file)}:{flow.line} — {escape_ctrl(flow.title)} ({flow.kind})"
    )
    if flow.edges and flow.kind == "dag":
        lbl = {n.id: escape_ctrl(n.label) for n in flow.nodes}
        edges = [
            f"{lbl.get(e.source, e.source)} -> {lbl.get(e.target, e.target)}"
            + (" (cycle)" if e.kind == "cycle" else "")
            for e in flow.edges
        ]
        out.append(f"wiring: {', '.join(edges)}")
    for idx, node in enumerate(flow.nodes, start=1):
        out.append(
            f"{idx}. {escape_ctrl(node.label)}{_node_meta(node)} ({escape_ctrl(node.file)}:{node.line})"
        )
        if node.steps:
            _step_lines(node.steps, 1, out)
    out.append("")


def render_markdown(graph: ProjectGraph, out_path: Path) -> None:
    """Write deterministic Markdown summary to `out_path`, aborting on symlink."""
    if out_path.is_symlink():
        raise RuntimeError(f"Refusing to overwrite symlink destination: {out_path}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    data = graph.to_dict()
    lines = [f"# {escape_ctrl(graph.name)} — code graph", graph.summary_line, "", "## Flows"]
    flow_by_id = {fl.id: fl for fl in graph.flows}
    for fdict in data["flows"]:
        _flow_lines(flow_by_id[fdict["id"]], lines)
    lines.append("## Symbols")
    for sym_id in data["symbols"]:
        sym = graph.symbols[sym_id]
        lines.append(
            f"- {escape_ctrl(sym.qualname)}{escape_ctrl(sym.signature_text())} [{escape_ctrl(sym.file)}:{sym.line}]"
        )
        if sym.calls:
            lines.append(
                "  calls: "
                + ", ".join(
                    escape_ctrl(("await " if c.is_await else "") + c.callee) for c in sym.calls
                )
            )
        if sym.called_by:
            lines.append(
                "  called_by: "
                + ", ".join(
                    f"{escape_ctrl(cb.label)} ({escape_ctrl(cb.file)}:{cb.line})"
                    for cb in sym.called_by
                )
            )
    out_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8", newline="\n")
