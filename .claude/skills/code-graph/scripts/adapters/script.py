"""Adapter for `__main__` guards and top-level project-calling scripts."""

from __future__ import annotations

import ast

from model import Flow, FlowNode, ParsedFile, StepItem, Symbol
from resolve import ProjectContext, build_call_steps


def _is_main_guard(stmt: ast.stmt) -> bool:
    if not isinstance(stmt, ast.If) or not isinstance(stmt.test, ast.Compare):
        return False
    cmp = stmt.test
    if len(cmp.ops) != 1 or not isinstance(cmp.ops[0], ast.Eq) or len(cmp.comparators) != 1:
        return False
    a, b = cmp.left, cmp.comparators[0]
    pair = {
        (type(a), getattr(a, "id", getattr(a, "value", None))),
        (type(b), getattr(b, "id", getattr(b, "value", None))),
    }
    return pair == {(ast.Name, "__name__"), (ast.Constant, "__main__")}


def _unwrap_exit_await(expr: ast.expr) -> ast.Call | None:
    cur = expr.value if isinstance(expr, ast.Await) else expr
    if (
        isinstance(cur, ast.Call)
        and isinstance(cur.func, ast.Attribute)
        and isinstance(cur.func.value, ast.Name)
        and cur.func.value.id == "sys"
        and cur.func.attr == "exit"
        and len(cur.args) == 1
    ):
        inner = cur.args[0].value if isinstance(cur.args[0], ast.Await) else cur.args[0]
        return inner if isinstance(inner, ast.Call) else None
    return cur if isinstance(cur, ast.Call) else None


def _find_main_unwrap(
    parsed: ParsedFile, ctx: ProjectContext
) -> tuple[ast.If | None, Symbol | None]:
    guard = next((s for s in reversed(parsed.tree.body) if _is_main_guard(s)), None)
    if guard is None or not guard.body:
        return None, None
    last = guard.body[-1]
    expr = last.value if isinstance(last, (ast.Expr, ast.Return)) else None
    call = _unwrap_exit_await(expr) if expr is not None else None
    if call is None or not isinstance(call.func, ast.Name):
        return guard, None
    lid = ctx.file_local_symbols.get(parsed.path, {}).get(call.func.id)
    return guard, ctx.symbols.get(lid) if lid else None


def _make_flow(
    pf: ParsedFile, line: int, badge: str, steps: list[StepItem], sym: Symbol | None = None
) -> Flow:
    nid = f"entry:{sym.id}" if sym else f"entry:{pf.path}:{line}"
    lbl = sym.qualname if sym else pf.path
    doc = (sym.docstring if sym else "") or pf.docstring
    sid = sym.id if sym else None
    node = FlowNode(
        nid,
        lbl,
        "entrypoint",
        pf.path,
        line,
        badge,
        target_symbol_id=sid,
        docstring=doc,
        steps=steps,
    )
    fid = f"flow:script:{pf.path}:{line}:{sym.name}" if sym else f"flow:script:{pf.path}:{line}"
    title = f"{pf.path} — {sym.name}" if sym else pf.path
    return Flow(fid, title, "script", "script", pf.path, line, doc, [node], [])


class ScriptAdapter:
    """Adapter for executable Python scripts without creating library noise."""

    name, priority = "script", 10

    def matches(self, parsed: ParsedFile) -> bool:
        return parsed.kind == "python"

    def extract(self, parsed: ParsedFile, ctx: ProjectContext) -> list[Flow]:
        guard, sym = _find_main_unwrap(parsed, ctx)
        if sym is not None:
            steps = build_call_steps(sym.calls, ctx, ctx.max_depth, frozenset({sym.id}), 1)
            return [_make_flow(parsed, sym.line, "__main__", steps, sym)]
        if guard is not None:
            end = guard.end_lineno or guard.lineno
            gcalls = [c for c in parsed.module_calls if guard.lineno <= c.line <= end]
            return [
                _make_flow(
                    parsed, guard.lineno, "__main__", build_call_steps(gcalls, ctx, ctx.max_depth)
                )
            ]
        is_dag_tgt = parsed.path in ctx.referenced_script_files
        if is_dag_tgt and not parsed.module_calls:
            mid = ctx.file_local_symbols.get(parsed.path, {}).get("main")
            if mid and mid in ctx.symbols:
                ms = ctx.symbols[mid]
                steps = build_call_steps(ms.calls, ctx, ctx.max_depth, frozenset({ms.id}), 1)
                return [_make_flow(parsed, ms.line, "script", steps, ms)]
        if not (any(c.is_internal for c in parsed.module_calls) or parsed.explicit or is_dag_tgt):
            return []
        if not parsed.module_calls and not is_dag_tgt:
            return []
        return [
            _make_flow(
                parsed, 1, "top-level", build_call_steps(parsed.module_calls, ctx, ctx.max_depth)
            )
        ]
