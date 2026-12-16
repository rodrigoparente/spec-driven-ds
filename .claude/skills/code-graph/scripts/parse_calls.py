"""AST call-collector honoring function/lambda/class traversal boundaries."""

from __future__ import annotations

import ast

from model import CallRef


def unparse_node(node: ast.AST | None) -> str:
    """Safely unparse an AST node to source text."""
    try:
        return "" if node is None else ast.unparse(node)
    except Exception:
        return ""


def format_call_args(call: ast.Call) -> str:
    """Format positional and keyword arguments of an AST Call."""
    a = [unparse_node(x) for x in call.args]
    k = [
        f"**{unparse_node(kw.value)}" if kw.arg is None else f"{kw.arg}={unparse_node(kw.value)}"
        for kw in call.keywords
    ]
    return ", ".join(a + k)


class CallCollector:
    """Collect direct calls inside one body without crossing nested function boundaries."""

    def __init__(self, owner_id: str, file_path: str) -> None:
        self.owner_id, self.file_path = owner_id, file_path
        self.records: list[tuple[int, int, int, CallRef]] = []
        self.var_classes: dict[str, str] = {}
        self._preorder, self._seen = 0, set()

    def visit_block(self, stmts: list[ast.stmt], cond: str = "") -> None:
        for stmt in stmts:
            self._visit_stmt(stmt, cond)

    def _visit_if(self, stmt: ast.If, outer_cond: str) -> None:
        self._visit_expr(stmt.test, outer_cond, "")
        ct = unparse_node(stmt.test)
        self.visit_block(stmt.body, ct)
        if len(stmt.orelse) == 1 and isinstance(stmt.orelse[0], ast.If):
            self._visit_if(stmt.orelse[0], outer_cond)
        elif stmt.orelse:
            self.visit_block(stmt.orelse, f"not ({ct})" if ct else outer_cond)

    def _visit_stmt(self, stmt: ast.stmt, cond: str) -> None:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for e in [*stmt.decorator_list, *stmt.args.defaults, *stmt.args.kw_defaults]:
                if e is not None:
                    self._visit_expr(e, cond, "")
        elif isinstance(stmt, ast.ClassDef):
            for e in [*stmt.decorator_list, *stmt.bases, *(kw.value for kw in stmt.keywords)]:
                self._visit_expr(e, cond, "")
            self.visit_block(stmt.body, cond)
        elif isinstance(stmt, ast.If):
            self._visit_if(stmt, cond)
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            self._visit_assign(stmt, cond)
        else:
            self._visit_compound(stmt, cond)

    def _visit_assign(self, stmt: ast.Assign | ast.AnnAssign, cond: str) -> None:
        if stmt.value is None:
            return
        targets = [stmt.target] if isinstance(stmt, ast.AnnAssign) else stmt.targets
        if (
            len(targets) == 1
            and isinstance(targets[0], ast.Name)
            and isinstance(stmt.value, ast.Call)
        ):
            self.var_classes[targets[0].id] = unparse_node(stmt.value)
        self._visit_expr(stmt.value, cond, ", ".join(unparse_node(t) for t in targets))
        if isinstance(stmt, ast.Assign):
            for t in targets:
                self._visit_expr(t, cond, "")

    def _visit_compound(self, stmt: ast.stmt, cond: str) -> None:
        for ch in ast.iter_child_nodes(stmt):
            if isinstance(ch, ast.expr):
                self._visit_expr(ch, cond, "")
            elif isinstance(ch, ast.stmt):
                self._visit_stmt(ch, cond)
            elif isinstance(ch, (ast.excepthandler, ast.match_case)):
                if (g := getattr(ch, "type", getattr(ch, "guard", None))) is not None:
                    self._visit_expr(g, cond, "")
                self.visit_block(ch.body, cond)
            elif isinstance(ch, ast.withitem):
                self._visit_expr(ch.context_expr, cond, "")

    def _visit_lambda(self, node: ast.Lambda, cond: str, *, include_body: bool) -> None:
        for d in node.args.defaults + node.args.kw_defaults:
            if d is not None:
                self._visit_expr(d, cond, "")
        if include_body:
            self._visit_expr(node.body, cond, "")

    def _visit_expr(self, node: ast.AST, cond: str, assigned_to: str) -> None:
        if isinstance(node, ast.Lambda):
            self._visit_lambda(node, cond, include_body=False)
            return
        if isinstance(node, ast.Await) and isinstance(node.value, ast.Call):
            self._record_call(node.value, cond, assigned_to, is_await=True)
            return
        if isinstance(node, ast.Call):
            self._record_call(node, cond, assigned_to, is_await=False)
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.expr, ast.comprehension)):
                self._visit_expr(child, cond, "")

    def _push(
        self, callee: str, args: str, node: ast.AST, assign: str, cond: str, is_await: bool
    ) -> None:
        self._preorder += 1
        ln, col = node.lineno, node.col_offset
        self.records.append(
            (
                ln,
                col,
                self._preorder,
                CallRef(
                    callee, args, ln, col, self.owner_id, self.file_path, assign, cond, is_await
                ),
            )
        )

    def _record_call(self, call: ast.Call, cond: str, assigned_to: str, *, is_await: bool) -> None:
        args_txt = format_call_args(call)
        if id(call) not in self._seen:
            self._seen.add(id(call))
            self._push(unparse_node(call.func), args_txt, call, assigned_to, cond, is_await)
            if (
                isinstance(call.func, ast.Attribute)
                and call.func.attr == "pipe"
                and call.args
                and isinstance(a0 := call.args[0], (ast.Name, ast.Attribute))
            ):
                self._push(unparse_node(a0), args_txt, a0, "", cond, False)
        self._visit_expr(call.func, cond, "")
        for expr in [*call.args, *(kw.value for kw in call.keywords)]:
            if isinstance(expr, ast.Lambda):
                self._visit_lambda(expr, cond, include_body=True)
            else:
                self._visit_expr(expr, cond, "")

    def sorted_calls(self) -> list[CallRef]:
        seen: set[tuple[str, str, int, int, str]] = set()
        out: list[CallRef] = []
        for _, _, _, ref in sorted(self.records, key=lambda x: (x[0], x[1], x[2])):
            if (key := (ref.owner_id, ref.file, ref.line, ref.col, ref.callee)) not in seen:
                seen.add(key)
                out.append(ref)
        return out


def collect_expr_calls(expr: ast.expr, owner_id: str, file_path: str) -> list[CallRef]:
    """Collect calls inside a single expression (such as an inline lambda callback)."""
    col = CallCollector(owner_id, file_path)
    col._visit_expr(expr, "", "")
    return col.sorted_calls()
