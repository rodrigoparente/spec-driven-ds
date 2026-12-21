"""Script adapter: `__main__` guards and top-level scripts that call project code."""

from __future__ import annotations

import ast

from core.model import Flow, FlowNode, ParsedFile, StepItem, Symbol
from core.resolve import ProjectContext, build_call_steps, symbol_steps


def _is_main_guard(stmt: ast.stmt) -> bool:
    """`if __name__ == "__main__":` (either operand order)."""
    if not isinstance(stmt, ast.If) or not isinstance(cmp := stmt.test, ast.Compare):
        return False
    if len(cmp.ops) != 1 or not isinstance(cmp.ops[0], ast.Eq) or len(cmp.comparators) != 1:
        return False
    sides = {
        (type(n), getattr(n, "id", getattr(n, "value", None)))
        for n in (cmp.left, cmp.comparators[0])
    }
    return sides == {(ast.Name, "__name__"), (ast.Constant, "__main__")}


def _unwrap_call(expr: ast.expr) -> ast.Call | None:
    """`main()`, `await main()`, `sys.exit(main())`, `asyncio.run(main())` -> `main()`."""
    cur = expr.value if isinstance(expr, ast.Await) else expr
    if not isinstance(cur, ast.Call):
        return None
    f = cur.func
    is_wrapper = (
        isinstance(f, ast.Attribute)
        and isinstance(f.value, ast.Name)
        and (f.value.id, f.attr) in {("sys", "exit"), ("asyncio", "run")}
        and len(cur.args) == 1
    )
    if not is_wrapper:
        return cur
    inner = cur.args[0].value if isinstance(cur.args[0], ast.Await) else cur.args[0]
    return inner if isinstance(inner, ast.Call) else None


def _main_guard(parsed: ParsedFile, ctx: ProjectContext) -> tuple[ast.If | None, Symbol | None]:
    """The last `__main__` guard and the local function its final statement delegates to."""
    guard = next((s for s in reversed(parsed.tree.body) if _is_main_guard(s)), None)
    if not isinstance(guard, ast.If) or not guard.body:
        return None, None
    last = guard.body[-1]
    if isinstance(last, ast.Expr):
        call = _unwrap_call(last.value)
    elif (
        isinstance(last, ast.Raise)
        and isinstance(last.exc, ast.Call)
        and isinstance(last.exc.func, ast.Name)
        and last.exc.func.id == "SystemExit"
        and len(last.exc.args) == 1
    ):
        call = _unwrap_call(last.exc.args[0])
    else:
        call = None
    if call is None or not isinstance(call.func, ast.Name):
        return guard, None
    sid = ctx.file_local_symbols.get(parsed.path, {}).get(call.func.id)
    return guard, ctx.symbols.get(sid) if sid else None


def _make_flow(
    pf: ParsedFile, line: int, badge: str, steps: list[StepItem], sym: Symbol | None = None
) -> Flow:
    doc = (sym.docstring if sym else "") or pf.docstring
    node = FlowNode(
        f"entry:{sym.id}" if sym else f"entry:{pf.path}:{line}",
        sym.qualname if sym else pf.path,
        "entrypoint",
        pf.path,
        line,
        badge,
        target_symbol_id=sym.id if sym else None,
        docstring=doc,
        steps=steps,
    )
    suffix = f":{sym.name}" if sym else ""
    title = f"{pf.path} — {sym.name}" if sym else pf.path
    return Flow(
        f"flow:script:{pf.path}:{line}{suffix}",
        title,
        "script",
        "script",
        pf.path,
        line,
        doc,
        [node],
    )


class ScriptAdapter:
    """Executable plain-Python files; pure library modules produce no flow."""

    name = "script"

    def matches(self, parsed: ParsedFile) -> bool:
        return parsed.kind == "python"

    def extract(self, parsed: ParsedFile, ctx: ProjectContext) -> list[Flow]:
        guard, sym = _main_guard(parsed, ctx)
        if sym is not None:
            return [_make_flow(parsed, sym.line, "__main__", symbol_steps(sym, ctx), sym)]
        if guard is not None:
            end = guard.end_lineno or guard.lineno
            calls = [c for c in parsed.module_calls if guard.lineno <= c.line <= end]
            return [_make_flow(parsed, guard.lineno, "__main__", build_call_steps(calls, ctx))]

        calls = parsed.module_calls
        if parsed.path in ctx.referenced_script_files:  # run by an Airflow task
            main_id = ctx.file_local_symbols.get(parsed.path, {}).get("main")
            if not calls and main_id in ctx.symbols:
                main = ctx.symbols[main_id]
                return [_make_flow(parsed, main.line, "script", symbol_steps(main, ctx), main)]
        elif not calls or not (parsed.explicit or any(c.is_internal for c in calls)):
            return []
        return [_make_flow(parsed, 1, "top-level", build_call_steps(calls, ctx))]
