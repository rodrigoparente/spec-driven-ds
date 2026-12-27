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


_SINGLE_WRAPPERS = frozenset({"Optional", "Final", "ClassVar", "Required", "NotRequired"})
_FIRST_ARG_WRAPPERS = frozenset({"Annotated"})
_CM_FIRST_ARG_WRAPPERS = frozenset(
    {
        "Iterator",
        "Generator",
        "ContextManager",
        "AbstractContextManager",
        "AsyncIterator",
        "AsyncGenerator",
        "AsyncContextManager",
    }
)


def _is_none_expr(node: ast.AST) -> bool:
    return (isinstance(node, ast.Constant) and node.value is None) or (
        isinstance(node, ast.Name) and node.id == "None"
    )


def _union_branches(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return [*_union_branches(node.left), *_union_branches(node.right)]
    return [node]


def _unwrap_subscript(expr: ast.Subscript, *, unwrap_cm: bool, _depth: int) -> str:
    wrapper = terminal_name(expr.value)
    if wrapper in _SINGLE_WRAPPERS:
        return unwrap_annotation_name(expr.slice, unwrap_cm=unwrap_cm, _depth=_depth + 1)
    if wrapper in _FIRST_ARG_WRAPPERS or (unwrap_cm and wrapper in _CM_FIRST_ARG_WRAPPERS):
        first = (
            expr.slice.elts[0]
            if isinstance(expr.slice, ast.Tuple) and expr.slice.elts
            else expr.slice
        )
        return unwrap_annotation_name(first, unwrap_cm=False, _depth=_depth + 1)
    if wrapper == "Union":
        raw = list(expr.slice.elts) if isinstance(expr.slice, ast.Tuple) else [expr.slice]
        non_none = [b for item in raw for b in _union_branches(item) if not _is_none_expr(b)]
        if len(non_none) == 1:
            return unwrap_annotation_name(non_none[0], unwrap_cm=unwrap_cm, _depth=_depth + 1)
        return ""
    if isinstance(expr.value, (ast.Name, ast.Attribute)):
        return unparse(expr.value)
    return ""


def unwrap_annotation_name(
    expr: ast.AST | None, *, unwrap_cm: bool = False, _depth: int = 0
) -> str:
    """Unwrap a type annotation AST node to a dotted class name, or "" if ambiguous."""
    if expr is None or _depth > 8:
        return ""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        try:
            inner = ast.parse(expr.value, mode="eval").body
        except SyntaxError:
            return ""
        return unwrap_annotation_name(inner, unwrap_cm=unwrap_cm, _depth=_depth + 1)
    if isinstance(expr, (ast.Name, ast.Attribute)):
        return unparse(expr)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.BitOr):
        non_none = [b for b in _union_branches(expr) if not _is_none_expr(b)]
        if len(non_none) == 1:
            return unwrap_annotation_name(non_none[0], unwrap_cm=unwrap_cm, _depth=_depth + 1)
        return ""
    if isinstance(expr, ast.Subscript):
        return _unwrap_subscript(expr, unwrap_cm=unwrap_cm, _depth=_depth)
    return ""


def iter_compound_children(stmt: ast.stmt) -> Iterator[ast.stmt]:
    """Yield direct child statements of a compound statement (including handlers/cases)."""
    for ch in ast.iter_child_nodes(stmt):
        if isinstance(ch, ast.stmt):
            yield ch
        elif isinstance(ch, (ast.excepthandler, ast.match_case)):
            yield from ch.body


def _and_cond(a: str, b: str) -> str:
    if a and b:
        return f"({a}) and ({b})"
    return a or b


def if_branches(
    stmt: ast.If, outer: str, negated: tuple[str, ...] = ()
) -> Iterator[tuple[ast.expr | None, list[ast.stmt], str]]:
    """Yield `(test, body, condition)` for each branch of an if/elif/else chain.

    `test` is None for the final `else`. Conditions preserve `outer` and negate prior branches.
    """
    test = unparse(stmt.test)
    pos_parts = [*negated, test] if test else list(negated)
    cond = outer
    for part in pos_parts:
        cond = _and_cond(cond, part)
    yield stmt.test, stmt.body, cond
    next_neg = (*negated, f"not ({test})") if test else negated
    if len(stmt.orelse) == 1 and isinstance(stmt.orelse[0], ast.If):
        yield from if_branches(stmt.orelse[0], outer, next_neg)
    elif stmt.orelse:
        else_cond = outer
        for part in next_neg:
            else_cond = _and_cond(else_cond, part)
        yield None, stmt.orelse, else_cond
