"""Airflow DAG adapter supporting classic operators, custom operators, and TaskFlow."""

from __future__ import annotations

import ast

from model import Flow, ParsedFile
from parse_calls import format_call_args, unparse_node
from resolve import ProjectContext, resolve_callee

from adapters.airflow_link import TaskDef, task_to_flow_node, topo_sort_tasks


def _tname(e: ast.AST | None) -> str:
    return e.id if isinstance(e, ast.Name) else (e.attr if isinstance(e, ast.Attribute) else "")


def _dec_name(dec: ast.expr) -> str:
    c = dec.func if isinstance(dec, ast.Call) else dec
    if isinstance(c, ast.Attribute):
        return "task" if (isinstance(c.value, ast.Name) and c.value.id == "task") else c.attr
    return c.id if isinstance(c, ast.Name) else ""


def _lit_str(n: ast.AST | None) -> str:
    return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else ""


def _kw(call: ast.Call, name: str) -> ast.AST | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def _dag_title(call: ast.Call, fallback: str) -> str:
    return (
        _lit_str(_kw(call, "dag_id")) or (_lit_str(call.args[0]) if call.args else "") or fallback
    )


class _AirflowExtractor:
    def __init__(self, parsed: ParsedFile, ctx: ProjectContext) -> None:
        self.parsed, self.ctx = parsed, ctx
        self.dags: dict[str, tuple[str, int, str]] = {}
        self.dag_by_var: dict[str, str] = {}
        self.tasks: dict[str, TaskDef] = {}
        self.task_by_var: dict[str, str] = {}
        self.task_fns: dict[str, str] = {}
        self.scoped_task_fns: dict[tuple[str | None, str], str] = {}
        for s in parsed.symbols:
            if any(_dec_name(d) == "task" for d in parsed.symbol_decorators.get(s.id, [])):
                self.scoped_task_fns[(s.parent_symbol_id, s.name)] = s.id
                if s.parent_symbol_id is None:
                    self.task_fns[s.name] = s.id
        self.var_assigns: dict[str, tuple[ast.Call, str, str]] = {}
        self.dag_sym_by_key: dict[str, str] = {}
        self.raw_edges: list[tuple[str, str]] = []

    def run(self) -> None:
        self._visit_block(self.parsed.tree.body, "", "")
        single = next(iter(self.dags)) if len(self.dags) == 1 else ""
        for t in self.tasks.values():
            if not t.dag_key:
                t.dag_key = single or f"dag:{self.parsed.path}:0:ungrouped"
                if not single:
                    self.dags.setdefault(t.dag_key, ("ungrouped", 0, ""))

    def _resolve_task_fn(self, expr: ast.expr, dag_key: str = "") -> str | None:
        name = _tname(expr)
        dag_sym = self.dag_sym_by_key.get(dag_key)
        if dag_sym and (dag_sym, name) in self.scoped_task_fns:
            return self.scoped_task_fns[(dag_sym, name)]
        if name in self.task_fns:
            return self.task_fns[name]
        sid = resolve_callee(
            unparse_node(expr), self.parsed.path, self.ctx, owner_symbol_id=dag_sym or ""
        )
        if (
            sid
            and sid in self.ctx.symbols
            and any(
                d == "task" or d.startswith("task(") or ".task" in d
                for d in self.ctx.symbols[sid].decorators
            )
        ):
            return sid
        return None

    def _add_dag(self, line: int, title: str, var: str = "", doc: str = "") -> str:
        key = f"dag:{self.parsed.path}:{line}:{title}"
        self.dags[key] = (title, line, doc.splitlines()[0] if doc else "")
        if var:
            self.dag_by_var[var] = key
        return key

    def _visit_block(self, stmts: list[ast.stmt], dag: str, cond: str) -> None:
        for s in stmts:
            if isinstance(s, ast.With):
                dkey = dag
                for it in s.items:
                    if isinstance(ce := it.context_expr, ast.Call) and _tname(ce.func) == "DAG":
                        vn = it.optional_vars.id if isinstance(it.optional_vars, ast.Name) else ""
                        dkey = self._add_dag(s.lineno, _dag_title(ce, vn or f"dag_{s.lineno}"), vn)
                self._visit_block(s.body, dkey, cond)
            elif isinstance(s, ast.If):
                self._visit_if(s, dag, cond)
            elif isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for d in s.decorator_list:
                    if _dec_name(d) == "dag":
                        ttl = _dag_title(d, s.name) if isinstance(d, ast.Call) else s.name
                        dkey = self._add_dag(s.lineno, ttl, doc=ast.get_docstring(s) or "")
                        self.dag_sym_by_key[dkey] = (
                            f"{self.parsed.path}:{s.lineno}:{self.parsed.module}.{s.name}"
                        )
                        self._visit_block(s.body, dkey, "")
                        break
            elif isinstance(s, (ast.Assign, ast.AnnAssign)):
                self._visit_assign(s, dag, cond)
            elif isinstance(s, ast.Expr):
                self._visit_expr(s.value, dag, cond)

    def _visit_if(self, s: ast.If, dag: str, cond: str) -> None:
        c = unparse_node(s.test)
        self._visit_block(s.body, dag, c)
        if len(s.orelse) == 1 and isinstance(s.orelse[0], ast.If):
            self._visit_if(s.orelse[0], dag, cond)
        elif s.orelse:
            self._visit_block(s.orelse, dag, f"not ({c})" if c else cond)

    def _visit_assign(self, s: ast.Assign | ast.AnnAssign, dag: str, cond: str) -> None:
        if s.value is None:
            return
        tgt = (
            s.target
            if isinstance(s, ast.AnnAssign)
            else (s.targets[0] if len(s.targets) == 1 else None)
        )
        if not isinstance(tgt, ast.Name):
            self._visit_expr(s.value, dag, cond)
            return
        vn, val = tgt.id, s.value
        if isinstance(val, ast.Call):
            if (callee := _tname(val.func)) == "DAG":
                self._add_dag(s.lineno, _dag_title(val, vn), vn)
                return
            self.var_assigns[vn] = (val, dag, cond)
            ts = None if callee.endswith("Operator") else self._resolve_task_fn(val.func, dag)
            if callee.endswith("Operator") or ts:
                self._link_args(val, self._reg_task(val, vn, dag, cond, ts))
        elif isinstance(val, ast.BinOp) and isinstance(val.op, (ast.RShift, ast.LShift)):
            self._wire(val, dag, cond)

    def _visit_expr(self, expr: ast.expr, dag: str, cond: str) -> None:
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.RShift, ast.LShift)):
            self._wire(expr, dag, cond)
        elif isinstance(expr, ast.Call) and _tname(expr.func) == "chain":
            gs = [self._operand(a, dag, cond) for a in expr.args]
            for left, right in zip(gs, gs[1:], strict=False):
                self.raw_edges.extend((u, v) for u in left for v in right)
        elif isinstance(expr, ast.Call) and (ts := self._resolve_task_fn(expr.func, dag)):
            self._link_args(expr, self._reg_task(expr, "", dag, cond, ts))

    def _link_args(self, call: ast.Call, dst: str) -> None:
        for e in [*call.args, *(k.value for k in call.keywords)]:
            for sub in ast.walk(e):
                if (
                    isinstance(sub, ast.Name)
                    and sub.id in self.task_by_var
                    and self.task_by_var[sub.id] != dst
                ):
                    self.raw_edges.append((self.task_by_var[sub.id], dst))

    def _reg_task(
        self, call: ast.Call, vn: str, dag: str, cond: str, tsym: str | None = None
    ) -> str:
        if vn and vn in self.task_by_var:
            return self.task_by_var[vn]
        op = _tname(call.func) or unparse_node(call.func)
        tid = _lit_str(_kw(call, "task_id")) or (
            _lit_str(call.args[0]) if call.args and op.endswith("Operator") else ""
        )
        dref = _kw(call, "dag")
        dkey = dag or (self.dag_by_var.get(dref.id, "") if isinstance(dref, ast.Name) else "")
        sid = tsym or self._resolve_task_fn(call.func, dkey)
        lbl = tid or (op if sid else (vn or f"{op}@{call.lineno}"))
        key = f"task:{self.parsed.path}:{call.lineno}:{call.col_offset}:{lbl}"
        targs = (
            key,
            lbl,
            call.lineno,
            call.col_offset,
            dkey,
            vn,
            "@task" if sid else op,
            cond,
            call,
            sid,
            format_call_args(call),
        )
        self.tasks[key] = TaskDef(*targs)
        if vn:
            self.task_by_var[vn] = key
        return key

    def _wire(self, expr: ast.expr, dag: str, cond: str) -> list[str]:
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.RShift, ast.LShift)):
            left, right = self._wire(expr.left, dag, cond), self._wire(expr.right, dag, cond)
            self.raw_edges.extend(
                ((u, v) for u in left for v in right)
                if isinstance(expr.op, ast.RShift)
                else ((u, v) for u in right for v in left)
            )
            return right
        return self._operand(expr, dag, cond)

    def _operand(self, expr: ast.expr, dag: str, cond: str) -> list[str]:
        if isinstance(expr, (ast.List, ast.Tuple)):
            return [t for e in expr.elts for t in self._operand(e, dag, cond)]
        if isinstance(expr, ast.Name):
            if expr.id in self.task_by_var:
                return [self.task_by_var[expr.id]]
            if expr.id in self.var_assigns:
                c, ad, ac = self.var_assigns[expr.id]
                return [self._reg_task(c, expr.id, ad or dag, ac or cond)]
            key = f"task:{self.parsed.path}:{expr.lineno}:{expr.col_offset}:{expr.id}"
            self.tasks[key] = TaskDef(
                key, expr.id, expr.lineno, expr.col_offset, dag, expr.id, condition=cond
            )
            self.task_by_var[expr.id] = key
            return [key]
        return [self._reg_task(expr, "", dag, cond)] if isinstance(expr, ast.Call) else []


class AirflowAdapter:
    """Adapter for Airflow DAGs (classic operators, custom operators, and TaskFlow)."""

    name, priority = "airflow", 40

    def matches(self, parsed: ParsedFile) -> bool:
        has_af = any(
            i.module == "airflow" or i.module.startswith("airflow.") for i in parsed.imports
        )
        has_wire = has_op = False
        for node in ast.walk(parsed.tree):
            if isinstance(node, ast.Call):
                if (t := _tname(node.func)) == "DAG":
                    return True
                has_op, has_wire = has_op or t.endswith("Operator"), has_wire or (t == "chain")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                decs = {_dec_name(d) for d in node.decorator_list}
                if "dag" in decs:
                    return True
                has_op = has_op or ("task" in decs)
            elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.RShift, ast.LShift)):
                has_wire = True
        return has_wire and (has_af or has_op)

    def extract(self, parsed: ParsedFile, ctx: ProjectContext) -> list[Flow]:
        ext = _AirflowExtractor(parsed, ctx)
        ext.run()
        flows: list[Flow] = []
        for dkey, (title, line, doc) in sorted(
            ext.dags.items(), key=lambda kv: (kv[1][1], kv[1][0])
        ):
            dtasks = [t for t in ext.tasks.values() if t.dag_key == dkey]
            tkeys = {t.key for t in dtasks}
            ordered, edges = topo_sort_tasks(
                dtasks, [(u, v) for u, v in ext.raw_edges if u in tkeys and v in tkeys]
            )
            fid = f"flow:airflow:{parsed.path}:{line}:{title}"
            nodes = [task_to_flow_node(t, fid, parsed, ctx) for t in ordered]
            flows.append(
                Flow(
                    fid,
                    title,
                    "dag",
                    self.name,
                    parsed.path,
                    line,
                    doc or parsed.docstring,
                    nodes,
                    edges,
                )
            )
        return flows
