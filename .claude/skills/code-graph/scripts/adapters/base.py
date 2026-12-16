"""Adapter protocol and deterministic multi-pass adapter runner."""

from __future__ import annotations

from typing import Protocol

from model import ADAPTER_ORDER, CallerRef, Flow, ParsedFile
from resolve import ProjectContext


class Adapter(Protocol):
    """Protocol implemented by file-level flow adapters."""

    name: str
    priority: int

    def matches(self, parsed: ParsedFile) -> bool: ...
    def extract(self, parsed: ParsedFile, ctx: ProjectContext) -> list[Flow]: ...


def _link_subflows_and_callers(flows: list[Flow], ctx: ProjectContext) -> None:
    primary_by_file: dict[str, str] = {}
    flow_by_sym: dict[str, str] = {}
    for fl in flows:
        primary_by_file.setdefault(fl.file, fl.id)
        for node in fl.nodes:
            if node.target_symbol_id and node.kind in {"handler", "entrypoint"}:
                flow_by_sym.setdefault(node.target_symbol_id, fl.id)
    for fl in flows:
        for node in fl.nodes:
            if node.target_file and not node.sub_flow_id:
                node.sub_flow_id = primary_by_file.get(node.target_file)
    for sym in ctx.symbols.values():
        sym.called_by = [
            cb
            if cb.flow_id
            else CallerRef(
                cb.caller_id,
                cb.label,
                cb.file,
                cb.line,
                cb.kind,
                flow_by_sym.get(cb.caller_id) or primary_by_file.get(cb.file),
            )
            for cb in sym.called_by
        ]


def run_adapters(
    files: list[ParsedFile], ctx: ProjectContext, adapters: list[Adapter]
) -> list[Flow]:
    """Assign one owning adapter per file and link sub-flows and caller flow IDs."""
    ordered = sorted(adapters, key=lambda a: -a.priority)
    owners: dict[str, Adapter] = {}
    for pf in files:
        for adapter in ordered:
            if adapter.matches(pf):
                owners[pf.path] = adapter
                break
    af_files = [pf for pf in files if owners.get(pf.path) and owners[pf.path].name == "airflow"]
    other = [pf for pf in files if owners.get(pf.path) and owners[pf.path].name != "airflow"]
    flows = [fl for pf in af_files + other for fl in owners[pf.path].extract(pf, ctx)]
    flows.sort(key=lambda fl: (ADAPTER_ORDER.get(fl.adapter, 99), fl.file, fl.line, fl.id))
    _link_subflows_and_callers(flows, ctx)
    return flows
