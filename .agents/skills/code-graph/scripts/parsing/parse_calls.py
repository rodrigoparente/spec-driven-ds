"""Call-site collection honoring function / lambda / class traversal boundaries."""

from __future__ import annotations

import ast

from core.ast_utils import format_call_args, if_branches, unparse
from core.model import CallRef

_BINDABLE = (ast.Call, ast.Name, ast.Attribute, ast.Await)


class CallCollector:
    """Collect direct calls inside one body without entering nested function bodies.

    Decorators and default values of nested defs run in the enclosing scope and are
    collected; lambda bodies are collected only when passed inline as call arguments.
    """

    def __init__(self, owner_id: str, file_path: str, self_param: str = "") -> None:
        self.owner_id, self.file_path = owner_id, file_path
        self.self_param = self_param
        self.records: list[CallRef] = []
        self.var_classes: dict[str, ast.expr] = {}  # `x = Cls(...)` bindings
        self.var_types: dict[str, ast.expr] = {}
        self.cm_vars: set[str] = set()
        self.attr_types: dict[str, ast.expr] = {}
        self.attr_values: dict[str, ast.expr] = {}
        self._in_class = False

    def visit_block(self, stmts: list[ast.stmt], cond: str = "") -> None:
        for stmt in stmts:
            self._visit_stmt(stmt, cond)

    def visit_expr(self, node: ast.AST, cond: str = "", assigned_to: str = "") -> None:
        if isinstance(node, ast.Lambda):
            self._visit_lambda(node, cond, include_body=False)
        elif isinstance(node, ast.Await) and isinstance(node.value, ast.Call):
            self._record_call(node.value, cond, assigned_to, is_await=True)
        elif isinstance(node, ast.Call):
            self._record_call(node, cond, assigned_to, is_await=False)
        else:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.expr, ast.comprehension)):
                    self.visit_expr(child, cond)

    def sorted_calls(self) -> list[CallRef]:
        """Calls in source order (line, col, visit order), deduplicated per call site."""
        ordered = sorted(enumerate(self.records), key=lambda p: (p[1].line, p[1].col, p[0]))
        seen: set[tuple[int, int, str]] = set()
        out: list[CallRef] = []
        for _, ref in ordered:
            if (key := (ref.line, ref.col, ref.callee)) not in seen:
                seen.add(key)
                out.append(ref)
        return out

    def _visit_stmt(self, stmt: ast.stmt, cond: str) -> None:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for e in [*stmt.decorator_list, *stmt.args.defaults, *stmt.args.kw_defaults]:
                if e is not None:
                    self.visit_expr(e, cond)
        elif isinstance(stmt, ast.ClassDef):
            for e in [*stmt.decorator_list, *stmt.bases, *(kw.value for kw in stmt.keywords)]:
                self.visit_expr(e, cond)
            prev = self._in_class
            self._in_class = True
            self.visit_block(stmt.body, cond)
            self._in_class = prev
        elif isinstance(stmt, ast.If):
            for test, body, branch_cond in if_branches(stmt, cond):
                if test is not None:
                    self.visit_expr(test, cond)
                self.visit_block(body, branch_cond)
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            self._visit_assign(stmt, cond)
        else:
            self._visit_compound(stmt, cond)

    def _record_binding(
        self, target: ast.expr, value: ast.expr | None, annotation: ast.expr | None = None
    ) -> None:
        if self._in_class:
            return
        if isinstance(target, ast.Name):
            if annotation is not None:
                self.var_types[target.id] = annotation
            if isinstance(value, _BINDABLE):
                self.var_classes[target.id] = value
                self.cm_vars.discard(target.id)
        elif (
            self.self_param
            and isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == self.self_param
        ):
            if annotation is not None:
                self.attr_types[target.attr] = annotation
            if isinstance(value, _BINDABLE):
                self.attr_values[target.attr] = value

    def _visit_assign(self, stmt: ast.Assign | ast.AnnAssign, cond: str) -> None:
        targets = [stmt.target] if isinstance(stmt, ast.AnnAssign) else stmt.targets
        ann = stmt.annotation if isinstance(stmt, ast.AnnAssign) else None
        if len(targets) == 1:
            self._record_binding(targets[0], stmt.value, ann)
        if stmt.value is None:
            return
        self.visit_expr(stmt.value, cond, ", ".join(unparse(t) for t in targets))
        for t in targets:
            self.visit_expr(t, cond)

    def _visit_compound(self, stmt: ast.stmt, cond: str) -> None:
        for ch in ast.iter_child_nodes(stmt):
            if isinstance(ch, ast.expr):
                self.visit_expr(ch, cond)
            elif isinstance(ch, ast.stmt):
                self._visit_stmt(ch, cond)
            elif isinstance(ch, (ast.excepthandler, ast.match_case)):
                if (g := getattr(ch, "type", getattr(ch, "guard", None))) is not None:
                    self.visit_expr(g, cond)
                self.visit_block(ch.body, cond)
            elif isinstance(ch, ast.withitem):
                if (
                    not self._in_class
                    and isinstance(ch.optional_vars, ast.Name)
                    and isinstance(ch.context_expr, _BINDABLE)
                ):
                    self.var_types.pop(ch.optional_vars.id, None)
                    self.var_classes[ch.optional_vars.id] = ch.context_expr
                    self.cm_vars.add(ch.optional_vars.id)
                self.visit_expr(ch.context_expr, cond)

    def _visit_lambda(self, node: ast.Lambda, cond: str, *, include_body: bool) -> None:
        for d in [*node.args.defaults, *node.args.kw_defaults]:
            if d is not None:
                self.visit_expr(d, cond)
        if include_body:
            self.visit_expr(node.body, cond)

    def _push(
        self,
        callee: str,
        args: str,
        node: ast.expr,
        assign: str,
        cond: str,
        aw: bool,
        via: str = "",
    ) -> None:
        self.records.append(
            CallRef(
                callee,
                args,
                node.lineno,
                node.col_offset,
                self.owner_id,
                self.file_path,
                assign,
                cond,
                aw,
                via=via,
            )
        )

    def _record_call(self, call: ast.Call, cond: str, assigned_to: str, *, is_await: bool) -> None:
        callee_str = unparse(call.func)
        self._push(callee_str, format_call_args(call), call, assigned_to, cond, is_await)
        self.visit_expr(call.func, cond)
        for expr in [*call.args, *(kw.value for kw in call.keywords)]:
            if isinstance(expr, ast.Lambda):
                self._visit_lambda(expr, cond, include_body=True)
                continue
            if isinstance(expr, (ast.Name, ast.Attribute)):
                # `pool.submit(fn)`, `Thread(target=fn)`, `df.pipe(fn)`: `fn` runs later. Kept
                # only if it resolves to a project function (see `_resolve_all_calls`).
                self._push(unparse(expr), "", expr, "", cond, False, via=callee_str)
            self.visit_expr(expr, cond)


def collect_expr_calls(expr: ast.expr, owner_id: str, file_path: str) -> list[CallRef]:
    """Collect calls inside a single expression (e.g. an inline lambda callback)."""
    col = CallCollector(owner_id, file_path)
    col.visit_expr(expr)
    return col.sorted_calls()
