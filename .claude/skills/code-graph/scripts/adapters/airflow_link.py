"""Airflow task ordering and target linking (`@task` / `python_callable` / script path)."""

from __future__ import annotations

import ast
import heapq
import re
import shlex
from dataclasses import dataclass
from pathlib import PurePosixPath

from core.ast_utils import kwarg, literal_str, terminal_name, unparse
from core.model import CallerRef, FlowEdge, FlowNode, ParsedFile, StepItem, Symbol
from core.resolve import (
    ProjectContext,
    _resolve_mod_candidates,
    build_call_steps,
    class_method,
    is_init_file,
    resolve_callee,
    symbol_steps,
)
from parsing.parse_calls import collect_expr_calls

_PY_FILE_RE = re.compile(r"([A-Za-z0-9_./-]+\.py)")
_PATH_CALLS = frozenset({"join", "Path", "PurePath", "PurePosixPath"})
# Operator kwargs most likely to name the script a task runs; checked before the rest.
_SCRIPT_KEYS = frozenset(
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
    """An Airflow task discovered in a DAG file, before target linking."""

    key: str
    label: str
    line: int
    col: int
    dag_key: str
    operator: str = ""
    condition: str = ""
    call_node: ast.Call | None = None
    task_symbol_id: str | None = None
    group: str = ""


def topo_sort_tasks(
    tasks: list[TaskDef], edges: list[tuple[str, str]]
) -> tuple[list[TaskDef], list[FlowEdge]]:
    """Kahn sort with a (line, col) min-heap; tasks left in cycles follow in source order."""
    by_key = {t.key: t for t in tasks}
    adj: dict[str, set[str]] = {t.key: set() for t in tasks}
    indeg = dict.fromkeys(by_key, 0)
    uniq = sorted({(u, v) for u, v in edges if u in by_key and v in by_key and u != v})
    for u, v in uniq:
        adj[u].add(v)
        indeg[v] += 1
    heap = [(t.line, t.col, t.key) for t in tasks if indeg[t.key] == 0]
    heapq.heapify(heap)
    ordered: list[TaskDef] = []
    placed: set[str] = set()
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


def _call_strings(node: ast.Call) -> list[str]:
    recv = _strings(node.func.value) if isinstance(node.func, ast.Attribute) else []
    args = [s for a in node.args for s in _strings(a)]
    kws = [s for kw in node.keywords for s in _strings(kw.value)]
    if len(args) >= 2 and terminal_name(node.func) in _PATH_CALLS and not recv:
        return ["/".join(args), *args, *kws]
    return [*recv, *args, *kws]


def _binop_strings(node: ast.BinOp) -> list[str]:
    left, right = _strings(node.left), _strings(node.right)
    if isinstance(node.op, ast.Div) and left and right:
        return [f"{left[-1].rstrip('/')}/{right[0].lstrip('/')}", *left, *right]
    if isinstance(node.op, ast.Add) and left and right:
        return [f"{left[-1]}{right[0]}", *left, *right]
    return [*left, *right]


def _strings(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return [s for elt in node.elts for s in _strings(elt)]
    if isinstance(node, ast.Dict):
        return [s for val in node.values if val is not None for s in _strings(val)]
    if isinstance(node, ast.JoinedStr):
        return [s for val in node.values for s in _strings(val)]
    if isinstance(node, ast.FormattedValue):
        return _strings(node.value)
    if isinstance(node, ast.Call):
        return _call_strings(node)
    if isinstance(node, ast.BinOp):
        return _binop_strings(node)
    return []


def _match_py_path(token: str, dag_file: str, ctx: ProjectContext) -> str | None:
    norm = token.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm.removeprefix("./")
    if norm in ctx.files_by_path:
        return norm
    beside_dag = str(PurePosixPath(dag_file).parent / norm)
    if beside_dag in ctx.files_by_path:
        return beside_dag
    hits = [p for p in ctx.files_by_path if p.endswith("/" + norm)]
    if hits:
        return hits[0] if len(hits) == 1 else None
    suf = [p for p in ctx.files_by_path if norm.endswith("/" + p)]
    if not suf:
        return None
    best = max(len(p) for p in suf)
    longest = [p for p in suf if len(p) == best]
    return longest[0] if len(longest) == 1 else None


def _match_module(mod: str, ctx: ProjectContext) -> str | None:
    hits = [
        ctx.files_by_module[m]
        for m in _resolve_mod_candidates(mod, ctx)
        if m in ctx.files_by_module
    ]
    non_init = [pf for pf in hits if not is_init_file(pf.path)]
    if len(non_init) == 1:
        return non_init[0].path
    return hits[0].path if len(hits) == 1 else None


def _match_command(expr: ast.AST, dag_file: str, ctx: ProjectContext) -> str | None:
    """Project file run by a literal command: `python a/b.py ...` or `python -m a.b`."""
    text = " ".join(_strings(expr))
    if not text:
        return None
    for token in _PY_FILE_RE.findall(text):
        if hit := _match_py_path(token, dag_file, ctx):
            return hit
    try:
        parts = shlex.split(text)
    except ValueError:
        parts = text.split()
    for flag, mod in zip(parts, parts[1:], strict=False):
        if flag == "-m" and (hit := _match_module(mod, ctx)):
            return hit
    return None


def _script_target(call: ast.Call, dag_file: str, ctx: ProjectContext) -> str | None:
    prio = [kw.value for kw in call.keywords if kw.arg in _SCRIPT_KEYS]
    rest = [*call.args, *(kw.value for kw in call.keywords if kw.arg not in _SCRIPT_KEYS)]
    for expr in prio + rest:
        if hit := _match_command(expr, dag_file, ctx):
            return hit
    module = literal_str(kwarg(call, "module"))
    if module and (hit := _match_module(module, ctx)):
        return hit
    return None


def _callable_symbol(node: ast.AST, pf: ParsedFile, ctx: ProjectContext) -> str | None:
    """Resolve `python_callable=fn` / `functools.partial(fn, ...)`."""
    if isinstance(node, ast.Call) and terminal_name(node.func) == "partial" and node.args:
        node = node.args[0]
    if isinstance(node, (ast.Name, ast.Attribute)):
        return resolve_callee(unparse(node), pf.path, ctx)
    return None


def _add_task_caller(sym: Symbol, task: TaskDef, pf: ParsedFile, flow_id: str) -> None:
    end = getattr(task.call_node, "end_lineno", None) or task.line  # drop the module-level twin
    sym.called_by[:] = [
        c
        for c in sym.called_by
        if not (c.kind == "module" and c.file == pf.path and task.line <= c.line <= end)
    ]
    sym.called_by.append(
        CallerRef(task.key, f"{pf.path}:{task.label}", pf.path, task.line, "task", flow_id)
    )


def _link_lambda(
    lam: ast.Lambda, task: TaskDef, flow_id: str, pf: ParsedFile, ctx: ProjectContext
) -> tuple[str | None, list[StepItem]]:
    """Inline `python_callable=lambda: f(...)`: steps from the lambda body's calls."""
    calls = collect_expr_calls(lam.body, task.key, pf.path)
    resolved: set[str] = set()
    for c in calls:
        c.target_symbol_id = tid = resolve_callee(c.callee, pf.path, ctx)
        c.is_internal = tid is not None
        if tid and tid in ctx.symbols:
            resolved.add(tid)
            _add_task_caller(ctx.symbols[tid], task, pf, flow_id)
    if not resolved:
        return None, []
    target = next(iter(resolved)) if len(resolved) == 1 else None
    return target, build_call_steps(calls, ctx)


def task_to_flow_node(task: TaskDef, flow_id: str, pf: ParsedFile, ctx: ProjectContext) -> FlowNode:
    """Link a task to a project function (`@task`, callable, partial, lambda) or script file."""
    node = FlowNode(
        task.key,
        task.label,
        "task",
        pf.path,
        task.line,
        operator=task.operator,
        condition=task.condition,
        group=task.group,
    )
    sym_id, py_callable = task.task_symbol_id, None
    if not sym_id and task.call_node is not None:
        py_callable = kwarg(task.call_node, "python_callable")
        sym_id = _callable_symbol(py_callable, pf, ctx) if py_callable is not None else None
        if not sym_id:  # custom operator defined in the project: its `execute()` is the task body
            sym_id = class_method(unparse(task.call_node.func), pf.path, ctx, "execute", "poke")
    if sym_id and sym_id in ctx.symbols:
        sym = ctx.symbols[sym_id]
        _add_task_caller(sym, task, pf, flow_id)
        node.target_symbol_id, node.steps = sym_id, symbol_steps(sym, ctx)
        return node
    if isinstance(py_callable, ast.Lambda):
        target, steps = _link_lambda(py_callable, task, flow_id, pf, ctx)
        if steps:
            node.target_symbol_id, node.steps = target, steps
            return node
    if task.call_node is not None and (target_file := _script_target(task.call_node, pf.path, ctx)):
        ctx.referenced_script_files.add(target_file)
        node.target_file = target_file
    return node
