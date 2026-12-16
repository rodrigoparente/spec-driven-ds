"""Airflow task topological sorting and 3-way callable/main-script linking."""

from __future__ import annotations

import ast
import heapq
import re
import shlex
from dataclasses import dataclass
from pathlib import PurePosixPath

from model import CallerRef, FlowEdge, FlowNode, ParsedFile, StepItem, Symbol
from parse_calls import collect_expr_calls
from resolve import ProjectContext, build_call_steps, resolve_callee

_PY_FILE_RE = re.compile(r"([A-Za-z0-9_./-]+\.py)")
_MOD_FLAG_RE = re.compile(r"(?:^|\s)-m\s+([A-Za-z_][A-Za-z0-9_.]*)")
_PRIORITY_SCRIPT_KEYS = frozenset(
    {
        "main",
        "application",
        "script",
        "python_file",
        "entrypoint",
        "file_path",
        "bash_command",
        "command",
        "cmds",
        "arguments",
    }
)


@dataclass
class TaskDef:
    """Discovered Airflow task before target linking."""

    key: str
    label: str
    line: int
    col: int
    dag_key: str
    var_name: str = ""
    operator: str = ""
    condition: str = ""
    call_node: ast.Call | None = None
    task_symbol_id: str | None = None
    args_text: str = ""


def topo_sort_tasks(
    tasks: list[TaskDef], edges: list[tuple[str, str]]
) -> tuple[list[TaskDef], list[FlowEdge]]:
    """Kahn topological sort with (line, col) min-heap; cycle leftovers appended in source order."""
    by_key = {t.key: t for t in tasks}
    adj: dict[str, set[str]] = {t.key: set() for t in tasks}
    indeg: dict[str, int] = {t.key: 0 for t in tasks}
    uniq = sorted({(u, v) for u, v in edges if u in by_key and v in by_key and u != v})
    for u, v in uniq:
        adj[u].add(v)
        indeg[v] += 1
    heap = [(t.line, t.col, t.key) for t in tasks if indeg[t.key] == 0]
    heapq.heapify(heap)
    ordered, placed = [], set()
    while heap:
        _, _, cur = heapq.heappop(heap)
        if cur in placed:
            continue
        placed.add(cur)
        ordered.append(by_key[cur])
        for nxt in sorted(adj[cur]):
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                heapq.heappush(heap, (by_key[nxt].line, by_key[nxt].col, nxt))
    ordered.extend(
        sorted((t for t in tasks if t.key not in placed), key=lambda t: (t.line, t.col, t.key))
    )
    pos = {t.key: i for i, t in enumerate(ordered)}
    return ordered, [FlowEdge(u, v, "cycle" if pos[u] >= pos[v] else "dependency") for u, v in uniq]


def _iter_strings(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.List, ast.Tuple)):
        return [s for elt in node.elts for s in _iter_strings(elt)]
    return []


def _match_py_token(token: str, dag_file: str, ctx: ProjectContext) -> str | None:
    norm = token.replace("\\", "/").lstrip("./")
    if norm in ctx.files_by_path:
        return norm
    rel_dag = str(PurePosixPath(dag_file).parent / norm)
    if rel_dag in ctx.files_by_path:
        return rel_dag
    hits = [p for p in ctx.files_by_path if p == norm or p.endswith("/" + norm)]
    return hits[0] if len(hits) == 1 else None


def _match_expr_script(expr: ast.AST, dag_file: str, ctx: ProjectContext) -> str | None:
    joined = " ".join(_iter_strings(expr))
    if not joined:
        return None
    for token in _PY_FILE_RE.findall(joined):
        if m := _match_py_token(token, dag_file, ctx):
            return m
    try:
        parts = shlex.split(joined)
    except ValueError:
        parts = joined.split()
    for i, tok in enumerate(parts):
        if tok == "-m" and i + 1 < len(parts) and parts[i + 1] in ctx.files_by_module:
            return ctx.files_by_module[parts[i + 1]].path
    m_mod = _MOD_FLAG_RE.search(joined)
    mod = m_mod.group(1) if m_mod else ""
    return ctx.files_by_module[mod].path if mod in ctx.files_by_module else None


def _resolve_script_target(call: ast.Call, dag_file: str, ctx: ProjectContext) -> str | None:
    prio = [kw.value for kw in call.keywords if kw.arg in _PRIORITY_SCRIPT_KEYS]
    rest = [*call.args, *(kw.value for kw in call.keywords if kw.arg not in _PRIORITY_SCRIPT_KEYS)]
    for expr in prio + rest:
        if m := _match_expr_script(expr, dag_file, ctx):
            return m
    for kw in call.keywords:
        if (
            kw.arg == "module"
            and isinstance(kw.value, ast.Constant)
            and str(kw.value.value) in ctx.files_by_module
        ):
            return ctx.files_by_module[str(kw.value.value)].path
    return None


def _add_task_caller(sym: Symbol, task: TaskDef, pf: ParsedFile, flow_id: str) -> None:
    sym.called_by.append(
        CallerRef(task.key, f"{pf.path}:{task.label}", pf.path, task.line, "task", flow_id)
    )
    sym.called_by.sort(key=lambda r: (r.file, r.line, r.caller_id))


def _unwrap_callable(node: ast.AST, pf: ParsedFile, ctx: ProjectContext) -> str | None:
    if isinstance(node, (ast.Name, ast.Attribute)):
        return resolve_callee(ast.unparse(node), pf.path, ctx)
    is_partial = isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Name) and node.func.id == "partial")
        or (isinstance(node.func, ast.Attribute) and node.func.attr == "partial")
    )
    if is_partial and node.args and isinstance(node.args[0], (ast.Name, ast.Attribute)):
        return resolve_callee(ast.unparse(node.args[0]), pf.path, ctx)
    return None


def _link_lambda_callable(
    lam: ast.Lambda, task: TaskDef, flow_id: str, pf: ParsedFile, ctx: ProjectContext
) -> tuple[str | None, list[StepItem]]:
    calls = collect_expr_calls(lam.body, task.key, pf.path)
    resolved: list[str] = []
    for c in calls:
        c.target_symbol_id = tid = resolve_callee(c.callee, pf.path, ctx)
        c.is_internal = tid is not None
        if tid and tid in ctx.symbols:
            resolved.append(tid)
            _add_task_caller(ctx.symbols[tid], task, pf, flow_id)
    if not resolved:
        return None, []
    uniq = set(resolved)
    tgt = next(iter(uniq)) if len(uniq) == 1 else None
    return tgt, build_call_steps(calls, ctx, ctx.max_depth, frozenset(), 1)


def task_to_flow_node(task: TaskDef, flow_id: str, pf: ParsedFile, ctx: ProjectContext) -> FlowNode:
    """Resolve task target via @task/python_callable (incl. partial/lambda), .py path, or python -m."""
    node = FlowNode(task.key, task.label, "task", pf.path, task.line, task.condition, task.operator)
    node.condition, node.args_text = task.condition, task.args_text
    sym_id, py_cb = task.task_symbol_id, None
    if not sym_id and task.call_node is not None:
        py_cb = next(
            (kw.value for kw in task.call_node.keywords if kw.arg == "python_callable"), None
        )
        sym_id = _unwrap_callable(py_cb, pf, ctx) if py_cb is not None else None
    if sym_id and sym_id in ctx.symbols:
        sym = ctx.symbols[sym_id]
        _add_task_caller(sym, task, pf, flow_id)
        node.target_symbol_id = sym_id
        node.steps = build_call_steps(sym.calls, ctx, ctx.max_depth, frozenset({sym_id}), 1)
        return node
    if isinstance(py_cb, ast.Lambda):
        tgt_id, steps = _link_lambda_callable(py_cb, task, flow_id, pf, ctx)
        if steps:
            node.target_symbol_id, node.steps = tgt_id, steps
            return node
    if task.call_node is not None and (tf := _resolve_script_target(task.call_node, pf.path, ctx)):
        ctx.referenced_script_files.add(tf)
        node.target_file = tf
    return node
