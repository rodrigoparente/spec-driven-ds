"""Unified Intermediate Representation (IR) dataclasses for code-graph."""

from __future__ import annotations

import ast
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ADAPTER_ORDER: dict[str, int] = {"airflow": 0, "notebook": 1, "decorated": 2, "script": 3}
_CTRL_MAP = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}
_CALL_KEYS = (
    "callee",
    "args_text",
    "line",
    "col",
    "assigned_to",
    "condition",
    "is_await",
    "target_symbol_id",
    "is_internal",
)
_SYM_KEYS = (
    "id",
    "name",
    "qualname",
    "file",
    "line",
    "end_line",
    "is_method",
    "class_name",
    "parent_symbol_id",
    "returns",
    "docstring",
)


def escape_ctrl(text: str) -> str:
    """Backslash-escape ASCII control characters so displayed lines stay single-line."""
    return "".join(
        _CTRL_MAP[c]
        if c in _CTRL_MAP
        else (f"\\x{ord(c):02x}" if ord(c) < 0x20 or ord(c) == 0x7F else c)
        for c in text
    )


def _pick(obj: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    return {k: getattr(obj, k) for k in keys}


@dataclass(frozen=True)
class DiscoveredFile:
    abs_path: Path
    rel_path: str
    explicit: bool
    ext: str


@dataclass(frozen=True)
class Param:
    name: str
    annotation: str = ""
    default: str = ""
    kind: str = "positional"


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
    owner_id: str
    file: str
    assigned_to: str = ""
    condition: str = ""
    is_await: bool = False
    target_symbol_id: str | None = None
    is_internal: bool = False

    def to_dict(self) -> dict[str, Any]:
        return _pick(self, _CALL_KEYS)


@dataclass(frozen=True)
class CallerRef:
    caller_id: str
    label: str
    file: str
    line: int
    kind: str = "function"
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
    self_param: str = ""
    decorators: list[str] = field(default_factory=list)
    parent_symbol_id: str | None = None
    returns_self: bool = False
    local_var_classes: dict[str, str] = field(default_factory=dict)

    def signature_text(self) -> str:
        parts = [
            f"{'*' if p.kind == 'vararg' else ('**' if p.kind == 'kwarg' else '')}{p.name}"
            + (f": {p.annotation}" if p.annotation else "")
            + (f" = {p.default}" if p.default else "")
            for p in self.params
        ]
        return f"({', '.join(parts)})" + (f" -> {self.returns}" if self.returns else "")

    def to_dict(self) -> dict[str, Any]:
        d = _pick(self, _SYM_KEYS)
        p_list, c_list, cb_list = (
            [asdict(p) for p in self.params],
            [c.to_dict() for c in self.calls],
            [asdict(c) for c in self.called_by],
        )
        return {**d, "params": p_list, "calls": c_list, "called_by": cb_list}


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
    abs_path: Path
    module: str
    kind: str
    docstring: str
    explicit: bool
    imports: list[ImportRef]
    symbols: list[Symbol]
    module_calls: list[CallRef]
    cells: list[NotebookCell]
    tree: ast.Module
    symbol_decorators: dict[str, list[ast.expr]] = field(default_factory=dict)
    defined_classes: dict[str, str] = field(default_factory=dict)
    module_var_classes: dict[str, str] = field(default_factory=dict)


@dataclass
class StepItem:
    label: str
    callee: str
    args_text: str
    file: str
    line: int
    assigned_to: str = ""
    condition: str = ""
    is_await: bool = False
    is_internal: bool = False
    is_cycle: bool = False
    target_symbol_id: str | None = None
    children: list[StepItem] = field(default_factory=list)


@dataclass
class FlowNode:
    id: str
    label: str
    kind: str
    file: str
    line: int
    badge: str = ""
    operator: str = ""
    target_symbol_id: str | None = None
    target_file: str | None = None
    sub_flow_id: str | None = None
    assigned_to: str = ""
    condition: str = ""
    args_text: str = ""
    docstring: str = ""
    steps: list[StepItem] = field(default_factory=list)


@dataclass(frozen=True)
class FlowEdge:
    source: str
    target: str
    kind: str = "sequence"
    label: str = ""


@dataclass
class Flow:
    id: str
    title: str
    kind: str
    adapter: str
    file: str
    line: int
    docstring: str = ""
    nodes: list[FlowNode] = field(default_factory=list)
    edges: list[FlowEdge] = field(default_factory=list)


@dataclass
class ProjectGraph:
    """Top-level IR serialized to both HTML JSON and Markdown."""

    name: str
    counts: dict[str, int]
    max_depth: int
    adapters: list[str]
    files: list[ParsedFile]
    symbols: dict[str, Symbol]
    flows: list[Flow]

    @property
    def summary_line(self) -> str:
        c = self.counts
        return f"files={c['files']} flows={c['flows']} symbols={c['symbols']} calls={c['calls']} skipped={c['skipped']}"

    def to_dict(self) -> dict[str, Any]:
        files = sorted(self.files, key=lambda f: f.path)
        syms = sorted(self.symbols.values(), key=lambda s: (s.file, s.line, s.qualname))
        flows = sorted(
            self.flows, key=lambda fl: (ADAPTER_ORDER.get(fl.adapter, 99), fl.file, fl.line, fl.id)
        )
        meta = {
            "name": self.name,
            "summary": self.summary_line,
            "counts": dict(self.counts),
            "max_depth": self.max_depth,
            "adapters": self.adapters,
        }
        file_rows = [
            {
                "path": f.path,
                "module": f.module,
                "kind": f.kind,
                "docstring": f.docstring,
                "symbol_ids": [s.id for s in f.symbols],
            }
            for f in files
        ]
        return {
            "meta": meta,
            "files": file_rows,
            "symbols": {s.id: s.to_dict() for s in syms},
            "flows": [asdict(fl) for fl in flows],
        }
