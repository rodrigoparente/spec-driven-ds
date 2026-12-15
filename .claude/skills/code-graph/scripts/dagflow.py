"""Airflow DAG task, dependency, TaskGroup, and XCom step-flow builder.

Strictly downstream of `astparse.py` and `resolve.py`. Extracts Classic
Airflow operators (`PythonOperator`, `BashOperator`, custom operators/sensors),
TaskFlow `@task` / `@task_group` calls, `with TaskGroup(...)` blocks, `>>` / `<<`
/ `chain()` / `cross_downstream()` / `.set_downstream()` / `.set_upstream()`
edges, and TaskFlow XCom variable dataflow, then topologically orders tasks
and expands local task bodies into clean stages and steps.
"""

from __future__ import annotations

import ast
import heapq
from collections.abc import Callable
from dataclasses import dataclass, field

from astparse import (
    _CALLABLE_KWARGS,
    FileInfo,
    _attr_chain,
    _eval_literal_val,
    _eval_path_expr,
    _extract_dict_literal,
    _first_str_arg,
    _format_arg_list,
    _is_main_guard,
    _is_operator_call_node,
    _is_secret_var_name,
    _kw_arg,
    _safe_unparse,
)
from resolve import CodeNode, ResolvedProject, id_sort_key

_SKIP_OP_KWARGS = frozenset({"task_id", "dag", "default_args", "task_group", "doc_md"})
_LIFECYCLE_CALLABLE_KWARGS = _CALLABLE_KWARGS - {"python_callable"}
_MAX_LABEL_CHARS = 88
_DUMMY_OPERATORS = frozenset({"DummyOperator", "EmptyOperator"})


@dataclass
class _DagTask:
    uid: str
    task_id: str
    var_names: list[str]
    operator: str
    callee_expr: str
    target_node_id: str | None
    args_text: str
    used_vars: list[str]
    task_group: str
    section: str
    line: int
    sort_line: int = 0
    parallel: bool = False
    parallel_kind: str = ""
    caller_node_id: str = ""
    condition: str = ""
    op_meta: dict[str, object] = field(default_factory=dict)
    is_dummy: bool = False


@dataclass
class _DagExtractCtx:
    caller_id: str
    file_id: str
    finfo: FileInfo
    resolved: ResolvedProject
    node_by_id: dict[str, CodeNode]
    cmd_targets_by_pos: dict[tuple[str, int, int], list[tuple[str, str]]] = field(
        default_factory=dict
    )
    constants: dict[str, str] = field(default_factory=dict)
    tasks: list[_DagTask] = field(default_factory=list)
    edges: list[tuple[str, str, str]] = field(default_factory=list)
    var_to_tasks: dict[str, list[str]] = field(default_factory=dict)
    group_vars: dict[str, str] = field(default_factory=dict)
    group_tasks: dict[str, list[str]] = field(default_factory=dict)
    last_var_task: dict[str, str] = field(default_factory=dict)
    _counter: int = 0

    def next_uid(self) -> str:
        self._counter += 1
        return f"T{self._counter}"


def _compact_label(text: str) -> str:
    flat = " ".join(text.split())
    if len(flat) <= _MAX_LABEL_CHARS:
        return flat
    return flat[: _MAX_LABEL_CHARS - 1] + "…"


def _loaded_names(nodes: list[ast.AST]) -> list[str]:
    names: set[str] = set()
    for root in nodes:
        for sub in ast.walk(root):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                names.add(sub.id)
    return sorted(names)


def _target_names(target: ast.AST) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        out: list[str] = []
        for elt in target.elts:
            out.extend(_target_names(elt))
        return out
    return []


def _unwrap_taskflow_call(
    call: ast.Call, constants: dict[str, str] | None = None
) -> tuple[str, int, bool, str, str, list[ast.expr], list[ast.keyword]]:
    """Return `(callee_expr, line, parallel, parallel_kind, override_tid, args, kws)`."""
    if (
        isinstance(call.func, ast.Call)
        and isinstance(call.func.func, ast.Attribute)
        and call.func.func.attr == "override"
        and (chain := _attr_chain(call.func.func.value))
    ):
        override_tid = _first_str_arg(call.func, "task_id", constants=constants)
        return ".".join(chain), call.lineno, False, "", override_tid, call.args, call.keywords

    if isinstance(call.func, ast.Attribute) and call.func.attr in {"expand", "expand_kwargs"}:
        inner = call.func.value
        if (
            isinstance(inner, ast.Call)
            and isinstance(inner.func, ast.Attribute)
            and inner.func.attr == "partial"
            and (chain := _attr_chain(inner.func.value))
        ):
            return (
                ".".join(chain),
                call.lineno,
                True,
                "airflow.expand",
                "",
                [*inner.args, *call.args],
                [*inner.keywords, *call.keywords],
            )
        if chain := _attr_chain(inner):
            return ".".join(chain), call.lineno, True, "airflow.expand", "", call.args, call.keywords

    chain = _attr_chain(call.func)
    return ".".join(chain), call.lineno, False, "", "", call.args, call.keywords


def _extract_op_callable_args(node: ast.Call) -> tuple[list[ast.expr], list[ast.keyword]]:
    op_args: list[ast.expr] = []
    op_kws: list[ast.keyword] = []
    raw_args = _kw_arg(node, "op_args")
    if isinstance(raw_args, (ast.List, ast.Tuple)):
        op_args.extend(raw_args.elts)
    raw_kws = _kw_arg(node, "op_kwargs")
    if isinstance(raw_kws, ast.Dict):
        for k, v in zip(raw_kws.keys, raw_kws.values, strict=True):
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                op_kws.append(ast.keyword(arg=k.value, value=v))
    return op_args, op_kws


def _resolve_callable_kw(
    expr: ast.expr,
    node: ast.Call,
    caller_id: str,
    resolved: ResolvedProject,
    op_args: list[ast.expr],
    op_kws: list[ast.keyword],
) -> tuple[str, str | None, str, list[ast.AST]]:
    p_args: list[ast.expr] = []
    p_kws: list[ast.keyword] = []
    target_expr = expr
    if (
        isinstance(expr, ast.Call)
        and _attr_chain(expr.func) in {("partial",), ("functools", "partial")}
        and expr.args
    ):
        target_expr = expr.args[0]
        p_args.extend(expr.args[1:])
        p_kws.extend(expr.keywords)
    p_args.extend(op_args)
    p_kws.extend(op_kws)
    chain = _attr_chain(target_expr)
    callee = ".".join(chain) if chain else _safe_unparse(target_expr)
    tid = resolved.call_target_map.get((caller_id, node.lineno, callee))
    if tid is None and isinstance(expr, ast.Call):
        tid = resolved.call_target_map.get((caller_id, expr.lineno, callee))
    args_text = _format_arg_list(p_args, p_kws)
    arg_nodes: list[ast.AST] = [*p_args, *(kw.value for kw in p_kws)]
    return callee, tid, args_text, arg_nodes


def _unwrap_python_callable(
    node: ast.Call, caller_id: str, resolved: ResolvedProject
) -> tuple[str, str | None, str, list[ast.AST]]:
    op_args, op_kws = _extract_op_callable_args(node)
    py_expr = _kw_arg(node, "python_callable")
    if py_expr is not None:
        return _resolve_callable_kw(py_expr, node, caller_id, resolved, op_args, op_kws)
    skip = _SKIP_OP_KWARGS | _LIFECYCLE_CALLABLE_KWARGS | {"op_args", "op_kwargs"}
    for kw in node.keywords:
        if kw.arg is None or kw.arg in skip:
            continue
        is_partial = (
            isinstance(kw.value, ast.Call)
            and _attr_chain(kw.value.func) in {("partial",), ("functools", "partial")}
            and bool(kw.value.args)
            and bool(_attr_chain(kw.value.args[0]))
        )
        if not (is_partial or _attr_chain(kw.value)):
            continue
        callee, tid, args_text, arg_nodes = _resolve_callable_kw(
            kw.value, node, caller_id, resolved, op_args, op_kws
        )
        if tid is not None:
            return callee, tid, args_text, arg_nodes
    return "", None, "", []


def _operator_args_summary(call: ast.Call) -> str:
    kept: list[ast.keyword] = []
    for kw in call.keywords:
        if kw.arg and kw.arg not in _SKIP_OP_KWARGS:
            kept.append(kw)
        if len(kept) >= 3:
            break
    if not kept and not call.args:
        return ""
    return _format_arg_list(call.args[:2], kept)


def _group_from_call_kw(call: ast.Call, ctx: _DagExtractCtx, cur_group: str) -> str:
    tg_kw = _kw_arg(call, "task_group")
    if isinstance(tg_kw, ast.Name) and tg_kw.id in ctx.group_vars:
        return ctx.group_vars[tg_kw.id]
    return cur_group


def _register_task(ctx: _DagExtractCtx, task: _DagTask) -> str:
    ctx.tasks.append(task)
    for var in task.var_names:
        ctx.var_to_tasks[var] = [task.uid]
        ctx.last_var_task[var] = task.uid
    if task.task_group:
        ctx.group_tasks.setdefault(task.task_group, []).append(task.uid)
    for used in task.used_vars:
        src_uid = ctx.last_var_task.get(used)
        if src_uid and src_uid != task.uid:
            ctx.edges.append((src_uid, task.uid, used))
    return task.uid


def _extract_inline_arg_tasks(
    arg_nodes: list[ast.AST], ctx: _DagExtractCtx, cur_group: str
) -> list[str]:
    upstream_uids: list[str] = []
    for arg in arg_nodes:
        if isinstance(arg, ast.Call):
            upstream_uids.extend(_try_extract_call_task(arg, [], ctx, cur_group))
    return upstream_uids


def _wire_group_boundaries(
    group_id: str,
    created_uids: list[str],
    assigned: list[str],
    arg_nodes: list[ast.AST],
    inline_upstream: list[str] | None,
    ctx: _DagExtractCtx,
) -> list[str]:
    entry_uids, exit_uids = _boundary_uids(created_uids, ctx.edges)
    for src_uid in inline_upstream or ():
        for e_uid in entry_uids:
            if src_uid != e_uid:
                ctx.edges.append((src_uid, e_uid, "dep"))
    for var in _loaded_names(arg_nodes):
        src_uid = ctx.last_var_task.get(var)
        if src_uid and src_uid not in created_uids:
            for e_uid in entry_uids:
                ctx.edges.append((src_uid, e_uid, var))
    for var in assigned:
        ctx.var_to_tasks[var] = list(exit_uids)
        if exit_uids:
            ctx.last_var_task[var] = exit_uids[-1]
    bucket = ctx.group_tasks.setdefault(group_id, [])
    for uid in created_uids:
        if uid not in bucket:
            bucket.append(uid)
    return exit_uids


def _inline_task_group(
    tg_node: CodeNode,
    assigned: list[str],
    arg_nodes: list[ast.AST],
    line: int,
    ctx: _DagExtractCtx,
    cur_group: str,
    inline_upstream: list[str] | None = None,
) -> list[str]:
    group_id = tg_node.airflow_id or tg_node.name
    if cur_group and cur_group != group_id:
        group_id = f"{cur_group}.{group_id}"
    before = len(ctx.tasks)
    prev_caller = ctx.caller_id
    ctx.caller_id = tg_node.id
    _walk_stmts(tg_node.body_stmts, ctx, group_id)
    ctx.caller_id = prev_caller

    created_tasks = ctx.tasks[before:]
    for t in created_tasks:
        t.sort_line = line
    created_uids = [t.uid for t in created_tasks]
    if not created_uids:
        return []
    return _wire_group_boundaries(
        group_id, created_uids, assigned, arg_nodes, inline_upstream, ctx
    )


def _is_exec_ep_target(target_id: str, ctx: _DagExtractCtx) -> bool:
    node = ctx.node_by_id.get(target_id)
    if node is None:
        return False
    if node.trigger in {"main", "script", "cli"}:
        return True
    return any(
        n.file_id == node.file_id and n.trigger in {"main", "script", "cli"}
        for n in ctx.resolved.nodes
    )


def _collect_call_cmd_hits(call: ast.Call, ctx: _DagExtractCtx) -> list[tuple[str, str]]:
    raw = list(ctx.cmd_targets_by_pos.get((ctx.caller_id, call.lineno, call.col_offset), ()))
    for root in (*call.args, *(kw.value for kw in call.keywords)):
        for sub in ast.walk(root):
            if isinstance(sub, ast.Call) and not _is_operator_call_node(sub, True):
                raw.extend(ctx.cmd_targets_by_pos.get((ctx.caller_id, sub.lineno, sub.col_offset), ()))
    seen: set[tuple[str, str]] = set()
    dedup: list[tuple[str, str]] = []
    for item in raw:
        if item not in seen:
            seen.add(item)
            dedup.append(item)
    if len(dedup) > 1:
        dedup.sort(key=lambda item: (0 if _is_exec_ep_target(item[1], ctx) else 1))
    return dedup


def _factory_cmd_hits(direct_node: CodeNode, ctx: _DagExtractCtx) -> list[tuple[str, str]]:
    hits: list[tuple[str, str]] = []
    for (caller_id, _, _), items in ctx.cmd_targets_by_pos.items():
        if caller_id == direct_node.id:
            hits.extend(items)
    unique_tids = {tid for _, tid in hits}
    return [hits[0]] if len(unique_tids) == 1 else []


def _choose_operator_target(
    call: ast.Call,
    arg_nodes: list[ast.AST],
    cmd_hits: list[tuple[str, str]],
    direct_callee: str,
    direct_tid: str | None,
    ctx: _DagExtractCtx,
) -> tuple[str | None, str, str, list[str]]:
    has_explicit_py = _kw_arg(call, "python_callable") is not None
    py_callee, py_tid, py_args_text, py_arg_nodes = _unwrap_python_callable(
        call, ctx.caller_id, ctx.resolved
    )
    if (has_explicit_py and py_callee) or (not cmd_hits and py_callee):
        return py_tid, py_callee, py_args_text, _loaded_names(py_arg_nodes)
    if cmd_hits:
        callee_expr, target_id = cmd_hits[0]
        return target_id, callee_expr, _operator_args_summary(call), _loaded_names(arg_nodes)
    return direct_tid, direct_callee, _operator_args_summary(call), _loaded_names(arg_nodes)


def _resolve_op_cmd_hits(
    call: ast.Call, is_factory: bool, direct_node: CodeNode | None, ctx: _DagExtractCtx
) -> list[tuple[str, str]]:
    cmd_hits = _collect_call_cmd_hits(call, ctx)
    if not cmd_hits and is_factory and direct_node is not None:
        return _factory_cmd_hits(direct_node, ctx)
    return cmd_hits


def _resolve_operator_task_id(
    call: ast.Call,
    assigned: list[str],
    op_name: str,
    is_factory: bool,
    direct_node: CodeNode | None,
    ctx: _DagExtractCtx,
) -> str:
    explicit = _first_str_arg(call, "task_id", constants=ctx.constants)
    if explicit:
        return explicit
    if is_factory and direct_node is not None:
        return direct_node.name
    return assigned[0] if assigned else op_name


def _extract_op_str_list(expr: ast.AST | None, ctx: _DagExtractCtx) -> list[str]:
    if expr is None:
        return []
    val = _eval_literal_val(
        expr, ctx.constants, ctx.finfo.list_constants, ctx.finfo.class_constants
    )
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        return [val]
    if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
        out: list[str] = []
        for elt in expr.elts:
            sub = _eval_literal_val(
                elt, ctx.constants, ctx.finfo.list_constants, ctx.finfo.class_constants
            )
            if isinstance(sub, str):
                out.append(sub)
            elif txt := _safe_unparse(elt):
                out.append(txt)
        return out
    txt = _safe_unparse(expr)
    return [txt] if txt else []


def _extract_op_outlets(expr: ast.AST | None, ctx: _DagExtractCtx) -> list[str]:
    if expr is None:
        return []
    elts = list(expr.elts) if isinstance(expr, (ast.List, ast.Tuple, ast.Set)) else [expr]
    out: list[str] = []
    for elt in elts:
        if isinstance(elt, ast.Call) and _attr_chain(elt.func)[-1:] in {("Dataset",), ("Asset",)}:
            uri_expr = _kw_arg(elt, "uri") or (elt.args[0] if elt.args else None)
            uri_val = (
                _eval_literal_val(
                    uri_expr, ctx.constants, ctx.finfo.list_constants, ctx.finfo.class_constants
                )
                if uri_expr is not None
                else None
            )
            out.append(uri_val if isinstance(uri_val, str) else (_safe_unparse(elt) or "Dataset"))
            continue
        val = _eval_literal_val(
            elt, ctx.constants, ctx.finfo.list_constants, ctx.finfo.class_constants
        )
        if isinstance(val, str):
            out.append(val)
        elif txt := _safe_unparse(elt):
            out.append(txt)
    return out


def _extract_op_metadata_dict(expr: ast.AST | None, ctx: _DagExtractCtx) -> dict[str, object]:
    if expr is None:
        return {}
    raw: dict[str, str | list[str]] = {}
    if isinstance(expr, ast.Name) and expr.id in ctx.finfo.dict_constants:
        raw = dict(ctx.finfo.dict_constants[expr.id])
    elif isinstance(expr, ast.Dict):
        raw = _extract_dict_literal(
            expr,
            ctx.constants,
            ctx.finfo.list_constants,
            ctx.finfo.dict_constants,
            ctx.finfo.class_constants,
        )
    return {k: v for k, v in raw.items() if not _is_secret_var_name(k)}


def _extract_operator_meta(call: ast.Call, ctx: _DagExtractCtx) -> dict[str, object]:
    meta: dict[str, object] = {}
    main_expr = _kw_arg(call, "main") or _kw_arg(call, "main_python_file_uri")
    if main_expr is not None:
        m_val = _eval_literal_val(
            main_expr, ctx.constants, ctx.finfo.list_constants, ctx.finfo.class_constants
        )
        meta["main"] = m_val if isinstance(m_val, str) else _safe_unparse(main_expr)

    args_expr = _kw_arg(call, "arguments") or _kw_arg(call, "application_args")
    if args_expr is not None and (args_vals := _extract_op_str_list(args_expr, ctx)):
        meta["arguments"] = args_vals

    pyf_expr = (
        _kw_arg(call, "pyfiles")
        or _kw_arg(call, "py_files")
        or _kw_arg(call, "python_file_uris")
    )
    if pyf_expr is not None and (pyf_vals := _extract_op_str_list(pyf_expr, ctx)):
        meta["pyfiles"] = pyf_vals

    md_expr = _kw_arg(call, "metadata") or _kw_arg(call, "properties") or _kw_arg(call, "conf")
    if md_expr is not None and (md_vals := _extract_op_metadata_dict(md_expr, ctx)):
        meta["metadata"] = md_vals

    if (out_expr := _kw_arg(call, "outlets")) is not None and (
        outs := _extract_op_outlets(out_expr, ctx)
    ):
        meta["outlets"] = outs
    if (in_expr := _kw_arg(call, "inlets")) is not None and (
        ins := _extract_op_outlets(in_expr, ctx)
    ):
        meta["inlets"] = ins
    return meta


def _extract_operator_task(
    call: ast.Call,
    assigned: list[str],
    chain: tuple[str, ...],
    arg_nodes: list[ast.AST],
    ctx: _DagExtractCtx,
    cur_group: str,
    cur_condition: str = "",
) -> list[str]:
    direct_callee = ".".join(chain)
    direct_tid = ctx.resolved.call_target_map.get((ctx.caller_id, call.lineno, direct_callee))
    direct_node = ctx.node_by_id.get(direct_tid) if direct_tid else None
    is_factory = direct_node is not None and any(
        c.is_operator_call for c in direct_node.source_calls
    )
    cmd_hits = _resolve_op_cmd_hits(call, is_factory, direct_node, ctx)
    is_op = _kw_arg(call, "task_id") is not None or chain[-1].endswith(("Operator", "Sensor"))
    if not (is_op or is_factory or cmd_hits):
        return []

    op_name = chain[-1]
    task_id = _resolve_operator_task_id(call, assigned, op_name, is_factory, direct_node, ctx)
    target_id, callee_expr, args_text, used_vars = _choose_operator_target(
        call, arg_nodes, cmd_hits, direct_callee, direct_tid, ctx
    )
    op_meta = _extract_operator_meta(call, ctx)
    task = _DagTask(
        uid=ctx.next_uid(),
        task_id=task_id,
        var_names=list(assigned),
        operator=op_name,
        callee_expr=callee_expr,
        target_node_id=target_id,
        args_text=args_text,
        used_vars=used_vars,
        task_group=_group_from_call_kw(call, ctx, cur_group),
        section=ctx.finfo.sections.get(call.lineno, ""),
        line=call.lineno,
        sort_line=call.lineno,
        caller_node_id=ctx.caller_id,
        condition=cur_condition,
        op_meta=op_meta,
        is_dummy=op_name in _DUMMY_OPERATORS,
    )
    return [_register_task(ctx, task)]


def _try_extract_call_task(
    call: ast.Call,
    assigned: list[str],
    ctx: _DagExtractCtx,
    cur_group: str,
    cur_condition: str = "",
) -> list[str]:
    """Extract a TaskFlow task, TaskGroup call, or Airflow Operator from `call`."""
    callee, line, parallel, p_kind, override_tid, args_exprs, kw_exprs = _unwrap_taskflow_call(
        call, constants=ctx.constants
    )
    tid = ctx.resolved.call_target_map.get((ctx.caller_id, line, callee)) if callee else None
    target = ctx.node_by_id.get(tid) if tid else None
    arg_nodes: list[ast.AST] = [*args_exprs, *(kw.value for kw in kw_exprs)]

    if target is not None and target.airflow_role == "task_group":
        inline_up = _extract_inline_arg_tasks(arg_nodes, ctx, cur_group)
        return _inline_task_group(
            target, assigned, arg_nodes, line, ctx, cur_group, inline_upstream=inline_up
        )

    if target is not None and target.airflow_role == "task":
        inline_up = _extract_inline_arg_tasks(arg_nodes, ctx, cur_group)
        task_id = override_tid or target.airflow_id or target.name.rsplit(".", 1)[-1]
        task = _DagTask(
            uid=ctx.next_uid(),
            task_id=task_id,
            var_names=list(assigned),
            operator="@task",
            callee_expr=callee,
            target_node_id=tid,
            args_text=_format_arg_list(args_exprs, kw_exprs),
            used_vars=_loaded_names(arg_nodes),
            task_group=_group_from_call_kw(call, ctx, cur_group),
            section=ctx.finfo.sections.get(line, ""),
            line=line,
            sort_line=line,
            parallel=parallel,
            parallel_kind=p_kind,
            caller_node_id=ctx.caller_id,
            condition=cur_condition,
        )
        uid = _register_task(ctx, task)
        for src_uid in inline_up:
            if src_uid != uid:
                ctx.edges.append((src_uid, uid, "dep"))
        return [uid]

    chain = _attr_chain(call.func)
    if not chain or chain[-1:] in {("DAG",), ("TaskGroup",)}:
        return []
    return _extract_operator_task(
        call, assigned, chain, arg_nodes, ctx, cur_group, cur_condition=cur_condition
    )


def _boundary_uids(uids: list[str], edges: list[tuple[str, str, str]]) -> tuple[list[str], list[str]]:
    uid_set = set(uids)
    has_in = {dst for src, dst, _ in edges if src in uid_set and dst in uid_set and src != dst}
    has_out = {src for src, dst, _ in edges if src in uid_set and dst in uid_set and src != dst}
    entries = [u for u in uids if u not in has_in] or list(uids)
    exits = [u for u in uids if u not in has_out] or list(uids)
    return entries, exits


def _resolve_refs(
    refs: list[tuple[str, str]], as_source: bool, ctx: _DagExtractCtx
) -> list[str]:
    out: list[str] = []
    for kind, val in refs:
        if kind == "task":
            out.append(val)
        elif kind == "group":
            g_uids = ctx.group_tasks.get(val, [])
            if g_uids:
                entries, exits = _boundary_uids(g_uids, ctx.edges)
                out.extend(exits if as_source else entries)
    return out


def _connect_refs(
    src_refs: list[tuple[str, str]], dst_refs: list[tuple[str, str]], ctx: _DagExtractCtx
) -> None:
    for s_uid in _resolve_refs(src_refs, True, ctx):
        for d_uid in _resolve_refs(dst_refs, False, ctx):
            if s_uid != d_uid:
                ctx.edges.append((s_uid, d_uid, "dep"))


def _eval_dep_expr(
    expr: ast.AST, ctx: _DagExtractCtx, cur_group: str, cur_condition: str = ""
) -> list[tuple[str, str]]:
    """Evaluate a dependency expression (`>>`, `<<`, list, name, inline call) to refs."""
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.RShift, ast.LShift)):
        left = _eval_dep_expr(expr.left, ctx, cur_group, cur_condition)
        right = _eval_dep_expr(expr.right, ctx, cur_group, cur_condition)
        if isinstance(expr.op, ast.RShift):
            _connect_refs(left, right, ctx)
        else:
            _connect_refs(right, left, ctx)
        return right
    if isinstance(expr, (ast.List, ast.Tuple)):
        refs: list[tuple[str, str]] = []
        for elt in expr.elts:
            refs.extend(_eval_dep_expr(elt, ctx, cur_group, cur_condition))
        return refs
    if isinstance(expr, ast.Name):
        if expr.id in ctx.group_vars:
            return [("group", ctx.group_vars[expr.id])]
        if expr.id in ctx.var_to_tasks:
            return [("task", uid) for uid in ctx.var_to_tasks[expr.id]]
        return []
    if isinstance(expr, ast.Call):
        uids = _try_extract_call_task(expr, [], ctx, cur_group, cur_condition=cur_condition)
        return [("task", uid) for uid in uids]
    return []


def _handle_dep_call(
    call: ast.Call, ctx: _DagExtractCtx, cur_group: str, cur_condition: str = ""
) -> bool:
    chain = _attr_chain(call.func)
    if len(chain) >= 2 and chain[-1] in {"set_downstream", "set_upstream"} and call.args:
        src_refs = _eval_dep_expr(call.func.value, ctx, cur_group, cur_condition)  # type: ignore[attr-defined]
        dst_refs = _eval_dep_expr(call.args[0], ctx, cur_group, cur_condition)
        if chain[-1] == "set_downstream":
            _connect_refs(src_refs, dst_refs, ctx)
        else:
            _connect_refs(dst_refs, src_refs, ctx)
        return True
    if chain[-1:] == ("chain",) and len(call.args) >= 2:
        prev = _eval_dep_expr(call.args[0], ctx, cur_group, cur_condition)
        for nxt_arg in call.args[1:]:
            nxt = _eval_dep_expr(nxt_arg, ctx, cur_group, cur_condition)
            _connect_refs(prev, nxt, ctx)
            prev = nxt
        return True
    if chain[-1:] == ("cross_downstream",) and len(call.args) >= 2:
        src_refs = _eval_dep_expr(call.args[0], ctx, cur_group, cur_condition)
        dst_refs = _eval_dep_expr(call.args[1], ctx, cur_group, cur_condition)
        _connect_refs(src_refs, dst_refs, ctx)
        return True
    return False


def _handle_with_stmt(
    stmt: ast.With | ast.AsyncWith,
    ctx: _DagExtractCtx,
    cur_group: str,
    cur_condition: str = "",
) -> None:
    next_group = cur_group
    for item in stmt.items:
        call = item.context_expr
        if isinstance(call, ast.Call) and _attr_chain(call.func)[-1:] == ("TaskGroup",):
            gid = _first_str_arg(call, "group_id", constants=ctx.constants) or "group"
            next_group = f"{cur_group}.{gid}" if cur_group and cur_group != gid else gid
            if isinstance(item.optional_vars, ast.Name):
                ctx.group_vars[item.optional_vars.id] = next_group
            ctx.group_tasks.setdefault(next_group, [])
    _walk_stmts(stmt.body, ctx, next_group, cur_condition)


def _walk_try_stmt(
    stmt: ast.Try, ctx: _DagExtractCtx, cur_group: str, cur_condition: str = ""
) -> None:
    _walk_stmts(stmt.body, ctx, cur_group, cur_condition)
    for handler in stmt.handlers:
        _walk_stmts(handler.body, ctx, cur_group, cur_condition)
    _walk_stmts(stmt.orelse, ctx, cur_group, cur_condition)
    _walk_stmts(stmt.finalbody, ctx, cur_group, cur_condition)


def _walk_assign_leaf(
    target: ast.AST,
    value: ast.AST,
    ctx: _DagExtractCtx,
    cur_group: str,
    cur_condition: str = "",
) -> None:
    if isinstance(target, ast.Name):
        val = _eval_path_expr(value, ctx.constants)
        if val is not None:
            ctx.constants[target.id] = val
    rhs = value.value if isinstance(value, ast.Await) else value
    if isinstance(rhs, ast.Call):
        _try_extract_call_task(
            rhs, _target_names(target), ctx, cur_group, cur_condition=cur_condition
        )


def _walk_leaf_stmt(
    stmt: ast.stmt, ctx: _DagExtractCtx, cur_group: str, cur_condition: str = ""
) -> None:
    if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
        _walk_assign_leaf(stmt.targets[0], stmt.value, ctx, cur_group, cur_condition)
    elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
        _walk_assign_leaf(stmt.target, stmt.value, ctx, cur_group, cur_condition)
    elif isinstance(stmt, ast.Return) and stmt.value is not None:
        rhs = stmt.value.value if isinstance(stmt.value, ast.Await) else stmt.value
        if isinstance(rhs, ast.BinOp) and isinstance(rhs.op, (ast.RShift, ast.LShift)):
            _eval_dep_expr(rhs, ctx, cur_group, cur_condition)
        elif isinstance(rhs, ast.Call):
            _try_extract_call_task(rhs, [], ctx, cur_group, cur_condition=cur_condition)
    elif isinstance(stmt, ast.Expr):
        val = stmt.value
        if isinstance(val, ast.BinOp) and isinstance(val.op, (ast.RShift, ast.LShift)):
            _eval_dep_expr(val, ctx, cur_group, cur_condition)
        elif isinstance(val, ast.Call) and not _handle_dep_call(val, ctx, cur_group, cur_condition):
            _try_extract_call_task(val, [], ctx, cur_group, cur_condition=cur_condition)


def _walk_if_stmt(
    stmt: ast.If, ctx: _DagExtractCtx, cur_group: str, cur_condition: str
) -> None:
    if _is_main_guard(stmt):
        return
    cond_txt = _safe_unparse(stmt.test)
    then_cond = (
        f"{cur_condition} and {cond_txt}"
        if (cur_condition and cond_txt)
        else (cond_txt or cur_condition)
    )
    _walk_stmts(stmt.body, ctx, cur_group, then_cond)
    if stmt.orelse:
        if len(stmt.orelse) == 1 and isinstance(stmt.orelse[0], ast.If):
            _walk_if_stmt(stmt.orelse[0], ctx, cur_group, cur_condition)
        else:
            else_cond = f"not ({cond_txt})" if cond_txt else ""
            next_else = (
                f"{cur_condition} and {else_cond}"
                if (cur_condition and else_cond)
                else (else_cond or cur_condition)
            )
            _walk_stmts(stmt.orelse, ctx, cur_group, next_else)


def _walk_single_stmt(
    stmt: ast.stmt, ctx: _DagExtractCtx, cur_group: str, cur_condition: str = ""
) -> None:
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        _handle_with_stmt(stmt, ctx, cur_group, cur_condition)
    elif isinstance(stmt, (ast.For, ast.AsyncFor)):
        _walk_stmts(stmt.body, ctx, cur_group, cur_condition)
        if stmt.orelse:
            _walk_stmts(stmt.orelse, ctx, cur_group, cur_condition)
    elif isinstance(stmt, ast.If):
        _walk_if_stmt(stmt, ctx, cur_group, cur_condition)
    elif isinstance(stmt, ast.Try) or (
        hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar)
    ):
        _walk_try_stmt(stmt, ctx, cur_group, cur_condition)  # type: ignore[arg-type]
    else:
        _walk_leaf_stmt(stmt, ctx, cur_group, cur_condition)


def _walk_stmts(
    stmts: list[ast.stmt], ctx: _DagExtractCtx, cur_group: str, cur_condition: str = ""
) -> None:
    for stmt in stmts:
        _walk_single_stmt(stmt, ctx, cur_group, cur_condition)


def _stage_title_for_task(task: _DagTask, has_groups: bool, multi_sections: bool) -> str:
    if has_groups:
        return task.task_group or task.section or task.task_id
    if multi_sections:
        return task.section or task.task_id
    return task.task_id


def _topo_sort_tasks(
    tasks: list[_DagTask],
    edges: list[tuple[str, str, str]],
    stage_of: dict[str, str],
) -> list[_DagTask]:
    by_uid = {t.uid: t for t in tasks}
    parents: dict[str, set[str]] = {t.uid: set() for t in tasks}
    children: dict[str, set[str]] = {t.uid: set() for t in tasks}
    for src, dst, _ in edges:
        if src in by_uid and dst in by_uid and src != dst:
            parents[dst].add(src)
            children[src].add(dst)

    indeg = {uid: len(parents[uid]) for uid in by_uid}
    heap: list[tuple[int, int, str, str]] = [
        (by_uid[uid].sort_line or by_uid[uid].line, by_uid[uid].line, by_uid[uid].task_id, uid)
        for uid, deg in indeg.items()
        if deg == 0
    ]
    heapq.heapify(heap)

    ordered: list[_DagTask] = []
    seen: set[str] = set()
    last_stage = ""
    while heap:
        # Prefer a ready task in the current stage to keep group steps contiguous.
        picked_idx = 0
        if last_stage:
            for i, (_, _, _, cand_uid) in enumerate(heap):
                if stage_of[cand_uid] == last_stage:
                    picked_idx = i
                    break
        _, _, _, uid = heap.pop(picked_idx)
        heapq.heapify(heap)
        if uid in seen:
            continue
        seen.add(uid)
        task = by_uid[uid]
        ordered.append(task)
        last_stage = stage_of[uid]
        for nxt in sorted(children[uid]):
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                nt = by_uid[nxt]
                heapq.heappush(heap, (nt.sort_line or nt.line, nt.line, nt.task_id, nxt))

    for t in sorted(tasks, key=lambda x: (x.sort_line or x.line, x.line, x.task_id, x.uid)):
        if t.uid not in seen:
            ordered.append(t)
    return ordered


def _step_to_dict(step: object, deps: list[dict]) -> dict:
    return {
        "id": step.id,  # type: ignore[attr-defined]
        "num": step.num,  # type: ignore[attr-defined]
        "label": step.label,  # type: ignore[attr-defined]
        "calleeName": step.callee_name,  # type: ignore[attr-defined]
        "targetNodeId": step.target_node_id,  # type: ignore[attr-defined]
        "args": step.args,  # type: ignore[attr-defined]
        "assignedVars": step.assigned_vars,  # type: ignore[attr-defined]
        "reads": step.reads,  # type: ignore[attr-defined]
        "writes": step.writes,  # type: ignore[attr-defined]
        "line": step.line,  # type: ignore[attr-defined]
        "section": step.section,  # type: ignore[attr-defined]
        "parallel": step.parallel,  # type: ignore[attr-defined]
        "parallelKind": step.parallel_kind,  # type: ignore[attr-defined]
        "assignedInContainer": step.assigned_in_container,  # type: ignore[attr-defined]
        "phaseId": step.phase_id,  # type: ignore[attr-defined]
        "phaseTitle": step.phase_title,  # type: ignore[attr-defined]
        "phaseAnchorStepId": step.phase_anchor_step_id,  # type: ignore[attr-defined]
        "nestedInStepId": step.nested_in_step_id,  # type: ignore[attr-defined]
        "viaScope": step.via_scope,  # type: ignore[attr-defined]
        "directDeps": deps,
    }


def _emit_single_task_step(
    task: _DagTask,
    stage_title: str,
    next_num: int,
    target: CodeNode | None,
    source_file_id: str = "",
    phase_num: int = 1,
    caller_node_id: str = "",
    resolved: ResolvedProject | None = None,
) -> dict:
    sid = f"S{next_num}"
    if target is not None:
        callee = task.callee_expr
        args = task.args_text or "()"
        prefix = f"{', '.join(task.var_names)} = " if task.var_names else ""
        label = _compact_label(f"{prefix}{callee}{args}")
    else:
        callee = (
            f"{task.operator} ({task.task_id})"
            if task.operator and task.operator != task.task_id
            else task.task_id
        )
        args = task.args_text
        if args and args != "()":
            max_args = max(16, _MAX_LABEL_CHARS - len(callee))
            args_disp = args if len(args) <= max_args else args[: max_args - 1] + "…"
            label = f"{callee}{args_disp}"
        else:
            label = callee

    reads_set, writes_set = (
        resolved.node_all_artifacts.get(target.id, (set(), set()))
        if (resolved is not None and target is not None)
        else (set(), set())
    )
    reads = sorted(set(reads_set) | set(task.op_meta.get("inlets", ())))  # type: ignore[arg-type]
    writes = sorted(set(writes_set) | set(task.op_meta.get("outlets", ())))  # type: ignore[arg-type]
    is_par = task.parallel or (resolved is not None and target is not None and target.id in resolved.parallel_helpers)
    p_kind = task.parallel_kind or (
        resolved.parallel_helpers[target.id][0]
        if (resolved is not None and target is not None and target.id in resolved.parallel_helpers and resolved.parallel_helpers[target.id])
        else ""
    )

    step: dict = {
        "id": sid,
        "num": next_num,
        "label": label,
        "calleeName": callee,
        "targetNodeId": target.id if target else None,
        "args": args,
        "assignedVars": list(task.var_names),
        "reads": reads,
        "writes": writes,
        "line": task.line,
        "section": stage_title,
        "parallel": is_par,
        "parallelKind": p_kind,
        "assignedInContainer": False,
        "phaseId": f"P{phase_num}",
        "phaseTitle": callee,
        "phaseAnchorStepId": sid,
        "nestedInStepId": None,
        "viaScope": "",
        "directDeps": [],
        "sourceFileId": source_file_id,
        "callerNodeId": caller_node_id,
    }
    if task.condition:
        step["condition"] = task.condition
    return step


def _emit_expanded_body(
    task: _DagTask,
    stage_title: str,
    exec_target: CodeNode,
    target_finfo: FileInfo,
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
    next_num: int,
    next_phase: int,
    build_body_fn: Callable[..., tuple[list[object], list[dict], int]],
    step_dicts: list[dict],
    step_edge_vars: dict[tuple[str, str], set[str]],
) -> tuple[list[str], list[str], int, int] | None:
    if not exec_target.body_stmts:
        return None
    inner_steps, inner_edges, next_phase = build_body_fn(
        exec_target,
        target_finfo,
        resolved,
        node_by_id,
        start_num=next_num,
        phase_start=next_phase,
    )
    if not inner_steps:
        return None
    inner_ids = [s.id for s in inner_steps]  # type: ignore[attr-defined]
    for s in inner_steps:
        d = _step_to_dict(s, [])
        d["section"] = stage_title
        d["sourceFileId"] = exec_target.file_id
        d["callerNodeId"] = exec_target.id
        if task.parallel and not d["parallel"]:
            d["parallel"] = True
            d["parallelKind"] = task.parallel_kind
        if task.condition:
            d["condition"] = task.condition
        step_dicts.append(d)
    for edge in inner_edges:
        step_edge_vars.setdefault((edge["f"], edge["t"]), set()).update(edge["vars"])
    top_ids = [
        s.id for s in inner_steps if not s.nested_in_step_id  # type: ignore[attr-defined]
    ] or inner_ids
    entries, exits = _boundary_uids(top_ids, [(e["f"], e["t"], "dep") for e in inner_edges])
    return entries, exits, next_num + len(inner_steps), next_phase


@dataclass
class _StageMetaAccum:
    file_ids: list[str] = field(default_factory=list)
    operators: list[str] = field(default_factory=list)
    task_ids: list[str] = field(default_factory=list)
    conditions: list[str] = field(default_factory=list)
    op_meta: dict[str, object] = field(default_factory=dict)
    is_dummy: bool = False


def _build_stage_meta(
    stage_meta_raw: dict[str, _StageMetaAccum],
) -> dict[str, dict[str, object]]:
    stage_meta: dict[str, dict[str, object]] = {}
    for st_title, acc in stage_meta_raw.items():
        info: dict[str, object] = {}
        if acc.file_ids:
            info["fileIds"] = list(dict.fromkeys(acc.file_ids))
        if acc.operators:
            info["operator"] = acc.operators[0]
        uniq_tids = list(dict.fromkeys(acc.task_ids))
        if len(uniq_tids) == 1:
            info["taskId"] = uniq_tids[0]
        elif len(uniq_tids) > 1:
            info["taskIds"] = uniq_tids
        uniq_conds = list(dict.fromkeys(c for c in acc.conditions if c))
        if uniq_conds:
            info["conditional"] = True
            info["condition"] = " or ".join(uniq_conds) if len(uniq_conds) > 1 else uniq_conds[0]
        if acc.op_meta:
            info["operatorMeta"] = dict(acc.op_meta)
        if acc.is_dummy:
            info["isDummy"] = True
        if info:
            stage_meta[st_title] = info
    return stage_meta


def _record_task_meta(acc: _StageMetaAccum, task: _DagTask) -> None:
    if task.operator:
        acc.operators.append(task.operator)
    if task.task_id:
        acc.task_ids.append(task.task_id)
    if task.condition:
        acc.conditions.append(task.condition)
    if task.is_dummy:
        acc.is_dummy = True
    for k, v in task.op_meta.items():
        if k not in acc.op_meta:
            acc.op_meta[k] = v


def _expand_tasks_to_steps(
    sorted_tasks: list[_DagTask],
    stage_of: dict[str, str],
    ep_node: CodeNode,
    finfo: FileInfo,
    file_by_id: dict[str, FileInfo],
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
    build_body_fn: Callable[..., tuple[list[object], list[dict], int]],
    unwrap_fn: Callable[[CodeNode, FileInfo, ResolvedProject, dict[str, CodeNode]], tuple[CodeNode, str]],
) -> tuple[
    list[dict],
    dict[str, list[str]],
    dict[str, list[str]],
    dict[tuple[str, str], set[str]],
    set[str],
    dict[str, dict[str, object]],
]:
    step_eps_by_file: dict[str, list[CodeNode]] = {}
    for n in resolved.nodes:
        if n.trigger in {"main", "script", "cli"} and n.file_id != ep_node.file_id:
            step_eps_by_file.setdefault(n.file_id, []).append(n)

    step_dicts: list[dict] = []
    task_entries: dict[str, list[str]] = {}
    task_exits: dict[str, list[str]] = {}
    step_edge_vars: dict[tuple[str, str], set[str]] = {}
    absorbed_ep_ids: set[str] = set()
    stage_meta_raw: dict[str, _StageMetaAccum] = {}
    next_num = 1
    next_phase = 1

    for task in sorted_tasks:
        stage_title = stage_of[task.uid]
        acc = stage_meta_raw.setdefault(stage_title, _StageMetaAccum())
        _record_task_meta(acc, task)
        target = node_by_id.get(task.target_node_id) if task.target_node_id else None

        if target is not None and target.file_id == ep_node.file_id and target.id != ep_node.id:
            expanded = _emit_expanded_body(
                task, stage_title, target, finfo, resolved, node_by_id,
                next_num, next_phase, build_body_fn, step_dicts, step_edge_vars,
            )
            if expanded is not None:
                task_entries[task.uid], task_exits[task.uid], next_num, next_phase = expanded
                continue

        if target is not None and target.file_id != ep_node.file_id:
            sub_eps = step_eps_by_file.get(target.file_id, [])
            if sub_eps:
                absorbed_ep_ids.update(n.id for n in sub_eps)
                acc.file_ids.append(target.file_id)
                t_finfo = file_by_id[target.file_id]
                exec_target = (
                    unwrap_fn(target, t_finfo, resolved, node_by_id)[0]
                    if target.trigger == "main"
                    else target
                )
                expanded = _emit_expanded_body(
                    task, stage_title, exec_target, t_finfo, resolved, node_by_id,
                    next_num, next_phase, build_body_fn, step_dicts, step_edge_vars,
                )
                if expanded is not None:
                    task_entries[task.uid], task_exits[task.uid], next_num, next_phase = expanded
                    continue
                sd = _emit_single_task_step(
                    task, stage_title, next_num, exec_target,
                    source_file_id=target.file_id, phase_num=next_phase, caller_node_id=ep_node.id,
                    resolved=resolved,
                )
                step_dicts.append(sd)
                task_entries[task.uid], task_exits[task.uid] = [sd["id"]], [sd["id"]]
                next_num += 1
                next_phase += 1
                continue

        sd = _emit_single_task_step(
            task, stage_title, next_num, target,
            source_file_id=ep_node.file_id, phase_num=next_phase, caller_node_id=ep_node.id,
            resolved=resolved,
        )
        step_dicts.append(sd)
        task_entries[task.uid], task_exits[task.uid] = [sd["id"]], [sd["id"]]
        next_num += 1
        next_phase += 1

    return (
        step_dicts,
        task_entries,
        task_exits,
        step_edge_vars,
        absorbed_ep_ids,
        _build_stage_meta(stage_meta_raw),
    )


def _group_stage_runs(
    step_dicts: list[dict], stage_meta: dict[str, dict[str, object]]
) -> list[dict]:
    runs: list[tuple[str, list[dict]]] = []
    for sd in step_dicts:
        sec = sd["section"]
        if runs and runs[-1][0] == sec:
            runs[-1][1].append(sd)
        else:
            runs.append((sec, [sd]))
    out: list[dict] = []
    for order, (title, s_list) in enumerate(runs, 1):
        sids = [s["id"] for s in s_list]
        entry: dict = {"title": title, "stageOrder": order, "stepCount": len(sids), "stepIds": sids}
        meta = stage_meta.get(title)
        if meta:
            for k in ("fileIds", "operator", "taskId", "taskIds", "conditional", "condition", "operatorMeta", "isDummy"):
                if k in meta:
                    entry[k] = meta[k]
        reads = sorted({r for s in s_list for r in s.get("reads", ())})
        writes = sorted({w for s in s_list for w in s.get("writes", ())})
        if reads:
            entry["reads"] = reads
        if writes:
            entry["writes"] = writes
        out.append(entry)
    return out


def _add_dataset_task_edges(ctx: _DagExtractCtx) -> None:
    writes_by_ds: dict[str, list[str]] = {}
    reads_by_ds: dict[str, list[str]] = {}
    for task in ctx.tasks:
        r_set: set[str] = set(task.op_meta.get("inlets", ()))  # type: ignore[arg-type]
        w_set: set[str] = set(task.op_meta.get("outlets", ()))  # type: ignore[arg-type]
        if task.target_node_id and task.target_node_id in ctx.resolved.node_all_artifacts:
            tr, tw = ctx.resolved.node_all_artifacts[task.target_node_id]
            r_set.update(tr)
            w_set.update(tw)
        for ds in w_set:
            writes_by_ds.setdefault(ds, []).append(task.uid)
        for ds in r_set:
            reads_by_ds.setdefault(ds, []).append(task.uid)

    existing = {(s, d) for s, d, _ in ctx.edges}
    for ds, producers in writes_by_ds.items():
        for p_uid in producers:
            for c_uid in reads_by_ds.get(ds, ()):
                if p_uid != c_uid and (c_uid, p_uid) not in existing:
                    ctx.edges.append((p_uid, c_uid, f"dataset:{ds}"))


def _add_cross_stage_dataset_edges(
    step_dicts: list[dict],
    step_edge_vars: dict[tuple[str, str], set[str]],
) -> list[tuple[str, str, str]]:
    producers: dict[str, list[dict]] = {}
    consumers: dict[str, list[dict]] = {}
    for sd in step_dicts:
        for ds in sd.get("writes", ()):
            producers.setdefault(ds, []).append(sd)
        for ds in sd.get("reads", ()):
            consumers.setdefault(ds, []).append(sd)

    extra_stage_links: list[tuple[str, str, str]] = []
    for ds, prod_steps in producers.items():
        for p in prod_steps:
            for c in consumers.get(ds, ()):
                if p["section"] == c["section"] or p["num"] >= c["num"]:
                    continue
                step_edge_vars.setdefault((p["id"], c["id"]), set()).add(f"dataset:{ds}")
                extra_stage_links.append((p["section"], c["section"], f"dataset:{ds}"))
    return extra_stage_links


def _build_stage_edges(
    stages: list[dict],
    ctx_edges: list[tuple[str, str, str]],
    stage_of: dict[str, str],
    extra_stage_links: list[tuple[str, str, str]],
) -> list[dict]:
    stage_idx_by_title = {st["title"]: i for i, st in enumerate(stages)}
    agg: dict[tuple[int, int], set[str]] = {}
    for s_uid, d_uid, lbl in ctx_edges:
        s_idx = stage_idx_by_title.get(stage_of.get(s_uid, ""))
        d_idx = stage_idx_by_title.get(stage_of.get(d_uid, ""))
        if s_idx is not None and d_idx is not None and s_idx != d_idx:
            agg.setdefault((s_idx, d_idx), set()).add("" if lbl == "dep" else lbl)
    for s_title, d_title, lbl in extra_stage_links:
        s_idx = stage_idx_by_title.get(s_title)
        d_idx = stage_idx_by_title.get(d_title)
        if s_idx is not None and d_idx is not None and s_idx != d_idx:
            agg.setdefault((s_idx, d_idx), set()).add(lbl)
    return [
        {"from": s_i, "to": d_i, "labels": sorted(lbl for lbl in lbls if lbl)}
        for (s_i, d_i), lbls in sorted(agg.items())
    ]


def _build_cmd_targets_map(
    resolved: ResolvedProject,
) -> dict[tuple[str, int, int], list[tuple[str, str]]]:
    if resolved.cmd_targets:
        return {k: list(v) for k, v in resolved.cmd_targets.items()}
    out: dict[tuple[str, int, int], list[tuple[str, str]]] = {}
    for node in resolved.nodes:
        for call in node.source_calls:
            if not (call.script_ref or call.module_ref):
                continue
            tid = resolved.call_target_map.get((node.id, call.line, call.callee_expr))
            if tid:
                out.setdefault((node.id, call.line, call.col), []).append((call.callee_expr, tid))
    return out


def build_dag_flow(
    ep_node: CodeNode,
    finfo: FileInfo,
    file_by_id: dict[str, FileInfo],
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
    build_body_fn: Callable[..., tuple[list[object], list[dict], int]],
    reduce_fn: Callable[[list[str], list[dict]], list[dict]],
    unwrap_fn: Callable[[CodeNode, FileInfo, ResolvedProject, dict[str, CodeNode]], tuple[CodeNode, str]],
) -> tuple[list[dict], list[dict], list[dict], str, set[str], list[dict]] | None:
    """Build Airflow DAG step flow, stages, and transitive-reduced dependencies."""
    ctx = _DagExtractCtx(
        caller_id=ep_node.id,
        file_id=ep_node.file_id,
        finfo=finfo,
        resolved=resolved,
        node_by_id=node_by_id,
        cmd_targets_by_pos=_build_cmd_targets_map(resolved),
        constants=dict(finfo.constants),
    )
    _walk_stmts(ep_node.body_stmts, ctx, "")
    if not ctx.tasks:
        return None
    _add_dataset_task_edges(ctx)

    has_groups = any(t.task_group for t in ctx.tasks)
    multi_sections = len({t.section for t in ctx.tasks if t.section}) >= 2
    stage_kind = "stages" if (has_groups or multi_sections) else "tasks"
    stage_of = {t.uid: _stage_title_for_task(t, has_groups, multi_sections) for t in ctx.tasks}
    sorted_tasks = _topo_sort_tasks(ctx.tasks, ctx.edges, stage_of)

    (
        step_dicts,
        task_entries,
        task_exits,
        step_edge_vars,
        absorbed_ep_ids,
        stage_meta,
    ) = _expand_tasks_to_steps(
        sorted_tasks,
        stage_of,
        ep_node,
        finfo,
        file_by_id,
        resolved,
        node_by_id,
        build_body_fn,
        unwrap_fn,
    )
    task_by_uid = {t.uid: t for t in ctx.tasks}
    for src_uid, dst_uid, reason in ctx.edges:
        src_task = task_by_uid.get(src_uid)
        if src_task is None:
            continue
        lbl = reason if reason != "dep" else f"task:{src_task.task_id}"
        for s_id in task_exits.get(src_uid, ()):
            for d_id in task_entries.get(dst_uid, ()):
                if s_id != d_id:
                    step_edge_vars.setdefault((s_id, d_id), set()).add(lbl)

    extra_stage_links = _add_cross_stage_dataset_edges(step_dicts, step_edge_vars)
    raw_edges = [
        {"f": src, "t": dst, "vars": sorted(reasons)}
        for (src, dst), reasons in sorted(
            step_edge_vars.items(),
            key=lambda item: (id_sort_key(item[0][0]), id_sort_key(item[0][1])),
        )
    ]
    reduced_edges = reduce_fn([s["id"] for s in step_dicts], raw_edges)
    num_by_id = {s["id"]: s["num"] for s in step_dicts}
    deps_by_target: dict[str, list[dict]] = {}
    for edge in reduced_edges:
        deps_by_target.setdefault(edge["t"], []).append(
            {"stepId": edge["f"], "stepNum": num_by_id[edge["f"]], "vars": edge["vars"]}
        )
    for sd in step_dicts:
        sd["directDeps"] = deps_by_target.get(sd["id"], [])

    stages = _group_stage_runs(step_dicts, stage_meta)
    stage_edges = _build_stage_edges(stages, ctx.edges, stage_of, extra_stage_links)
    return (
        step_dicts,
        reduced_edges,
        stages,
        stage_kind,
        absorbed_ep_ids,
        stage_edges,
    )
