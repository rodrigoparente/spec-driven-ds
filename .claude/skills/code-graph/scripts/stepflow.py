"""Per-entrypoint sequential Step Flow & stage extraction.

For each entrypoint (`notebook`, `__main__`, bare script, CLI command, API route),
unwraps trivial `__main__ -> main()` delegates, walks statements in source order,
groups steps into sequential markdown stages, and computes transitive-reduced
direct variable / literal-artifact dependencies.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, replace
from pathlib import Path

import dagflow
from astparse import CallSite, FileInfo, _BodyScanner
from resolve import CodeNode, ResolvedProject, adjacency, id_sort_key

_MAX_LABEL_CHARS = 88


@dataclass
class _RawStep:
    id: str
    num: int
    label: str
    callee_name: str
    target_node_id: str | None
    args: str
    assigned_vars: list[str]
    used_vars: list[str]
    reads: list[str]
    writes: list[str]
    line: int
    section: str
    parallel: bool
    parallel_kind: str
    assigned_in_container: bool = False


def _call_used_vars(call: CallSite) -> list[str]:
    """Return variable names referenced in `call` arguments or receiver."""
    names = set(call.arg_names)
    if call.attr_chain and call.base_name:
        names.add(call.base_name)
    return sorted(names)


def _header_stmts(stmt: ast.stmt) -> list[ast.stmt]:
    """Emit header expressions of `with` / `for` / `if` before recursing into their bodies."""
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        out: list[ast.stmt] = []
        for item in stmt.items:
            hdr: ast.stmt = (
                ast.Assign(targets=[item.optional_vars], value=item.context_expr)
                if item.optional_vars is not None
                else ast.Expr(value=item.context_expr)
            )
            out.append(ast.copy_location(hdr, item.context_expr))
        return out
    if isinstance(stmt, (ast.For, ast.AsyncFor)):
        return [ast.copy_location(ast.Expr(value=stmt.iter), stmt.iter)]
    if isinstance(stmt, ast.If):
        return [ast.copy_location(ast.Expr(value=stmt.test), stmt.test)]
    return []


def _flatten_stmts(stmts: list[ast.stmt]) -> list[ast.stmt]:
    """Flatten compound control blocks in source order without entering nested defs."""
    flat: list[ast.stmt] = []
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(stmt, (ast.With, ast.AsyncWith, ast.For, ast.AsyncFor)):
            flat.extend(_header_stmts(stmt))
            flat.extend(_flatten_stmts(stmt.body))
            if hasattr(stmt, "orelse") and stmt.orelse:
                flat.extend(_flatten_stmts(stmt.orelse))
        elif isinstance(stmt, ast.If):
            flat.extend(_header_stmts(stmt))
            flat.extend(_flatten_stmts(stmt.body))
            flat.extend(_flatten_stmts(stmt.orelse))
        elif isinstance(stmt, ast.Try):
            flat.extend(_flatten_stmts(stmt.body))
            for handler in stmt.handlers:
                flat.extend(_flatten_stmts(handler.body))
            flat.extend(_flatten_stmts(stmt.orelse))
            flat.extend(_flatten_stmts(stmt.finalbody))
        else:
            flat.append(stmt)
    return flat


def _target_names(target: ast.AST) -> list[str]:
    """Extract assigned identifier names from simple or tuple-unpacked targets."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        out: list[str] = []
        for elt in target.elts:
            out.extend(_target_names(elt))
        return out
    if isinstance(target, ast.Starred):
        return _target_names(target.value)
    return []


def _mutated_names(target: ast.AST) -> list[str]:
    """Return root variable names for in-place `x[...] = ...` or `x.attr = ...` writes."""
    if isinstance(target, (ast.Subscript, ast.Attribute)):
        cur: ast.AST = target.value
        while isinstance(cur, (ast.Subscript, ast.Attribute)):
            cur = cur.value
        return [cur.id] if isinstance(cur, ast.Name) else []
    return []


def _extract_assign_parts(stmt: ast.stmt) -> tuple[list[str], ast.AST | None, list[str]]:
    """Return `(assigned_vars, rhs_expr, mutated_vars)` for an assign/expr stmt."""
    if isinstance(stmt, ast.Assign):
        assigned: list[str] = []
        mutated: list[str] = []
        for tgt in stmt.targets:
            assigned.extend(_target_names(tgt))
            mutated.extend(_mutated_names(tgt))
        return assigned, stmt.value, mutated
    if isinstance(stmt, ast.AnnAssign):
        return _target_names(stmt.target), stmt.value, _mutated_names(stmt.target)
    if isinstance(stmt, ast.AugAssign):
        names = _target_names(stmt.target) or _mutated_names(stmt.target)
        return names, stmt.value, names
    if isinstance(stmt, ast.Expr):
        return [], stmt.value, []
    return [], None, []


def _loaded_names(node: ast.AST | None) -> list[str]:
    """Return sorted unique loaded `ast.Name` IDs in `node`."""
    if node is None:
        return []
    return sorted(
        {
            sub.id
            for sub in ast.walk(node)
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load)
        }
    )


def _compact_label(text: str) -> str:
    flat = " ".join(text.split())
    if len(flat) <= _MAX_LABEL_CHARS:
        return flat
    return flat[: _MAX_LABEL_CHARS - 1] + "…"


def _is_direct_call_expr(expr: ast.AST | None) -> bool:
    if isinstance(expr, ast.Await):
        expr = expr.value
    return isinstance(expr, ast.Call)


def _is_chained_call_expr(expr: ast.AST | None) -> bool:
    if isinstance(expr, ast.Await):
        expr = expr.value
    return (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and isinstance(expr.func.value, ast.Call)
    )


def _stmt_label(
    stmt: ast.stmt,
    rhs: ast.AST | None,
    assigned: list[str],
    callee: str,
    args: str,
) -> str:
    if callee:
        if assigned and not _is_direct_call_expr(rhs):
            return _compact_label(f"{callee}{args}  [in {', '.join(assigned)}]")
        if assigned and _is_chained_call_expr(rhs):
            try:
                rhs_src = ast.unparse(rhs)  # type: ignore[arg-type]
                return _compact_label(f"{', '.join(assigned)} = {rhs_src}")
            except Exception:
                pass
        prefix = f"{', '.join(assigned)} = " if assigned else ""
        return _compact_label(f"{prefix}{callee}{args}")
    try:
        return _compact_label(ast.unparse(stmt))
    except Exception:
        return _compact_label("step")


def _extract_stmt_steps(
    stmt: ast.stmt,
    ep_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    scanner: _BodyScanner,
    next_num: int,
) -> list[_RawStep]:
    """Convert one statement into zero, one, or multiple `_RawStep`s."""
    scanner.calls.clear()
    scanner.artifacts.clear()
    scanner.visit(stmt)

    assigned, rhs, mutated = _extract_assign_parts(stmt)
    used = sorted(set(_loaded_names(rhs if rhs is not None else stmt)) | set(mutated))
    effective_assigned = assigned or mutated
    reads = sorted({a.path for a in scanner.artifacts if a.mode == "read"})
    writes = sorted({a.path for a in scanner.artifacts if a.mode == "write"})

    resolved_calls = [
        (c, resolved.call_target_map.get((ep_node.id, c.line, c.callee_expr)))
        for c in scanner.calls
    ]
    significant = [(c, tid) for c, tid in resolved_calls if tid is not None or c.parallel]

    if not significant and not reads and not writes:
        return []

    gather_calls = [(c, tid) for c, tid in significant if c.parallel_kind.startswith("asyncio.")]
    if len(gather_calls) >= 2:
        steps: list[_RawStep] = []
        for idx, (call, tid) in enumerate(gather_calls):
            step_assigned = (
                [assigned[idx]]
                if len(assigned) == len(gather_calls)
                else (assigned if idx == 0 else [])
            )
            num = next_num + idx
            steps.append(
                _RawStep(
                    id=f"S{num}",
                    num=num,
                    label=_stmt_label(stmt, rhs, step_assigned, call.callee_expr, call.args_text),
                    callee_name=call.callee_expr,
                    target_node_id=tid,
                    args=call.args_text,
                    assigned_vars=step_assigned,
                    used_vars=list(call.arg_names),
                    reads=reads if idx == 0 else [],
                    writes=writes if idx == 0 else [],
                    line=call.line,
                    section=call.section,
                    parallel=True,
                    parallel_kind=call.parallel_kind,
                )
            )
        return steps

    if significant:
        chosen_call, chosen_tid = next(
            ((c, tid) for c, tid in significant if tid is not None), significant[0]
        )
        is_container_assign = bool(effective_assigned) and not _is_direct_call_expr(rhs)
        step_used = _call_used_vars(chosen_call) if is_container_assign else used
        return [
            _RawStep(
                id=f"S{next_num}",
                num=next_num,
                label=_stmt_label(
                    stmt, rhs, effective_assigned, chosen_call.callee_expr, chosen_call.args_text
                ),
                callee_name=chosen_call.callee_expr,
                target_node_id=chosen_tid,
                args=chosen_call.args_text,
                assigned_vars=effective_assigned,
                used_vars=step_used,
                reads=reads,
                writes=writes,
                line=chosen_call.line,
                section=chosen_call.section,
                parallel=any(c.parallel for c, _ in significant),
                parallel_kind=next((c.parallel_kind for c, _ in significant if c.parallel), ""),
                assigned_in_container=is_container_assign,
            )
        ]

    via = scanner.artifacts[0].via if scanner.artifacts else "io"
    return [
        _RawStep(
            id=f"S{next_num}",
            num=next_num,
            label=_stmt_label(stmt, rhs, effective_assigned, "", ""),
            callee_name=via,
            target_node_id=None,
            args=", ".join(reads + writes),
            assigned_vars=effective_assigned,
            used_vars=used,
            reads=reads,
            writes=writes,
            line=stmt.lineno,
            section=finfo.sections.get(stmt.lineno, ""),
            parallel=False,
            parallel_kind="",
        )
    ]


def _propagate_non_step_assign(stmt: ast.stmt, last_def: dict[str, set[str]]) -> None:
    """Propagate upstream step dependencies through simple non-call assignments."""
    assigned, rhs, mutated = _extract_assign_parts(stmt)
    targets = assigned or mutated
    if not targets or rhs is None:
        return
    upstream: set[str] = set()
    for name in _loaded_names(rhs) + mutated:
        upstream.update(last_def.get(name, ()))
    for var in targets:
        if upstream:
            last_def[var] = set(upstream)
        else:
            last_def.pop(var, None)


def _record_step_links(
    step: _RawStep,
    last_def: dict[str, set[str]],
    last_write: dict[str, set[str]],
    edges_map: dict[tuple[str, str], set[str]],
) -> None:
    for var in step.used_vars:
        for src_id in last_def.get(var, ()):
            if src_id != step.id:
                edges_map.setdefault((src_id, step.id), set()).add(var)
    for path_str in step.reads:
        for src_id in last_write.get(path_str, ()):
            if src_id != step.id:
                edges_map.setdefault((src_id, step.id), set()).add(f"file:{Path(path_str).name}")


def _link_step_dependencies(
    stmts: list[ast.stmt],
    ep_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    start_num: int = 1,
) -> tuple[list[_RawStep], list[dict]]:
    """Build step nodes and def-use / artifact edges across flattened statements."""
    last_def: dict[str, set[str]] = {}
    last_write: dict[str, set[str]] = {}
    raw_steps: list[_RawStep] = []
    edges_map: dict[tuple[str, str], set[str]] = {}
    scanner = _BodyScanner(
        finfo.constants,
        finfo.sections,
        initial_var_classes=finfo.var_classes,
    )
    next_num = start_num

    for stmt in stmts:
        produced = _extract_stmt_steps(stmt, ep_node, finfo, resolved, scanner, next_num)
        if not produced:
            _propagate_non_step_assign(stmt, last_def)
            continue
        next_num += len(produced)
        for step in produced:
            raw_steps.append(step)
            _record_step_links(step, last_def, last_write, edges_map)
        for step in produced:
            for var in step.assigned_vars:
                last_def[var] = {step.id}
            for path_str in step.writes:
                last_write[path_str] = {step.id}

    edges_out = [
        {"f": src, "t": dst, "vars": sorted(reasons)}
        for (src, dst), reasons in sorted(
            edges_map.items(),
            key=lambda item: (id_sort_key(item[0][0]), id_sort_key(item[0][1])),
        )
    ]
    return raw_steps, edges_out


def _transitive_reduce(step_ids: list[str], edges: list[dict]) -> list[dict]:
    """Drop transitive shortcut edges `u -> w` when a longer path `u -> ... -> w` exists."""
    if not edges:
        return []
    _, children = adjacency(step_ids, [(e["f"], e["t"]) for e in edges])

    def reaches_indirect(start: str, target: str) -> bool:
        stack = [c for c in children[start] if c != target]
        seen: set[str] = {start}
        while stack:
            cur = stack.pop()
            if cur == target:
                return True
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(children[cur])
        return False

    return [e for e in edges if not reaches_indirect(e["f"], e["t"])]


def _unwrap_main_delegate(
    ep_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
) -> tuple[CodeNode, str]:
    """If `__main__` simply delegates to one local function (e.g. `main()`), unwrap it."""
    if ep_node.trigger != "main":
        return ep_node, ""
    flat = _flatten_stmts(ep_node.body_stmts)
    steps, _ = _link_step_dependencies(flat, ep_node, finfo, resolved)
    if len(steps) != 1 or not steps[0].target_node_id:
        return ep_node, ""
    target = node_by_id.get(steps[0].target_node_id)
    if target is None or target.file_id != ep_node.file_id or not target.body_stmts:
        return ep_node, ""
    return target, target.name


def _is_expandable_phase(
    target: CodeNode | None,
    exec_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
) -> bool:
    if (
        target is None
        or target.file_id != exec_node.file_id
        or target.kind != "function"
        or target.id == exec_node.id
        or not target.body_stmts
    ):
        return False
    is_rec = any(
        resolved.call_target_map.get((target.id, c.line, c.callee_expr)) == target.id
        for c in target.source_calls
    )
    if is_rec:
        return False
    inner, _ = _link_step_dependencies(_flatten_stmts(target.body_stmts), target, finfo, resolved)
    return len(inner) >= 1


def _find_phase_targets(
    steps: list[_RawStep],
    exec_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
) -> dict[str, CodeNode]:
    phase_targets: dict[str, CodeNode] = {}
    seen_target_ids: set[str] = set()
    for step in steps:
        tid = step.target_node_id
        if not tid or tid in seen_target_ids:
            continue
        target = node_by_id.get(tid)
        if _is_expandable_phase(target, exec_node, finfo, resolved):
            assert target is not None
            phase_targets[step.id] = target
            seen_target_ids.add(tid)
    return phase_targets


def _expand_local_phases(
    steps: list[_RawStep],
    raw_edges: list[dict],
    exec_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
) -> tuple[list[_RawStep], list[dict]]:
    """Expand local phase functions into stage-grouped substeps when no sections exist."""
    if exec_node.kind == "notebook" or any(s.section for s in steps):
        return steps, raw_edges

    phase_targets = _find_phase_targets(steps, exec_node, finfo, resolved, node_by_id)
    if len(phase_targets) < 2:
        return steps, raw_edges

    new_steps: list[_RawStep] = []
    step_entries: dict[str, list[str]] = {}
    step_exits: dict[str, list[str]] = {}
    edge_vars: dict[tuple[str, str], set[str]] = {}
    next_num = 1

    for step in steps:
        target = phase_targets.get(step.id)
        if target is not None:
            inner, inner_edges = _link_step_dependencies(
                _flatten_stmts(target.body_stmts), target, finfo, resolved, start_num=next_num
            )
            new_steps.extend(replace(s, section=target.name) for s in inner)
            for edge in inner_edges:
                edge_vars.setdefault((edge["f"], edge["t"]), set()).update(edge["vars"])
            step_entries[step.id] = [inner[0].id]
            step_exits[step.id] = [inner[-1].id]
            next_num += len(inner)
        else:
            sid = f"S{next_num}"
            new_steps.append(
                replace(step, id=sid, num=next_num, section=step.callee_name or "Setup")
            )
            step_entries[step.id] = [sid]
            step_exits[step.id] = [sid]
            next_num += 1

    for edge in raw_edges:
        for s_id in step_exits.get(edge["f"], ()):
            for d_id in step_entries.get(edge["t"], ()):
                if s_id != d_id:
                    edge_vars.setdefault((s_id, d_id), set()).update(edge["vars"])

    merged_edges = [
        {"f": src, "t": dst, "vars": sorted(reasons)}
        for (src, dst), reasons in sorted(
            edge_vars.items(),
            key=lambda item: (id_sort_key(item[0][0]), id_sort_key(item[0][1])),
        )
    ]
    return new_steps, merged_edges


def _group_stages(step_dicts: list[dict]) -> list[dict]:
    """Group consecutive steps by source section into stage step ID lists."""
    if not step_dicts:
        return []
    runs: list[tuple[str, list[str]]] = []
    for step in step_dicts:
        sec = step["section"]
        if runs and runs[-1][0] == sec:
            runs[-1][1].append(step["id"])
        else:
            runs.append((sec, [step["id"]]))

    return [
        {"title": title, "stepCount": len(step_ids), "stepIds": step_ids}
        for title, step_ids in runs
    ]


def _serialize_standard_flow(
    node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
) -> tuple[list[dict], list[dict], list[dict], str, str]:
    exec_node, delegated_to = _unwrap_main_delegate(node, finfo, resolved, node_by_id)
    flat = _flatten_stmts(exec_node.body_stmts)
    steps, raw_edges = _link_step_dependencies(flat, exec_node, finfo, resolved)
    steps, raw_edges = _expand_local_phases(
        steps, raw_edges, exec_node, finfo, resolved, node_by_id
    )
    step_ids = [s.id for s in steps]
    reduced_edges = _transitive_reduce(step_ids, raw_edges)

    num_by_id = {s.id: s.num for s in steps}
    deps_by_target: dict[str, list[dict]] = {}
    for edge in reduced_edges:
        deps_by_target.setdefault(edge["t"], []).append(
            {
                "stepId": edge["f"],
                "stepNum": num_by_id[edge["f"]],
                "vars": edge["vars"],
            }
        )

    step_dicts = [
        {
            "id": s.id,
            "num": s.num,
            "label": s.label,
            "calleeName": s.callee_name,
            "targetNodeId": s.target_node_id,
            "args": s.args,
            "assignedVars": s.assigned_vars,
            "reads": s.reads,
            "writes": s.writes,
            "line": s.line,
            "section": s.section,
            "parallel": s.parallel,
            "parallelKind": s.parallel_kind,
            "assignedInContainer": s.assigned_in_container,
            "directDeps": deps_by_target.get(s.id, []),
        }
        for s in steps
    ]
    return step_dicts, reduced_edges, _group_stages(step_dicts), "stages", delegated_to


def _compose_flow_dict(
    node: CodeNode,
    step_dicts: list[dict],
    reduced_edges: list[dict],
    stages: list[dict],
    stage_kind: str,
    delegated_to: str,
) -> dict:
    if node.trigger == "dag":
        display_title = node.route_label or f"DAG {node.name}"
    elif node.route_label:
        display_title = node.route_label
    elif delegated_to:
        display_title = f"{node.name} → {delegated_to}"
    else:
        display_title = node.name

    return {
        "entrypointId": node.id,
        "name": node.name,
        "displayTitle": display_title,
        "kind": node.kind,
        "trigger": node.trigger,
        "routeLabel": node.route_label,
        "delegatedTo": delegated_to,
        "file": node.file,
        "line": node.line,
        "signature": node.signature,
        "params": node.params,
        "docstring": node.docstring,
        "stageKind": stage_kind,
        "stages": stages,
        "steps": step_dicts,
        "edges": reduced_edges,
    }


def build_stepflows(resolved: ResolvedProject) -> list[dict]:
    """Build per-entrypoint sequential Step Flow walkthroughs and stages."""
    file_by_id = {
        f["id"]: finfo for f, finfo in zip(resolved.files, resolved.file_infos, strict=True)
    }
    node_by_id = {n.id: n for n in resolved.nodes}
    flows: list[dict] = []
    absorbed_ep_ids: set[str] = set()
    handled_ids: set[str] = set()

    for node in resolved.nodes:
        if not node.has_stepflow or node.trigger != "dag":
            continue
        finfo = file_by_id[node.file_id]
        dag_res = dagflow.build_dag_flow(
            node,
            finfo,
            file_by_id,
            resolved,
            node_by_id,
            _flatten_stmts,
            _link_step_dependencies,
            _transitive_reduce,
            _unwrap_main_delegate,
        )
        if dag_res is not None:
            step_dicts, reduced_edges, stages, stage_kind, absorbed = dag_res
            absorbed_ep_ids.update(absorbed)
            handled_ids.add(node.id)
            flows.append(
                _compose_flow_dict(node, step_dicts, reduced_edges, stages, stage_kind, "")
            )

    for node in resolved.nodes:
        if not node.has_stepflow or node.id in handled_ids or node.id in absorbed_ep_ids:
            continue
        finfo = file_by_id[node.file_id]
        step_dicts, reduced_edges, stages, stage_kind, delegated_to = _serialize_standard_flow(
            node, finfo, resolved, node_by_id
        )
        flows.append(
            _compose_flow_dict(node, step_dicts, reduced_edges, stages, stage_kind, delegated_to)
        )

    flows.sort(key=lambda f: id_sort_key(f["entrypointId"]))
    return flows
