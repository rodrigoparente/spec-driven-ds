"""Adapter for CLI and HTTP/WebSocket API decorated entrypoints."""

from __future__ import annotations

import ast

from model import Flow, FlowNode, ParsedFile, Symbol
from resolve import ProjectContext, build_call_steps

_CLI_NAMES = frozenset({"command", "callback"})
_API_NAMES = frozenset(
    {"get", "post", "put", "delete", "patch", "options", "head", "websocket", "route", "api_route"}
)
_EXCLUDED = frozenset({"task", "dag", "task_group"})


def _dec_terminal(dec: ast.expr) -> str:
    core = dec.func if isinstance(dec, ast.Call) else dec
    return (
        core.id
        if isinstance(core, ast.Name)
        else (core.attr if isinstance(core, ast.Attribute) else "")
    )


def _classify(parsed: ParsedFile, sym: Symbol) -> str:
    for dec in parsed.symbol_decorators.get(sym.id, []):
        name = _dec_terminal(dec)
        if name in _EXCLUDED:
            continue
        if name in _CLI_NAMES:
            return "cli"
        if name in _API_NAMES:
            return "api"
    return ""


class DecoratedAdapter:
    """Adapter emitting entrypoint flows for CLI and API decorated functions."""

    name, priority = "decorated", 20

    def matches(self, parsed: ParsedFile) -> bool:
        return any(_classify(parsed, s) for s in parsed.symbols)

    def extract(self, parsed: ParsedFile, ctx: ProjectContext) -> list[Flow]:
        flows: list[Flow] = []
        for sym in parsed.symbols:
            if not (kind := _classify(parsed, sym)):
                continue
            steps = build_call_steps(sym.calls, ctx, ctx.max_depth, frozenset({sym.id}), 1)
            node = FlowNode(
                f"handler:{sym.id}",
                sym.qualname,
                "handler",
                parsed.path,
                sym.line,
                kind.upper(),
                target_symbol_id=sym.id,
                docstring=sym.docstring,
                steps=steps,
            )
            flows.append(
                Flow(
                    f"flow:{kind}:{parsed.path}:{sym.line}:{sym.qualname}",
                    sym.qualname,
                    kind,
                    self.name,
                    parsed.path,
                    sym.line,
                    sym.docstring,
                    [node],
                    [],
                )
            )
        return flows
