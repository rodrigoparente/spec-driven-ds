"""Decorated-entrypoint adapter: CLI commands and HTTP / WebSocket route handlers."""

from __future__ import annotations

from core.model import Flow, FlowNode, ParsedFile, Symbol
from core.resolve import ProjectContext, symbol_steps

_CLI_NAMES = frozenset({"command", "callback"})
_API_NAMES = frozenset(
    {"get", "post", "put", "delete", "patch", "options", "head", "websocket", "route", "api_route"}
)


def _kind(sym: Symbol) -> str:
    """'cli' / 'api' from the first matching decorator name (Airflow `@task` never matches)."""
    for name in sym.decorators:
        if name in _CLI_NAMES:
            return "cli"
        if name in _API_NAMES:
            return "api"
    return ""


class DecoratedAdapter:
    """One single-node flow per CLI / API handler."""

    name = "decorated"

    def matches(self, parsed: ParsedFile) -> bool:
        return any(_kind(s) for s in parsed.symbols)

    def extract(self, parsed: ParsedFile, ctx: ProjectContext) -> list[Flow]:
        flows: list[Flow] = []
        for sym in parsed.symbols:
            if not (kind := _kind(sym)):
                continue
            node = FlowNode(
                f"handler:{sym.id}",
                sym.qualname,
                "handler",
                parsed.path,
                sym.line,
                kind.upper(),
                target_symbol_id=sym.id,
                docstring=sym.docstring,
                steps=symbol_steps(sym, ctx),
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
                )
            )
        return flows
