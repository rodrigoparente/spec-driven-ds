"""Airflow DAG task, dependency, TaskGroup, and XCom step-flow builder.

Strictly downstream of `astparse.py`, `resolve.py`, and `stepflow.py`. Extracts
Classic Airflow operators (`PythonOperator`, `BashOperator`, custom operators/sensors),
TaskFlow `@task` / `@task_group` calls, `.partial()`/`.expand()`/`.override()`,
nested/standalone `TaskGroup` blocks, `>>` / `<<` / `chain()` / `cross_downstream()`
edges, and TaskFlow XCom variable dataflow, then topologically orders tasks and
expands local/delegated task bodies into stages and steps.
"""

from __future__ import annotations

import ast
import heapq
from collections import deque
from dataclasses import dataclass, field

from astparse import (
    CALLABLE_KWARGS,
    NON_CALLABLE_OP_KWARGS,
    FileInfo,
    attr_chain,
    collect_load_names,
    eval_literal_val,
    eval_path_expr,
    extract_dict_literal,
    extract_op_callable_args,
    first_str_arg,
    format_arg_list,
    is_main_guard,
    is_operator_call,
    is_secret_name,
    iter_child_stmt_blocks,
    kw_arg,
    safe_unparse,
    target_names,
    unwrap_partial,
    unwrap_taskflow_call,
)
from resolve import CodeNode, ResolvedProject, id_sort_key
from stepflow import (
    attach_direct_deps,
    build_body_steps,
    compact_label,
    compose_flow_dict,
    serialize_step,
    transitive_reduce,
    unwrap_main_delegate,
)

_LIFECYCLE_CALLABLE_KWARGS = CALLABLE_KWARGS - {"python_callable"}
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
    is_cmd_target: bool = False


@dataclass
class _DagExtractCtx:
    caller_id: str
    finfo: FileInfo
    file_by_id: dict[str, FileInfo]
    resolved: ResolvedProject
    node_by_id: dict[str, CodeNode]
    cmd_targets_by_pos: dict[tuple[str, int, int], list[tuple[str, str]]] = field(default_factory=dict)
    constants: dict[str, str] = field(default_factory=dict)
    tasks: list[_DagTask] = field(default_factory=list)
    edges: list[tuple[str, str, str]] = field(default_factory=list)
    var_to_tasks: dict[str, list[str]] = field(default_factory=dict)
    group_vars: dict[str, str] = field(default_factory=dict)
    group_tasks: dict[str, list[str]] = field(default_factory=dict)
    last_var_task: dict[str, str] = field(default_factory=dict)
    inlining_ids: set[str] = field(default_factory=set)
    _counter: int = 0

    def next_uid(self) -> str:
        self._counter += 1
        return f"T{self._counter}"


@dataclass
class _StageMetaAccum:
    file_ids: list[str] = field(default_factory=list)
    operators: list[str] = field(default_factory=list)
    task_ids: list[str] = field(default_factory=list)
    conditions: list[str] = field(default_factory=list)
    op_meta: dict[str, object] = field(default_factory=dict)
    is_dummy: bool = False


def _kw_from_kws(keywords: list[ast.keyword], name: str) -> ast.expr | None:
    return next((kw.value for kw in keywords if kw.arg == name), None)


def _op_args_from_kws(keywords: list[ast.keyword]) -> tuple[list[ast.expr], list[ast.keyword]]:
    op_args_node = _kw_from_kws(keywords, "op_args")
    op_kwargs_node = _kw_from_kws(keywords, "op_kwargs")
    op_args = list(op_args_node.elts) if isinstance(op_args_node, (ast.List, ast.Tuple)) else []
    op_kwargs: list[ast.keyword] = []
    if isinstance(op_kwargs_node, ast.Dict):
        for k, v in zip(op_kwargs_node.keys, op_kwargs_node.values, strict=True):
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                op_kwargs.append(ast.keyword(arg=k.value, value=v))
    return op_args, op_kwargs


def _loaded_names(nodes: list[ast.AST]) -> list[str]:
    return list(collect_load_names(nodes))


def _resolve_callable_kw(
    expr: ast.expr,
    node: ast.Call,
    caller_id: str,
    resolved: ResolvedProject,
    op_args: list[ast.expr],
    op_kws: list[ast.keyword],
) -> tuple[str, str | None, str, list[ast.AST]]:
    target_expr = expr
    p_args: list[ast.expr] = []
    p_kws: list[ast.keyword] = []
    if unwrapped := unwrap_partial(expr):
        target_expr, p_args, p_kws = unwrapped
    p_args.extend(op_args)
    p_kws.extend(op_kws)
    chain = attr_chain(target_expr)
    callee = ".".join(chain) if chain else safe_unparse(target_expr)
    tid = resolved.call_target_map.get((caller_id, node.lineno, callee))
    if tid is None and isinstance(expr, ast.Call):
        tid = resolved.call_target_map.get((caller_id, expr.lineno, callee))
    arg_nodes: list[ast.AST] = [*p_args, *(kw.value for kw in p_kws)]
    return callee, tid, format_arg_list(p_args, p_kws), arg_nodes


def _unwrap_python_callable(
    node: ast.Call, keywords: list[ast.keyword], caller_id: str, resolved: ResolvedProject
) -> tuple[str, str | None, str, list[ast.AST]]:
    op_args, op_kws = _op_args_from_kws(keywords)
    if not op_args and not op_kws:
        op_args, op_kws = extract_op_callable_args(node)
    py_expr = _kw_from_kws(keywords, "python_callable") or kw_arg(node, "python_callable")
    if py_expr is not None:
        return _resolve_callable_kw(py_expr, node, caller_id, resolved, op_args, op_kws)
    skip = NON_CALLABLE_OP_KWARGS | _LIFECYCLE_CALLABLE_KWARGS
    for kw in keywords:
        if kw.arg is None or kw.arg in skip:
            continue
        unwrapped = unwrap_partial(kw.value)
        if not ((unwrapped and attr_chain(unwrapped[0])) or attr_chain(kw.value)):
            continue
        callee, tid, args_text, arg_nodes = _resolve_callable_kw(
            kw.value, node, caller_id, resolved, op_args, op_kws
        )
        if tid is not None:
            return callee, tid, args_text, arg_nodes
    return "", None, "", []


def _operator_args_summary(args_exprs: list[ast.expr], kw_exprs: list[ast.keyword]) -> str:
    kept: list[ast.keyword] = []
    for kw in kw_exprs:
        if kw.arg and kw.arg not in NON_CALLABLE_OP_KWARGS:
            kept.append(kw)
        if len(kept) >= 3:
            break
    return format_arg_list(args_exprs[:2], kept) if (kept or args_exprs) else ""


def _group_from_call_kw(keywords: list[ast.keyword], ctx: _DagExtractCtx, cur_group: str) -> str:
    tg_kw = _kw_from_kws(keywords, "task_group")
    if isinstance(tg_kw, ast.Name) and tg_kw.id in ctx.group_vars:
        return ctx.group_vars[tg_kw.id]
    return cur_group


def _register_task(ctx: _DagExtractCtx, task: _DagTask) -> str:
    """Register `task`, wiring `used_vars` BEFORE overwriting `last_var_task` on reassignment."""
    ctx.tasks.append(task)
    for used in task.used_vars:
        src_uid = ctx.last_var_task.get(used)
        if src_uid and src_uid != task.uid:
            ctx.edges.append((src_uid, task.uid, used))
    for var in task.var_names:
        ctx.var_to_tasks[var] = [task.uid]
        ctx.last_var_task[var] = task.uid
    if task.task_group:
        parts = task.task_group.split(".")
        for idx in range(len(parts)):
            prefix = ".".join(parts[: idx + 1])
            bucket = ctx.group_tasks.setdefault(prefix, [])
            if task.uid not in bucket:
                bucket.append(task.uid)
    return task.uid


def _extract_inline_arg_tasks(
    arg_nodes: list[ast.AST], ctx: _DagExtractCtx, cur_group: str, cur_condition: str = ""
) -> list[str]:
    upstream_uids: list[str] = []
    for arg in arg_nodes:
        if isinstance(arg, ast.Call):
            upstream_uids.extend(_try_extract_call_task(arg, [], ctx, cur_group, cur_condition=cur_condition))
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
    cur_condition: str = "",
    inline_upstream: list[str] | None = None,
) -> list[str]:
    if tg_node.id in ctx.inlining_ids:
        return []
    group_id = tg_node.airflow_id or tg_node.name
    if cur_group and cur_group != group_id:
        group_id = f"{cur_group}.{group_id}"

    saved = (
        ctx.caller_id,
        ctx.finfo,
        ctx.constants,
        ctx.var_to_tasks,
        ctx.last_var_task,
        ctx.group_vars,
    )
    before = len(ctx.tasks)
    ctx.inlining_ids.add(tg_node.id)
    try:
        tg_finfo = ctx.file_by_id.get(tg_node.file_id, ctx.finfo)
        ctx.caller_id = tg_node.id
        ctx.finfo = tg_finfo
        ctx.constants = dict(tg_finfo.constants)
        ctx.var_to_tasks = {}
        ctx.last_var_task = {}
        ctx.group_vars = {}
        _walk_stmts(tg_node.body_stmts, ctx, group_id, cur_condition)
    finally:
        ctx.inlining_ids.discard(tg_node.id)
        (
            ctx.caller_id,
            ctx.finfo,
            ctx.constants,
            ctx.var_to_tasks,
            ctx.last_var_task,
            ctx.group_vars,
        ) = saved

    created_tasks = ctx.tasks[before:]
    for t in created_tasks:
        t.sort_line = line
    created_uids = [t.uid for t in created_tasks]
    if not created_uids:
        return []
    return _wire_group_boundaries(group_id, created_uids, assigned, arg_nodes, inline_upstream, ctx)


def _is_exec_ep_target(target_id: str, ctx: _DagExtractCtx) -> bool:
    node = ctx.node_by_id.get(target_id)
    if node is None:
        return False
    return node.trigger in {"main", "script", "cli"} or any(
        n.file_id == node.file_id and n.trigger in {"main", "script", "cli"} for n in ctx.resolved.nodes
    )


def _collect_call_cmd_hits(call: ast.Call, ctx: _DagExtractCtx) -> list[tuple[str, str]]:
    raw = list(ctx.cmd_targets_by_pos.get((ctx.caller_id, call.lineno, call.col_offset), ()))
    for root in (*call.args, *(kw.value for kw in call.keywords)):
        for sub in ast.walk(root):
            if isinstance(sub, ast.Call) and not is_operator_call(sub, True):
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
    hits = [
        item
        for (caller_id, _, _), items in ctx.cmd_targets_by_pos.items()
        if caller_id == direct_node.id
        for item in items
    ]
    unique_tids = {tid for _, tid in hits}
    return [hits[0]] if len(unique_tids) == 1 else []


def _choose_operator_target(
    call: ast.Call,
    args_exprs: list[ast.expr],
    kw_exprs: list[ast.keyword],
    arg_nodes: list[ast.AST],
    cmd_hits: list[tuple[str, str]],
    direct_callee: str,
    direct_tid: str | None,
    ctx: _DagExtractCtx,
) -> tuple[str | None, str, str, list[str], bool]:
    has_explicit_py = (_kw_from_kws(kw_exprs, "python_callable") or kw_arg(call, "python_callable")) is not None
    py_callee, py_tid, py_args_text, py_arg_nodes = _unwrap_python_callable(
        call, kw_exprs, ctx.caller_id, ctx.resolved
    )
    if (has_explicit_py and py_callee) or (not cmd_hits and py_callee):
        return py_tid, py_callee, py_args_text, _loaded_names(py_arg_nodes), False
    if cmd_hits:
        callee_expr, target_id = cmd_hits[0]
        return target_id, callee_expr, _operator_args_summary(args_exprs, kw_exprs), _loaded_names(arg_nodes), True
    return direct_tid, direct_callee, _operator_args_summary(args_exprs, kw_exprs), _loaded_names(arg_nodes), False


def _extract_op_str_list(expr: ast.AST | None, ctx: _DagExtractCtx) -> list[str]:
    if expr is None:
        return []
    val = eval_literal_val(expr, ctx.constants, ctx.finfo.list_constants, ctx.finfo.class_constants)
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        return [val]
    if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
        out: list[str] = []
        for elt in expr.elts:
            sub = eval_literal_val(elt, ctx.constants, ctx.finfo.list_constants, ctx.finfo.class_constants)
            if isinstance(sub, str):
                out.append(sub)
            elif txt := safe_unparse(elt):
                out.append(txt)
        return out
    txt = safe_unparse(expr)
    return [txt] if txt else []


def _extract_op_outlets(expr: ast.AST | None, ctx: _DagExtractCtx) -> list[str]:
    if expr is None:
        return []
    elts = list(expr.elts) if isinstance(expr, (ast.List, ast.Tuple, ast.Set)) else [expr]
    out: list[str] = []
    for elt in elts:
        if isinstance(elt, ast.Call) and attr_chain(elt.func)[-1:] in {("Dataset",), ("Asset",)}:
            uri_expr = kw_arg(elt, "uri") or (elt.args[0] if elt.args else None)
            uri_val = (
                eval_literal_val(uri_expr, ctx.constants, ctx.finfo.list_constants, ctx.finfo.class_constants)
                if uri_expr is not None
                else None
            )
            out.append(uri_val if isinstance(uri_val, str) else (safe_unparse(elt) or "Dataset"))
            continue
        val = eval_literal_val(elt, ctx.constants, ctx.finfo.list_constants, ctx.finfo.class_constants)
        if isinstance(val, str):
            out.append(val)
        elif txt := safe_unparse(elt):
            out.append(txt)
    return out


def _extract_op_metadata_dict(expr: ast.AST | None, ctx: _DagExtractCtx) -> dict[str, object]:
    if expr is None:
        return {}
    raw: dict[str, str | list[str]] = {}
    if isinstance(expr, ast.Name) and expr.id in ctx.finfo.dict_constants:
        raw = dict(ctx.finfo.dict_constants[expr.id])
    elif isinstance(expr, ast.Dict):
        raw = extract_dict_literal(
            expr, ctx.constants, ctx.finfo.list_constants, ctx.finfo.dict_constants, ctx.finfo.class_constants
        )
    return {k: v for k, v in raw.items() if not is_secret_name(k)}


def _extract_operator_meta(keywords: list[ast.keyword], ctx: _DagExtractCtx) -> dict[str, object]:
    meta: dict[str, object] = {}
    main_expr = _kw_from_kws(keywords, "main") or _kw_from_kws(keywords, "main_python_file_uri")
    if main_expr is not None:
        m_val = eval_literal_val(main_expr, ctx.constants, ctx.finfo.list_constants, ctx.finfo.class_constants)
        meta["main"] = m_val if isinstance(m_val, str) else safe_unparse(main_expr)

    args_expr = _kw_from_kws(keywords, "arguments") or _kw_from_kws(keywords, "application_args")
    if args_expr is not None and (args_vals := _extract_op_str_list(args_expr, ctx)):
        meta["arguments"] = args_vals

    pyf_expr = _kw_from_kws(keywords, "pyfiles") or _kw_from_kws(keywords, "py_files") or _kw_from_kws(
        keywords, "python_file_uris"
    )
    if pyf_expr is not None and (pyf_vals := _extract_op_str_list(pyf_expr, ctx)):
        meta["pyfiles"] = pyf_vals

    md_expr = _kw_from_kws(keywords, "metadata") or _kw_from_kws(keywords, "properties") or _kw_from_kws(
        keywords, "conf"
    )
    if md_expr is not None and (md_vals := _extract_op_metadata_dict(md_expr, ctx)):
        meta["metadata"] = md_vals

    if (out_expr := _kw_from_kws(keywords, "outlets")) is not None and (outs := _extract_op_outlets(out_expr, ctx)):
        meta["outlets"] = outs
    if (in_expr := _kw_from_kws(keywords, "inlets")) is not None and (ins := _extract_op_outlets(in_expr, ctx)):
        meta["inlets"] = ins
    return meta


def _extract_operator_task(
    call: ast.Call,
    assigned: list[str],
    chain: tuple[str, ...],
    args_exprs: list[ast.expr],
    kw_exprs: list[ast.keyword],
    arg_nodes: list[ast.AST],
    ctx: _DagExtractCtx,
    cur_group: str,
    *,
    line: int,
    override_tid: str = "",
    parallel: bool = False,
    p_kind: str = "",
    cur_condition: str = "",
) -> list[str]:
    direct_callee = ".".join(chain)
    direct_tid = ctx.resolved.call_target_map.get((ctx.caller_id, line, direct_callee))
    direct_node = ctx.node_by_id.get(direct_tid) if direct_tid else None
    is_factory = direct_node is not None and any(c.is_operator_call for c in direct_node.source_calls)
    cmd_hits = _collect_call_cmd_hits(call, ctx)
    if not cmd_hits and is_factory and direct_node is not None:
        cmd_hits = _factory_cmd_hits(direct_node, ctx)
    is_op = _kw_from_kws(kw_exprs, "task_id") is not None or chain[-1].endswith(("Operator", "Sensor"))
    if not (is_op or is_factory or cmd_hits):
        return []

    op_name = chain[-1]
    explicit_tid = override_tid or first_str_arg(call, "task_id", constants=ctx.constants)
    if not explicit_tid and (tid_expr := _kw_from_kws(kw_exprs, "task_id")) is not None:
        val = eval_literal_val(tid_expr, ctx.constants)
        explicit_tid = val if isinstance(val, str) else ""
    task_id = explicit_tid or (direct_node.name if (is_factory and direct_node is not None) else (assigned[0] if assigned else op_name))
    target_id, callee_expr, args_text, used_vars, is_cmd_target = _choose_operator_target(
        call, args_exprs, kw_exprs, arg_nodes, cmd_hits, direct_callee, direct_tid, ctx
    )
    task = _DagTask(
        uid=ctx.next_uid(),
        task_id=task_id,
        var_names=list(assigned),
        operator=op_name,
        callee_expr=callee_expr,
        target_node_id=target_id,
        args_text=args_text,
        used_vars=used_vars,
        task_group=_group_from_call_kw(kw_exprs, ctx, cur_group),
        section=ctx.finfo.sections.get(line, ""),
        line=line,
        sort_line=line,
        parallel=parallel,
        parallel_kind=p_kind,
        caller_node_id=ctx.caller_id,
        condition=cur_condition,
        op_meta=_extract_operator_meta(kw_exprs, ctx),
        is_dummy=op_name in _DUMMY_OPERATORS,
        is_cmd_target=is_cmd_target,
    )
    return [_register_task(ctx, task)]


def _try_extract_call_task(
    call: ast.Call, assigned: list[str], ctx: _DagExtractCtx, cur_group: str, cur_condition: str = ""
) -> list[str]:
    """Extract a TaskFlow task, TaskGroup call, or classic/wrapped Airflow Operator from `call`."""
    callee, line, parallel, p_kind, override_tid, args_exprs, kw_exprs, _ = unwrap_taskflow_call(
        call, constants=ctx.constants
    )
    tid = ctx.resolved.call_target_map.get((ctx.caller_id, line, callee)) if callee else None
    target = ctx.node_by_id.get(tid) if tid else None
    arg_nodes: list[ast.AST] = [*args_exprs, *(kw.value for kw in kw_exprs)]

    if target is not None and target.airflow_role == "task_group":
        inline_up = _extract_inline_arg_tasks(arg_nodes, ctx, cur_group, cur_condition=cur_condition)
        return _inline_task_group(
            target, assigned, arg_nodes, line, ctx, cur_group, cur_condition=cur_condition, inline_upstream=inline_up
        )

    if target is not None and target.airflow_role == "task":
        inline_up = _extract_inline_arg_tasks(arg_nodes, ctx, cur_group, cur_condition=cur_condition)
        task = _DagTask(
            uid=ctx.next_uid(),
            task_id=override_tid or target.airflow_id or target.name.rsplit(".", 1)[-1],
            var_names=list(assigned),
            operator="@task",
            callee_expr=callee,
            target_node_id=tid,
            args_text=format_arg_list(args_exprs, kw_exprs),
            used_vars=_loaded_names(arg_nodes),
            task_group=_group_from_call_kw(kw_exprs, ctx, cur_group),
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

    chain = tuple(callee.split(".")) if callee else attr_chain(call.func)
    if not chain or chain[-1:] in {("DAG",), ("TaskGroup",)}:
        return []
    return _extract_operator_task(
        call,
        assigned,
        chain,
        args_exprs,
        kw_exprs,
        arg_nodes,
        ctx,
        cur_group,
        line=line,
        override_tid=override_tid,
        parallel=parallel,
        p_kind=p_kind,
        cur_condition=cur_condition,
    )


def _boundary_uids(uids: list[str], edges: list[tuple[str, str, str]]) -> tuple[list[str], list[str]]:
    uid_set = set(uids)
    has_in = {dst for src, dst, _ in edges if src in uid_set and dst in uid_set and src != dst}
    has_out = {src for src, dst, _ in edges if src in uid_set and dst in uid_set and src != dst}
    return ([u for u in uids if u not in has_in] or list(uids)), ([u for u in uids if u not in has_out] or list(uids))


def _resolve_refs(refs: list[tuple[str, str]], as_source: bool, ctx: _DagExtractCtx) -> list[str]:
    out: list[str] = []
    for kind, val in refs:
        if kind == "task":
            out.append(val)
        elif kind == "group" and (g_uids := ctx.group_tasks.get(val, [])):
            entries, exits = _boundary_uids(g_uids, ctx.edges)
            out.extend(exits if as_source else entries)
    return out


def _connect_refs(src_refs: list[tuple[str, str]], dst_refs: list[tuple[str, str]], ctx: _DagExtractCtx) -> None:
    for s_uid in _resolve_refs(src_refs, True, ctx):
        for d_uid in _resolve_refs(dst_refs, False, ctx):
            if s_uid != d_uid:
                ctx.edges.append((s_uid, d_uid, "dep"))


def _eval_dep_expr(expr: ast.AST, ctx: _DagExtractCtx, cur_group: str, cur_condition: str = "") -> list[tuple[str, str]]:
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.RShift, ast.LShift)):
        left = _eval_dep_expr(expr.left, ctx, cur_group, cur_condition)
        right = _eval_dep_expr(expr.right, ctx, cur_group, cur_condition)
        _connect_refs(left, right, ctx) if isinstance(expr.op, ast.RShift) else _connect_refs(right, left, ctx)
        return right
    if isinstance(expr, (ast.List, ast.Tuple)):
        return [ref for elt in expr.elts for ref in _eval_dep_expr(elt, ctx, cur_group, cur_condition)]
    if isinstance(expr, ast.Name):
        if expr.id in ctx.group_vars:
            return [("group", ctx.group_vars[expr.id])]
        return [("task", uid) for uid in ctx.var_to_tasks.get(expr.id, ())]
    if isinstance(expr, ast.Call):
        return [("task", uid) for uid in _try_extract_call_task(expr, [], ctx, cur_group, cur_condition=cur_condition)]
    return []


def _handle_dep_call(call: ast.Call, ctx: _DagExtractCtx, cur_group: str, cur_condition: str = "") -> bool:
    chain = attr_chain(call.func)
    if len(chain) >= 2 and chain[-1] in {"set_downstream", "set_upstream"} and call.args:
        src_refs = _eval_dep_expr(call.func.value, ctx, cur_group, cur_condition)  # type: ignore[attr-defined]
        dst_refs = _eval_dep_expr(call.args[0], ctx, cur_group, cur_condition)
        _connect_refs(src_refs, dst_refs, ctx) if chain[-1] == "set_downstream" else _connect_refs(dst_refs, src_refs, ctx)
        return True
    if chain[-1:] == ("chain",) and len(call.args) >= 2:
        prev = _eval_dep_expr(call.args[0], ctx, cur_group, cur_condition)
        for nxt_arg in call.args[1:]:
            nxt = _eval_dep_expr(nxt_arg, ctx, cur_group, cur_condition)
            _connect_refs(prev, nxt, ctx)
            prev = nxt
        return True
    if chain[-1:] == ("cross_downstream",) and len(call.args) >= 2:
        _connect_refs(
            _eval_dep_expr(call.args[0], ctx, cur_group, cur_condition),
            _eval_dep_expr(call.args[1], ctx, cur_group, cur_condition),
            ctx,
        )
        return True
    return False


def _handle_with_stmt(stmt: ast.With | ast.AsyncWith, ctx: _DagExtractCtx, cur_group: str, cur_condition: str = "") -> None:
    next_group = cur_group
    for item in stmt.items:
        call = item.context_expr
        if isinstance(call, ast.Call) and attr_chain(call.func)[-1:] == ("TaskGroup",):
            gid = first_str_arg(call, "group_id", constants=ctx.constants) or "group"
            next_group = f"{next_group}.{gid}" if next_group and next_group != gid else gid
            if isinstance(item.optional_vars, ast.Name):
                ctx.group_vars[item.optional_vars.id] = next_group
            ctx.group_tasks.setdefault(next_group, [])
    _walk_stmts(stmt.body, ctx, next_group, cur_condition)


def _walk_assign_leaf(
    target: ast.AST, value: ast.AST, ctx: _DagExtractCtx, cur_group: str, cur_condition: str = ""
) -> None:
    if isinstance(target, ast.Name):
        if isinstance(value, ast.Call) and attr_chain(value.func)[-1:] == ("TaskGroup",):
            gid = first_str_arg(value, "group_id", constants=ctx.constants) or target.id
            full_gid = f"{cur_group}.{gid}" if cur_group and cur_group != gid else gid
            ctx.group_vars[target.id] = full_gid
            ctx.group_tasks.setdefault(full_gid, [])
            return
        if (val := eval_path_expr(value, ctx.constants)) is not None:
            ctx.constants[target.id] = val
    rhs = value.value if isinstance(value, ast.Await) else value
    if isinstance(rhs, ast.Call):
        _try_extract_call_task(rhs, target_names(target), ctx, cur_group, cur_condition=cur_condition)


def _walk_leaf_stmt(stmt: ast.stmt, ctx: _DagExtractCtx, cur_group: str, cur_condition: str = "") -> None:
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


def _walk_if_stmt(stmt: ast.If, ctx: _DagExtractCtx, cur_group: str, cur_condition: str) -> None:
    if is_main_guard(stmt):
        return
    cond_txt = safe_unparse(stmt.test)
    then_cond = f"{cur_condition} and {cond_txt}" if (cur_condition and cond_txt) else (cond_txt or cur_condition)
    _walk_stmts(stmt.body, ctx, cur_group, then_cond)
    if not stmt.orelse:
        return
    if len(stmt.orelse) == 1 and isinstance(stmt.orelse[0], ast.If):
        _walk_if_stmt(stmt.orelse[0], ctx, cur_group, cur_condition)
        return
    else_cond = f"not ({cond_txt})" if cond_txt else ""
    next_else = f"{cur_condition} and {else_cond}" if (cur_condition and else_cond) else (else_cond or cur_condition)
    _walk_stmts(stmt.orelse, ctx, cur_group, next_else)


def _walk_single_stmt(stmt: ast.stmt, ctx: _DagExtractCtx, cur_group: str, cur_condition: str = "") -> None:
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        _handle_with_stmt(stmt, ctx, cur_group, cur_condition)
    elif isinstance(stmt, ast.If):
        _walk_if_stmt(stmt, ctx, cur_group, cur_condition)
    elif blocks := iter_child_stmt_blocks(stmt):
        for block in blocks:
            _walk_stmts(block, ctx, cur_group, cur_condition)
    else:
        _walk_leaf_stmt(stmt, ctx, cur_group, cur_condition)


def _walk_stmts(stmts: list[ast.stmt], ctx: _DagExtractCtx, cur_group: str, cur_condition: str = "") -> None:
    for stmt in stmts:
        _walk_single_stmt(stmt, ctx, cur_group, cur_condition)


def _stage_title_for_task(task: _DagTask, has_groups: bool, multi_sections: bool) -> str:
    if has_groups:
        return task.task_group or task.section or task.task_id
    return (task.section or task.task_id) if multi_sections else task.task_id


def _topo_sort_tasks(
    tasks: list[_DagTask], edges: list[tuple[str, str, str]], stage_of: dict[str, str]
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
        same_stage = [i for i, item in enumerate(heap) if stage_of[item[3]] == last_stage] if last_stage else []
        picked_idx = min(same_stage, key=lambda i: heap[i]) if same_stage else 0
        _, _, _, uid = heap.pop(picked_idx)
        heapq.heapify(heap)
        if uid in seen:
            continue
        seen.add(uid)
        ordered.append(by_uid[uid])
        last_stage = stage_of[uid]
        for nxt in sorted(children[uid], key=id_sort_key):
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                nt = by_uid[nxt]
                heapq.heappush(heap, (nt.sort_line or nt.line, nt.line, nt.task_id, nxt))

    for t in sorted(tasks, key=lambda x: (x.sort_line or x.line, x.line, x.task_id, x.uid)):
        if t.uid not in seen:
            ordered.append(t)
    return ordered


def _emit_single_task_step(
    task: _DagTask,
    stage_title: str,
    next_num: int,
    target: CodeNode | None,
    source_file_id: str,
    phase_num: int,
    caller_node_id: str,
    resolved: ResolvedProject,
) -> dict:
    sid = f"S{next_num}"
    if target is not None:
        callee, args = task.callee_expr, task.args_text or "()"
        prefix = f"{', '.join(task.var_names)} = " if task.var_names else ""
        label = compact_label(f"{prefix}{callee}{args}")
    else:
        callee = (
            f"{task.operator} ({task.task_id})" if task.operator and task.operator != task.task_id else task.task_id
        )
        args = task.args_text
        if args and args != "()":
            max_args = max(16, 88 - len(callee))
            label = f"{callee}{args if len(args) <= max_args else args[: max_args - 1] + '…'}"
        else:
            label = callee

    reads_set, writes_set = (
        resolved.node_all_artifacts.get(target.id, (set(), set())) if target is not None else (set(), set())
    )
    inlets: list[str] = list(task.op_meta.get("inlets", ()))  # type: ignore[arg-type]
    outlets: list[str] = list(task.op_meta.get("outlets", ()))  # type: ignore[arg-type]
    is_par = task.parallel or (target is not None and target.id in resolved.parallel_helpers)
    p_kind = task.parallel_kind or (
        resolved.parallel_helpers[target.id][0]
        if (target is not None and resolved.parallel_helpers.get(target.id))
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
        "reads": sorted(set(reads_set) | set(inlets)),
        "writes": sorted(set(writes_set) | set(outlets)),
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
    step_dicts: list[dict],
    step_edge_vars: dict[tuple[str, str], set[str]],
    task_uid_by_step: dict[str, str],
) -> tuple[list[str], list[str], int, int] | None:
    if not exec_target.body_stmts:
        return None
    inner_steps, inner_edges, next_phase = build_body_steps(
        exec_target, target_finfo, resolved, node_by_id, start_num=next_num, phase_start=next_phase
    )
    if not inner_steps:
        return None
    inner_ids = [s.id for s in inner_steps]
    top_ids = [s.id for s in inner_steps if not s.nested_in_step_id] or inner_ids
    entries, exits = _boundary_uids(top_ids, [(e["f"], e["t"], "dep") for e in inner_edges])
    entry_set, exit_set = set(entries), set(exits)
    inlets: list[str] = list(task.op_meta.get("inlets", ()))  # type: ignore[arg-type]
    outlets: list[str] = list(task.op_meta.get("outlets", ()))  # type: ignore[arg-type]

    for s in inner_steps:
        d = serialize_step(
            s, exec_target.file_id, exec_target.id, section_override=stage_title, condition=task.condition
        )
        if task.parallel and not d["parallel"]:
            d["parallel"] = True
            d["parallelKind"] = task.parallel_kind
        if inlets and d["id"] in entry_set:
            d["reads"] = sorted(set(d["reads"]) | set(inlets))
        if outlets and d["id"] in exit_set:
            d["writes"] = sorted(set(d["writes"]) | set(outlets))
        step_dicts.append(d)
        task_uid_by_step[d["id"]] = task.uid
    for edge in inner_edges:
        step_edge_vars.setdefault((edge["f"], edge["t"]), set()).update(edge["vars"])
    return entries, exits, next_num + len(inner_steps), next_phase


def _record_task_meta(acc: _StageMetaAccum, task: _DagTask, target_fid: str = "") -> None:
    if target_fid:
        acc.file_ids.append(target_fid)
    if task.operator:
        acc.operators.append(task.operator)
    if task.task_id:
        acc.task_ids.append(task.task_id)
    if task.condition:
        acc.conditions.append(task.condition)
    if task.is_dummy:
        acc.is_dummy = True
    for k, v in task.op_meta.items():
        acc.op_meta.setdefault(k, v)


def _absorb_target_eps(
    task: _DagTask,
    target: CodeNode,
    t_finfo: FileInfo,
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
    nodes_by_file: dict[str, list[CodeNode]],
    absorbed_ep_ids: set[str],
) -> bool:
    """Absorb targeted step entrypoint(s) without swallowing unrelated entrypoints in `target.file_id`."""
    file_nodes = nodes_by_file.get(target.file_id, ())
    if target.trigger in {"main", "script", "cli"}:
        absorbed_ep_ids.add(target.id)
        if task.is_cmd_target and target.trigger == "cli" and sum(1 for n in file_nodes if n.trigger == "cli") <= 1:
            absorbed_ep_ids.update(n.id for n in file_nodes if n.trigger == "main")
        return True
    if task.is_cmd_target:
        return True
    for ep in file_nodes:
        if ep.trigger == "main" and unwrap_main_delegate(ep, t_finfo, resolved, node_by_id)[0].id == target.id:
            absorbed_ep_ids.add(ep.id)
            return True
    return False


def _expand_tasks_to_steps(
    sorted_tasks: list[_DagTask],
    stage_of: dict[str, str],
    ep_node: CodeNode,
    finfo: FileInfo,
    file_by_id: dict[str, FileInfo],
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
) -> tuple[
    list[dict],
    dict[str, list[str]],
    dict[str, list[str]],
    dict[tuple[str, str], set[str]],
    set[str],
    dict[str, str],
]:
    nodes_by_file: dict[str, list[CodeNode]] = {}
    for n in resolved.nodes:
        nodes_by_file.setdefault(n.file_id, []).append(n)

    step_dicts: list[dict] = []
    task_entries: dict[str, list[str]] = {}
    task_exits: dict[str, list[str]] = {}
    step_edge_vars: dict[tuple[str, str], set[str]] = {}
    absorbed_ep_ids: set[str] = set()
    task_uid_by_step: dict[str, str] = {}
    next_num, next_phase = 1, 1

    for task in sorted_tasks:
        stage_title = stage_of[task.uid]
        target = node_by_id.get(task.target_node_id) if task.target_node_id else None

        if target is not None and target.file_id == ep_node.file_id and target.id != ep_node.id:
            expanded = _emit_expanded_body(
                task, stage_title, target, finfo, resolved, node_by_id,
                next_num, next_phase, step_dicts, step_edge_vars, task_uid_by_step,
            )
            if expanded is not None:
                task_entries[task.uid], task_exits[task.uid], next_num, next_phase = expanded
                continue

        if (
            target is not None
            and target.file_id != ep_node.file_id
            and _absorb_target_eps(
                task, target, file_by_id[target.file_id], resolved, node_by_id, nodes_by_file, absorbed_ep_ids
            )
        ):
            t_finfo = file_by_id[target.file_id]
            exec_target = unwrap_main_delegate(target, t_finfo, resolved, node_by_id)[0] if target.trigger == "main" else target
            expanded = _emit_expanded_body(
                task, stage_title, exec_target, t_finfo, resolved, node_by_id,
                next_num, next_phase, step_dicts, step_edge_vars, task_uid_by_step,
            )
            if expanded is not None:
                task_entries[task.uid], task_exits[task.uid], next_num, next_phase = expanded
                continue
            sd = _emit_single_task_step(
                task, stage_title, next_num, exec_target,
                source_file_id=target.file_id, phase_num=next_phase,
                caller_node_id=task.caller_node_id or ep_node.id, resolved=resolved,
            )
        else:
            sd = _emit_single_task_step(
                task, stage_title, next_num, target,
                source_file_id=ep_node.file_id, phase_num=next_phase,
                caller_node_id=task.caller_node_id or ep_node.id, resolved=resolved,
            )
        step_dicts.append(sd)
        task_uid_by_step[sd["id"]] = task.uid
        task_entries[task.uid], task_exits[task.uid] = [sd["id"]], [sd["id"]]
        next_num += 1
        next_phase += 1

    return step_dicts, task_entries, task_exits, step_edge_vars, absorbed_ep_ids, task_uid_by_step


def _serialize_stage_run(title: str, s_list: list[dict], acc: _StageMetaAccum) -> dict:
    sids = [s["id"] for s in s_list]
    entry: dict = {"title": title, "stepCount": len(sids), "stepIds": sids}
    if acc.file_ids:
        entry["fileIds"] = list(dict.fromkeys(acc.file_ids))
    if acc.operators:
        entry["operator"] = acc.operators[0]
    uniq_tids = list(dict.fromkeys(acc.task_ids))
    if len(uniq_tids) == 1:
        entry["taskId"] = uniq_tids[0]
    elif len(uniq_tids) > 1:
        entry["taskIds"] = uniq_tids
    uniq_conds = list(dict.fromkeys(c for c in acc.conditions if c))
    if uniq_conds:
        entry["conditional"] = True
        entry["condition"] = " or ".join(uniq_conds) if len(uniq_conds) > 1 else uniq_conds[0]
    if acc.op_meta:
        entry["operatorMeta"] = dict(acc.op_meta)
    if acc.is_dummy:
        entry["isDummy"] = True
    reads = sorted({r for s in s_list for r in s.get("reads", ())})
    writes = sorted({w for s in s_list for w in s.get("writes", ())})
    if reads:
        entry["reads"] = reads
    if writes:
        entry["writes"] = writes
    return entry


def _group_stage_runs(
    step_dicts: list[dict],
    task_uid_by_step: dict[str, str],
    task_by_uid: dict[str, _DagTask],
    node_by_id: dict[str, CodeNode],
    ep_file_id: str,
) -> tuple[list[dict], dict[str, int], dict[str, int]]:
    """Group consecutive steps into stage runs and index `task_uid`/`step_id` -> run index."""
    runs: list[tuple[str, list[dict]]] = []
    for sd in step_dicts:
        sec = sd["section"]
        if runs and runs[-1][0] == sec:
            runs[-1][1].append(sd)
        else:
            runs.append((sec, [sd]))

    stages_out: list[dict] = []
    run_idx_by_task: dict[str, int] = {}
    run_idx_by_step: dict[str, int] = {}
    for run_idx, (title, s_list) in enumerate(runs):
        acc = _StageMetaAccum()
        seen_uids: set[str] = set()
        for sd in s_list:
            run_idx_by_step[sd["id"]] = run_idx
            uid = task_uid_by_step.get(sd["id"], "")
            if uid and uid not in seen_uids and uid in task_by_uid:
                seen_uids.add(uid)
                run_idx_by_task.setdefault(uid, run_idx)
                t = task_by_uid[uid]
                tfid = sd["sourceFileId"] if sd.get("sourceFileId") and sd["sourceFileId"] != ep_file_id else ""
                _record_task_meta(acc, t, target_fid=tfid)
        stages_out.append(_serialize_stage_run(title, s_list, acc))
    return stages_out, run_idx_by_task, run_idx_by_step


def _reaches(start: str, goal: str, adj: dict[str, set[str]]) -> bool:
    queue = deque([start])
    seen = {start}
    while queue:
        cur = queue.popleft()
        if cur == goal:
            return True
        for nxt in adj.get(cur, ()):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return False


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

    adj: dict[str, set[str]] = {}
    for s, d, _ in ctx.edges:
        if s != d:
            adj.setdefault(s, set()).add(d)

    for ds in sorted(writes_by_ds):
        for p_uid in sorted(writes_by_ds[ds], key=id_sort_key):
            for c_uid in sorted(reads_by_ds.get(ds, ()), key=id_sort_key):
                if p_uid != c_uid and not _reaches(c_uid, p_uid, adj):
                    ctx.edges.append((p_uid, c_uid, f"dataset:{ds}"))
                    adj.setdefault(p_uid, set()).add(c_uid)


def _add_cross_stage_dataset_edges(
    step_dicts: list[dict], step_edge_vars: dict[tuple[str, str], set[str]]
) -> list[tuple[str, str, str]]:
    producers: dict[str, list[dict]] = {}
    consumers: dict[str, list[dict]] = {}
    for sd in step_dicts:
        for ds in sd.get("writes", ()):
            producers.setdefault(ds, []).append(sd)
        for ds in sd.get("reads", ()):
            consumers.setdefault(ds, []).append(sd)

    extra_links: list[tuple[str, str, str]] = []
    for ds in sorted(producers):
        for p in producers[ds]:
            for c in consumers.get(ds, ()):
                if p["section"] == c["section"] or p["num"] >= c["num"]:
                    continue
                step_edge_vars.setdefault((p["id"], c["id"]), set()).add(f"dataset:{ds}")
                extra_links.append((p["id"], c["id"], f"dataset:{ds}"))
    return extra_links


def _build_stage_edges(
    ctx_edges: list[tuple[str, str, str]],
    run_idx_by_task: dict[str, int],
    run_idx_by_step: dict[str, int],
    extra_stage_links: list[tuple[str, str, str]],
) -> list[dict]:
    agg: dict[tuple[int, int], set[str]] = {}
    for s_uid, d_uid, lbl in ctx_edges:
        s_idx = run_idx_by_task.get(s_uid)
        d_idx = run_idx_by_task.get(d_uid)
        if s_idx is not None and d_idx is not None and s_idx != d_idx:
            agg.setdefault((s_idx, d_idx), set()).add("" if lbl == "dep" else lbl)
    for p_sid, c_sid, lbl in extra_stage_links:
        s_idx = run_idx_by_step.get(p_sid)
        d_idx = run_idx_by_step.get(c_sid)
        if s_idx is not None and d_idx is not None and s_idx != d_idx:
            agg.setdefault((s_idx, d_idx), set()).add(lbl)
    return [
        {"from": s_i, "to": d_i, "labels": sorted(lbl for lbl in lbls if lbl)}
        for (s_i, d_i), lbls in sorted(agg.items())
    ]


def _build_single_dag_flow(
    ep_node: CodeNode,
    finfo: FileInfo,
    file_by_id: dict[str, FileInfo],
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
) -> tuple[dict, set[str]] | None:
    ctx = _DagExtractCtx(
        caller_id=ep_node.id,
        finfo=finfo,
        file_by_id=file_by_id,
        resolved=resolved,
        node_by_id=node_by_id,
        cmd_targets_by_pos={k: list(v) for k, v in resolved.cmd_targets.items()},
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
        task_uid_by_step,
    ) = _expand_tasks_to_steps(sorted_tasks, stage_of, ep_node, finfo, file_by_id, resolved, node_by_id)
    task_by_uid = {t.uid: t for t in ctx.tasks}
    for src_uid, dst_uid, reason in ctx.edges:
        if (src_task := task_by_uid.get(src_uid)) is None:
            continue
        lbl = reason if reason != "dep" else f"task:{src_task.task_id}"
        for s_id in task_exits.get(src_uid, ()):
            for d_id in task_entries.get(dst_uid, ()):
                if s_id != d_id:
                    step_edge_vars.setdefault((s_id, d_id), set()).add(lbl)

    extra_links = _add_cross_stage_dataset_edges(step_dicts, step_edge_vars)
    raw_edges = [
        {"f": src, "t": dst, "vars": sorted(reasons)}
        for (src, dst), reasons in sorted(
            step_edge_vars.items(), key=lambda item: (id_sort_key(item[0][0]), id_sort_key(item[0][1]))
        )
    ]
    reduced_edges = transitive_reduce([s["id"] for s in step_dicts], raw_edges)
    attach_direct_deps(step_dicts, reduced_edges)

    stages, run_idx_by_task, run_idx_by_step = _group_stage_runs(
        step_dicts, task_uid_by_step, task_by_uid, node_by_id, ep_node.file_id
    )
    stage_edges = _build_stage_edges(ctx.edges, run_idx_by_task, run_idx_by_step, extra_links)
    flow = compose_flow_dict(ep_node, step_dicts, reduced_edges, stages, stage_kind, "", stage_edges=stage_edges)
    return flow, absorbed_ep_ids


def build_dag_flows(resolved: ResolvedProject) -> tuple[list[dict], set[str]]:
    """Build Airflow DAG step flows and return `(dag_flows, absorbed_entrypoint_ids)`."""
    file_by_id = {f["id"]: finfo for f, finfo in zip(resolved.files, resolved.file_infos, strict=True)}
    node_by_id = {n.id: n for n in resolved.nodes}
    dag_flows: list[dict] = []
    absorbed_ep_ids: set[str] = set()

    for node in resolved.nodes:
        if not node.has_stepflow or node.trigger != "dag":
            continue
        result = _build_single_dag_flow(node, file_by_id[node.file_id], file_by_id, resolved, node_by_id)
        if result is not None:
            flow, absorbed = result
            dag_flows.append(flow)
            absorbed_ep_ids.update(absorbed)

    return dag_flows, absorbed_ep_ids
