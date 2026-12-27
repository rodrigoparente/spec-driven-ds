"""Intermediate representation (IR) shared by every pipeline stage.

Fields declared with `metadata=INTERNAL` are working state for resolution and are
never serialized into the HTML payload.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

INTERNAL = {"internal": True}


def to_json(obj: Any) -> Any:
    """Recursively convert IR dataclasses to JSON-ready data, skipping internal fields."""
    if is_dataclass(obj) and not isinstance(obj, type):
        return {
            f.name: to_json(getattr(obj, f.name))
            for f in fields(obj)
            if not f.metadata.get("internal")
        }
    if isinstance(obj, list):
        return [to_json(x) for x in obj]
    if isinstance(obj, dict):
        return {k: to_json(v) for k, v in obj.items()}
    return obj


@dataclass(frozen=True)
class DiscoveredFile:
    abs_path: Path
    rel_path: str
    explicit: bool

    @property
    def ext(self) -> str:
        return self.abs_path.suffix


@dataclass(frozen=True)
class Param:
    name: str
    annotation: str = ""
    default: str = ""
    kind: str = "positional"  # posonly | positional | vararg | kwonly | kwarg


@dataclass(frozen=True)
class ImportRef:
    module: str
    name: str
    alias: str
    level: int = 0
    is_star: bool = False
    has_asname: bool = False


@dataclass
class CallRef:
    callee: str
    args_text: str
    line: int
    col: int
    owner_id: str = field(metadata=INTERNAL)
    file: str = field(metadata=INTERNAL)
    assigned_to: str = ""
    condition: str = ""
    is_await: bool = False
    target_symbol_id: str | None = None
    is_internal: bool = False
    via: str = ""  # set when a function is passed as an argument, not called: the receiving call


@dataclass(frozen=True)
class CallerRef:
    caller_id: str
    label: str
    file: str
    line: int
    kind: str = "function"  # function | module | cell | task
    flow_id: str | None = None


@dataclass
class Symbol:
    id: str
    name: str
    qualname: str
    file: str
    line: int
    end_line: int
    is_method: bool
    class_name: str
    params: list[Param]
    returns: str
    docstring: str
    calls: list[CallRef] = field(default_factory=list)
    called_by: list[CallerRef] = field(default_factory=list)
    parent_symbol_id: str | None = None
    # Resolution-only state.
    self_param: str = field(default="", metadata=INTERNAL)
    decorators: list[str] = field(default_factory=list, metadata=INTERNAL)
    returns_self: bool = field(default=False, metadata=INTERNAL)
    var_classes: dict[str, ast.expr] = field(default_factory=dict, metadata=INTERNAL)
    var_types: dict[str, ast.expr] = field(default_factory=dict, metadata=INTERNAL)
    cm_vars: set[str] = field(default_factory=set, metadata=INTERNAL)
    return_annotation: ast.expr | None = field(default=None, metadata=INTERNAL)
    attr_types: dict[str, ast.expr] = field(default_factory=dict, metadata=INTERNAL)
    attr_values: dict[str, ast.expr] = field(default_factory=dict, metadata=INTERNAL)


@dataclass
class NotebookCell:
    index: int
    title: str
    start_line: int
    end_line: int
    calls: list[CallRef] = field(default_factory=list)
    defined_symbol_ids: list[str] = field(default_factory=list)


@dataclass
class ParsedFile:
    path: str
    module: str
    kind: str  # python | percent | ipynb
    docstring: str
    explicit: bool
    imports: list[ImportRef]
    symbols: list[Symbol]
    module_calls: list[CallRef]
    cells: list[NotebookCell]
    tree: ast.Module = field(metadata=INTERNAL)
    defined_classes: dict[str, str] = field(default_factory=dict, metadata=INTERNAL)
    var_classes: dict[str, ast.expr] = field(default_factory=dict, metadata=INTERNAL)
    var_types: dict[str, ast.expr] = field(default_factory=dict, metadata=INTERNAL)
    cm_vars: set[str] = field(default_factory=set, metadata=INTERNAL)
    class_attr_types: dict[str, dict[str, ast.expr]] = field(
        default_factory=dict, metadata=INTERNAL
    )


@dataclass
class StepItem:
    label: str
    callee: str
    args_text: str
    file: str
    line: int
    assigned_to: str = ""
    condition: str = ""
    is_internal: bool = False
    is_cycle: bool = False
    via: str = ""
    target_symbol_id: str | None = None
    children: list[StepItem] = field(default_factory=list)


@dataclass
class FlowNode:
    id: str
    label: str
    kind: str  # task | cell | handler | entrypoint
    file: str
    line: int
    badge: str = ""
    operator: str = ""
    target_symbol_id: str | None = None
    target_file: str | None = None
    sub_flow_id: str | None = None
    condition: str = ""
    docstring: str = ""
    group: str = ""  # Airflow TaskGroup path (the task's stage), if any
    steps: list[StepItem] = field(default_factory=list)


@dataclass(frozen=True)
class FlowEdge:
    source: str
    target: str
    kind: str = "sequence"  # sequence | dependency | cycle


@dataclass
class Flow:
    id: str
    title: str
    kind: str  # dag | notebook | api | cli | script
    adapter: str
    file: str
    line: int
    docstring: str = ""
    nodes: list[FlowNode] = field(default_factory=list)
    edges: list[FlowEdge] = field(default_factory=list)


@dataclass
class ProjectGraph:
    """Top-level IR serialized to both the HTML payload and the Markdown summary."""

    name: str
    counts: dict[str, int]
    max_depth: int
    adapters: list[str]
    files: list[ParsedFile]
    symbols: dict[str, Symbol]
    flows: list[Flow]  # already in display order

    @property
    def summary_line(self) -> str:
        return " ".join(
            f"{k}={self.counts[k]}" for k in ("files", "flows", "symbols", "calls", "skipped")
        )

    def sorted_symbols(self) -> list[Symbol]:
        return sorted(self.symbols.values(), key=lambda s: (s.file, s.line, s.qualname))

    def to_dict(self) -> dict[str, Any]:
        return {
            "meta": {
                "name": self.name,
                "summary": self.summary_line,
                "counts": dict(self.counts),
                "max_depth": self.max_depth,
                "adapters": self.adapters,
            },
            "files": [
                {
                    "path": f.path,
                    "module": f.module,
                    "kind": f.kind,
                    "docstring": f.docstring,
                    "symbol_ids": [s.id for s in f.symbols],
                }
                for f in sorted(self.files, key=lambda f: f.path)
            ],
            "symbols": {s.id: to_json(s) for s in self.sorted_symbols()},
            "flows": to_json(self.flows),
        }
