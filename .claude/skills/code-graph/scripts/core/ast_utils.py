"""Small, dependency-free AST helpers shared by parsing and adapters."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator


def unparse(node: ast.AST | None) -> str:
    """Unparse an AST node to source text ("" for None or unparsable nodes)."""
    try:
        return "" if node is None else ast.unparse(node)
    except Exception:
        return ""


def format_call_args(call: ast.Call) -> str:
    """Render the positional and keyword arguments of a call as source text."""
    args = [unparse(a) for a in call.args]
    kws = [
        f"**{unparse(kw.value)}" if kw.arg is None else f"{kw.arg}={unparse(kw.value)}"
        for kw in call.keywords
    ]
    return ", ".join(args + kws)


def terminal_name(expr: ast.AST | None) -> str:
    """Return `x` for `x` / `a.b.x`, otherwise ""."""
    if isinstance(expr, ast.Name):
        return expr.id
    return expr.attr if isinstance(expr, ast.Attribute) else ""


def decorator_name(dec: ast.expr) -> str:
    """Terminal decorator name; Airflow `@task.<flavor>(...)` normalizes to "task"."""
    core = dec.func if isinstance(dec, ast.Call) else dec
    if (
        isinstance(core, ast.Attribute)
        and isinstance(core.value, ast.Name)
        and core.value.id == "task"
    ):
        return "task"
    return terminal_name(core)


def literal_str(node: ast.AST | None) -> str:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def kwarg(call: ast.Call, name: str) -> ast.expr | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def first_paragraph(doc: str | None) -> str:
    """Collapse the first non-empty paragraph of a docstring onto one line."""
    for block in re.split(r"\n\s*\n", (doc or "").strip()):
        if cleaned := " ".join(block.split()):
            return cleaned
    return ""


def if_branches(stmt: ast.If, outer: str) -> Iterator[tuple[ast.expr | None, list[ast.stmt], str]]:
    """Yield `(test, body, condition)` for each branch of an if/elif/else chain.

    `test` is None for the final `else`. Branch tests themselves run under `outer`.
    """
    test = unparse(stmt.test)
    yield stmt.test, stmt.body, test
    if len(stmt.orelse) == 1 and isinstance(stmt.orelse[0], ast.If):
        yield from if_branches(stmt.orelse[0], outer)
    elif stmt.orelse:
        yield None, stmt.orelse, f"not ({test})" if test else outer
