"""Notebook adapter for `.ipynb` and `# %%` percent scripts."""

from __future__ import annotations

from model import Flow, FlowEdge, FlowNode, ParsedFile
from resolve import ProjectContext, build_call_steps


class NotebookAdapter:
    """Adapter emitting cell-by-cell execution flows for notebooks."""

    name, priority = "notebook", 30

    def matches(self, parsed: ParsedFile) -> bool:
        return parsed.kind in {"ipynb", "percent"}

    def extract(self, parsed: ParsedFile, ctx: ProjectContext) -> list[Flow]:
        nodes: list[FlowNode] = []
        for cell in parsed.cells:
            if not cell.calls and not cell.defined_symbol_ids:
                continue
            defs = [ctx.symbols[sid].name for sid in cell.defined_symbol_ids if sid in ctx.symbols]
            nodes.append(
                FlowNode(
                    f"cell:{parsed.path}:{cell.index}:{cell.start_line}",
                    cell.title,
                    "cell",
                    parsed.path,
                    cell.start_line,
                    f"defs: {', '.join(defs)}" if defs else "",
                    target_symbol_id=cell.defined_symbol_ids[0]
                    if len(cell.defined_symbol_ids) == 1
                    else None,
                    steps=build_call_steps(cell.calls, ctx, ctx.max_depth),
                )
            )
        if not nodes:
            return []
        edges = [FlowEdge(a.id, b.id, "sequence") for a, b in zip(nodes, nodes[1:], strict=False)]
        return [
            Flow(
                f"flow:notebook:{parsed.path}:1",
                parsed.path,
                "notebook",
                self.name,
                parsed.path,
                1,
                parsed.docstring,
                nodes,
                edges,
            )
        ]
