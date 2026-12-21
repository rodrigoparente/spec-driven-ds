"""Flow adapters: each parsed file is owned by the first adapter that matches it.

Adapters run in list order, which is also the display order of their flows. Airflow
must run first: it records DAG-referenced scripts that the script adapter promotes.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Protocol

from core.model import Flow, ParsedFile
from core.resolve import ProjectContext, sort_callers

from adapters.airflow import AirflowAdapter
from adapters.decorated import DecoratedAdapter
from adapters.notebook import NotebookAdapter
from adapters.script import ScriptAdapter


class Adapter(Protocol):
    name: str

    def matches(self, parsed: ParsedFile) -> bool: ...
    def extract(self, parsed: ParsedFile, ctx: ProjectContext) -> list[Flow]: ...


DEFAULT_ADAPTERS: list[Adapter] = [
    AirflowAdapter(),
    NotebookAdapter(),
    DecoratedAdapter(),
    ScriptAdapter(),
]


def _link_flows(flows: list[Flow], ctx: ProjectContext) -> None:
    """Point file-targeting nodes at that file's flow and tag callers with their flow."""
    primary_by_file: dict[str, str] = {}
    flow_by_symbol: dict[str, str] = {}
    for fl in flows:
        primary_by_file.setdefault(fl.file, fl.id)
        for node in fl.nodes:
            if node.target_symbol_id and node.kind in {"handler", "entrypoint"}:
                flow_by_symbol.setdefault(node.target_symbol_id, fl.id)
    for fl in flows:
        for node in fl.nodes:
            if node.target_file and not node.sub_flow_id:
                node.sub_flow_id = primary_by_file.get(node.target_file)
    for sym in ctx.symbols.values():
        sym.called_by = sort_callers(
            cb
            if cb.flow_id
            else replace(
                cb, flow_id=flow_by_symbol.get(cb.caller_id) or primary_by_file.get(cb.file)
            )
            for cb in sym.called_by
        )


def run_adapters(
    files: list[ParsedFile], ctx: ProjectContext, adapters: list[Adapter] = DEFAULT_ADAPTERS
) -> list[Flow]:
    """Extract flows for every file, ordered by (adapter, file, line, id), then link them."""
    flows: list[Flow] = []
    remaining = list(files)
    for adapter in adapters:
        owned: list[ParsedFile] = []
        rest: list[ParsedFile] = []
        for pf in remaining:
            (owned if adapter.matches(pf) else rest).append(pf)
        remaining = rest
        flows.extend(fl for pf in owned for fl in adapter.extract(pf, ctx))
    rank = {a.name: i for i, a in enumerate(adapters)}
    flows.sort(key=lambda fl: (rank.get(fl.adapter, len(rank)), fl.file, fl.line, fl.id))
    _link_flows(flows, ctx)
    return flows
