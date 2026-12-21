"""Airflow DAG adapter: classic operators, custom operators, and TaskFlow `@task`s."""

from __future__ import annotations

import ast

from core.ast_utils import (
    decorator_name,
    first_paragraph,
    if_branches,
    iter_compound_children,
    kwarg,
    literal_str,
    terminal_name,
    unparse,
)
from core.model import Flow, ParsedFile
from core.resolve import ProjectContext, resolve_callee

from adapters.airflow_link import TaskDef, task_to_flow_node, topo_sort_tasks

Ends = tuple[list[str], list[str]]  # (entry, exit) task keys of a wired expression


def _is_shift(node: ast.AST) -> bool:
    return isinstance(node, ast.BinOp) and isinstance(node.op, (ast.RShift, ast.LShift))


def _dag_title(call: ast.Call, fallback: str) -> str:
    first_arg = literal_str(call.args[0]) if call.args else ""
    return literal_str(kwarg(call, "dag_id")) or first_arg or fallback


class _AirflowExtractor:
    """Walk one DAG file, collecting DAGs, tasks, and raw `>>` / `chain` / data edges."""

    def __init__(self, parsed: ParsedFile, ctx: ProjectContext) -> None:
        self.parsed, self.ctx = parsed, ctx
        self.dags: dict[str, tuple[str, int, str]] = {}  # key -> (title, line, doc)
        self.dag_by_var: dict[str, str] = {}
        self.dag_symbol: dict[str, str] = {}  # @dag key -> its function symbol id
        self.tasks: dict[str, TaskDef] = {}
        self.task_by_var: dict[str, str] = {}
        self.pending_calls: dict[str, tuple[ast.Call, str, str]] = {}  # var -> (call, dag, cond)
        self.raw_edges: list[tuple[str, str]] = []
        self.group = ""  # current TaskGroup path
        self.group_by_var: dict[str, str] = {}
        self.task_fns: dict[tuple[str | None, str], str] = {
            (s.parent_symbol_id, s.name): s.id for s in parsed.symbols if "task" in s.decorators
        }

    def run(self) -> None:
        self._visit_block(self.parsed.tree.body, "", "")
        single = next(iter(self.dags)) if len(self.dags) == 1 else ""
        for t in self.tasks.values():
            if not t.dag_key:
                t.dag_key = single or f"dag:{self.parsed.path}:0:ungrouped"
                if not single:
                    self.dags.setdefault(t.dag_key, ("ungrouped", 0, ""))

    # -- discovery -------------------------------------------------------------------

    def _add_dag(self, line: int, title: str, var: str = "", doc: str = "") -> str:
        key = f"dag:{self.parsed.path}:{line}:{title}"
        self.dags[key] = (title, line, first_paragraph(doc))
        if var:
            self.dag_by_var[var] = key
        return key

    def _visit_block(self, stmts: list[ast.stmt], dag: str, cond: str) -> None:
        for s in stmts:
            if isinstance(s, ast.With):
                self._visit_with(s, dag, cond)
            elif isinstance(s, ast.If):
                for _, body, branch_cond in if_branches(s, cond):
                    self._visit_block(body, dag, branch_cond)
            elif isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._visit_dag_function(s)
            elif isinstance(s, (ast.Assign, ast.AnnAssign)):
                self._visit_assign(s, dag, cond)
            elif isinstance(s, ast.Expr):
                self._visit_expr(s.value, dag, cond)
            elif nested := list(iter_compound_children(s)):
                self._visit_block(nested, dag, cond)

    def _visit_with(self, s: ast.With, dag: str, cond: str) -> None:
        outer = self.group
        for item in s.items:
            ce = item.context_expr
            var = item.optional_vars.id if isinstance(item.optional_vars, ast.Name) else ""
            if isinstance(ce, ast.Call) and terminal_name(ce.func) == "DAG":
                dag = self._add_dag(s.lineno, _dag_title(ce, var or f"dag_{s.lineno}"), var)
            elif isinstance(ce, ast.Call) and terminal_name(ce.func) == "TaskGroup":
                gid = literal_str(kwarg(ce, "group_id")) or literal_str(
                    ce.args[0] if ce.args else None
                )
                self.group = f"{self.group} / {gid}" if self.group and gid else gid or self.group
                if var:
                    self.group_by_var[var] = self.group
        self._visit_block(s.body, dag, cond)
        self.group = outer

    def _visit_dag_function(self, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        dec = next((d for d in fn.decorator_list if decorator_name(d) == "dag"), None)
        if dec is None:
            return
        title = _dag_title(dec, fn.name) if isinstance(dec, ast.Call) else fn.name
        key = self._add_dag(fn.lineno, title, doc=ast.get_docstring(fn) or "")
        sym_id = next(
            (s.id for s in self.parsed.symbols if s.line == fn.lineno and s.name == fn.name),
            f"{self.parsed.path}:{fn.lineno}:{self.parsed.module}.{fn.name}",
        )
        self.dag_symbol[key] = sym_id
        self._visit_block(fn.body, key, "")

    def _visit_assign(self, s: ast.Assign | ast.AnnAssign, dag: str, cond: str) -> None:
        if s.value is None:
            return
        target = (
            s.target
            if isinstance(s, ast.AnnAssign)
            else (s.targets[0] if len(s.targets) == 1 else None)
        )
        if not isinstance(target, ast.Name):
            self._visit_expr(s.value, dag, cond)
            return
        var, value = target.id, s.value
        if isinstance(value, ast.Call):
            callee = terminal_name(value.func)
            if callee == "DAG":
                self._add_dag(s.lineno, _dag_title(value, var), var)
                return
            self.pending_calls[var] = (value, dag, cond)
            is_op = callee.endswith("Operator")
            task_sym = None if is_op else self._resolve_task_fn(value.func, dag)
            if is_op or task_sym:
                self._link_data_args(value, self._register(value, var, dag, cond, task_sym))
        elif _is_shift(value):
            self._wire(value, dag, cond)

    def _visit_expr(self, expr: ast.expr, dag: str, cond: str) -> None:
        if _is_shift(expr):
            self._wire(expr, dag, cond)
        elif isinstance(expr, ast.Call) and terminal_name(expr.func) == "chain":
            groups = [self._operand(a, dag, cond) for a in expr.args]
            for left, right in zip(groups, groups[1:], strict=False):
                self.raw_edges.extend((u, v) for u in left[1] for v in right[0])
        elif isinstance(expr, ast.Call) and (task_sym := self._resolve_task_fn(expr.func, dag)):
            self._link_data_args(expr, self._register(expr, "", dag, cond, task_sym))

    # -- tasks & edges ---------------------------------------------------------------

    def _resolve_task_fn(self, expr: ast.expr, dag_key: str = "") -> str | None:
        """Symbol id of a `@task` function called as `expr`, preferring the @dag scope."""
        dag_sym = self.dag_symbol.get(dag_key)
        if isinstance(expr, ast.Name):
            if dag_sym and (dag_sym, expr.id) in self.task_fns:
                return self.task_fns[(dag_sym, expr.id)]
            if (None, expr.id) in self.task_fns:
                return self.task_fns[(None, expr.id)]
        sid = resolve_callee(
            unparse(expr), self.parsed.path, self.ctx, self.ctx.symbols.get(dag_sym or "")
        )
        if sid and sid in self.ctx.symbols and "task" in self.ctx.symbols[sid].decorators:
            return sid
        return None

    def _register(
        self, call: ast.Call, var: str, dag: str, cond: str, task_sym: str | None = None
    ) -> str:
        op = terminal_name(call.func) or unparse(call.func)
        task_id = literal_str(kwarg(call, "task_id")) or (
            literal_str(call.args[0]) if call.args and op.endswith("Operator") else ""
        )
        dag_ref = kwarg(call, "dag")
        dag_key = dag or (
            self.dag_by_var.get(dag_ref.id, "") if isinstance(dag_ref, ast.Name) else ""
        )
        sid = task_sym or self._resolve_task_fn(call.func, dag_key)
        label = task_id or (op if sid else (var or f"{op}@{call.lineno}"))
        key = f"task:{self.parsed.path}:{call.lineno}:{call.col_offset}:{label}"
        self.tasks[key] = TaskDef(
            key=key,
            label=label,
            line=call.lineno,
            col=call.col_offset,
            dag_key=dag_key,
            operator="@task" if sid else op,
            condition=cond,
            call_node=call,
            task_symbol_id=sid,
            group=self.group,
        )
        if var:
            self.task_by_var[var] = key
        return key

    def _link_data_args(self, call: ast.Call, dst: str) -> None:
        """TaskFlow data edges: a task variable passed as an argument feeds `dst`."""
        for e in [*call.args, *(k.value for k in call.keywords)]:
            for sub in ast.walk(e):
                if isinstance(sub, ast.Name) and self.task_by_var.get(sub.id, dst) != dst:
                    self.raw_edges.append((self.task_by_var[sub.id], dst))

    def _wire(self, expr: ast.expr, dag: str, cond: str) -> Ends:
        """Record `a >> b` / `a << b` edges; returns the expression's (entry, exit) task keys."""
        if not (isinstance(expr, ast.BinOp) and _is_shift(expr)):
            return self._operand(expr, dag, cond)
        left, right = self._wire(expr.left, dag, cond), self._wire(expr.right, dag, cond)
        fwd = isinstance(expr.op, ast.RShift)
        src, dst = (left[1], right[0]) if fwd else (right[1], left[0])
        self.raw_edges.extend((u, v) for u in src for v in dst)
        return (left[0], right[1]) if fwd else (right[0], left[1])

    def _group_ends(self, group: str) -> Ends:
        """Tasks of a TaskGroup with no in-group predecessor (entry) / successor (exit)."""
        g = group + " / "
        keys = [k for k, t in self.tasks.items() if (t.group + " / ").startswith(g)]
        key_set = set(keys)
        inner = [(u, v) for u, v in self.raw_edges if u in key_set and v in key_set]
        has_in, has_out = {v for _, v in inner}, {u for u, _ in inner}
        return [k for k in keys if k not in has_in], [k for k in keys if k not in has_out]

    def _operand(self, expr: ast.expr, dag: str, cond: str) -> Ends:
        if isinstance(expr, (ast.List, ast.Tuple)):
            parts = [self._operand(e, dag, cond) for e in expr.elts]
            return [k for p in parts for k in p[0]], [k for p in parts for k in p[1]]
        if isinstance(expr, ast.Call):
            key = [self._register(expr, "", dag, cond)]
            return key, key
        if not isinstance(expr, ast.Name):
            return [], []
        if expr.id in self.group_by_var:
            return self._group_ends(self.group_by_var[expr.id])
        if expr.id in self.task_by_var:
            key = [self.task_by_var[expr.id]]
        elif expr.id in self.pending_calls:  # custom operator assigned earlier, e.g. `t = MyJob()`
            call, a_dag, a_cond = self.pending_calls[expr.id]
            key = [self._register(call, expr.id, a_dag or dag, a_cond or cond)]
        else:
            k = f"task:{self.parsed.path}:{expr.lineno}:{expr.col_offset}:{expr.id}"
            pos = (expr.lineno, expr.col_offset)
            self.tasks[k] = TaskDef(k, expr.id, *pos, dag, condition=cond, group=self.group)
            self.task_by_var[expr.id], key = k, [k]
        return key, key


class AirflowAdapter:
    """Emit one `dag` flow per DAG with topologically ordered, linked task nodes."""

    name = "airflow"

    def matches(self, parsed: ParsedFile) -> bool:
        has_airflow = any(
            i.module == "airflow" or i.module.startswith("airflow.") for i in parsed.imports
        )
        has_wire = has_op = False
        for node in ast.walk(parsed.tree):
            if isinstance(node, ast.Call):
                if (name := terminal_name(node.func)) == "DAG":
                    return True
                has_op = has_op or name.endswith("Operator")
                has_wire = has_wire or name == "chain"
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                decs = {decorator_name(d) for d in node.decorator_list}
                if "dag" in decs:
                    return True
                has_op = has_op or "task" in decs
            elif _is_shift(node):
                has_wire = True
        return has_wire and (has_airflow or has_op)

    def extract(self, parsed: ParsedFile, ctx: ProjectContext) -> list[Flow]:
        ext = _AirflowExtractor(parsed, ctx)
        ext.run()
        flows: list[Flow] = []
        for dag_key, (title, line, doc) in sorted(
            ext.dags.items(), key=lambda kv: (kv[1][1], kv[1][0])
        ):
            tasks = [t for t in ext.tasks.values() if t.dag_key == dag_key]
            keys = {t.key for t in tasks}
            ordered, edges = topo_sort_tasks(
                tasks, [(u, v) for u, v in ext.raw_edges if u in keys and v in keys]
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
