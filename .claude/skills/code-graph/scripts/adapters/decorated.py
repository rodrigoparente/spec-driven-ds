"""Decorated-entrypoint adapter: CLI commands and HTTP / WebSocket route handlers."""

from __future__ import annotations

from core.model import Flow, FlowNode, ParsedFile, Symbol
from core.resolve import ProjectContext, symbol_steps

_CLI_NAMES = frozenset({"command", "callback"})
_API_NAMES = frozenset(
    {"get", "post", "put", "delete", "patch", "options", "head", "websocket", "route", "api_route"}
)
_CLI_IMPORTS = frozenset({"click", "typer"})
_API_IMPORTS = frozenset({"fastapi", "flask", "starlette", "litestar", "sanic", "quart", "aiohttp"})


def _has_import(parsed: ParsedFile, prefixes: frozenset[str]) -> bool:
    return any(i.module.split(".", 1)[0] in prefixes for i in parsed.imports)


def _match(sym: Symbol, *, allow_cli: bool, allow_api: bool) -> tuple[str, str]:
    """(kind, decorator name) from the first matching decorator when the framework is imported."""
    for name in sym.decorators:
        if allow_cli and name in _CLI_NAMES:
            return "cli", name
        if allow_api and name in _API_NAMES:
            return "api", name
    return "", ""


class DecoratedAdapter:
    """One single-node flow per CLI / API handler."""

    name = "decorated"

    def matches(self, parsed: ParsedFile) -> bool:
        allow_cli = _has_import(parsed, _CLI_IMPORTS)
        allow_api = _has_import(parsed, _API_IMPORTS)
        if not (allow_cli or allow_api):
            return False
        return any(_match(s, allow_cli=allow_cli, allow_api=allow_api)[0] for s in parsed.symbols)

    def extract(self, parsed: ParsedFile, ctx: ProjectContext) -> list[Flow]:
        allow_cli = _has_import(parsed, _CLI_IMPORTS)
        allow_api = _has_import(parsed, _API_IMPORTS)
        flows: list[Flow] = []
        for sym in parsed.symbols:
            kind, deco = _match(sym, allow_cli=allow_cli, allow_api=allow_api)
            if not kind:
                continue
            node = FlowNode(
                f"handler:{sym.id}",
                sym.qualname,
                "handler",
                parsed.path,
                sym.line,
                deco.upper() if kind == "api" else "CLI",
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
