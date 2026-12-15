"""Per-entrypoint sequential Step Flow & stage extraction.

Strictly downstream of `astparse.py` and `resolve.py`. For each non-DAG entrypoint
(`notebook`, `__main__`, bare script, CLI command, API route), unwraps trivial
`__main__ -> main()` delegates, flattens statements in source order, expands
depth-1 callback closures, groups steps into execution stages/phases, and builds
transitive-reduced def-use and artifact dependencies.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path

from astparse import (
    BodyScanner,
    CallSite,
    FileInfo,
    collect_load_names,
    iter_child_stmt_blocks,
    param_var_classes,
    target_names,
)
from resolve import CodeNode, ResolvedProject, adjacency, id_sort_key

_MAX_LABEL_CHARS = 88
_AUTHOR_NUM_RE = re.compile(r"^\d+[.)]\s+")


def _display_section(section: str) -> str:
    """Strip leading author numbering (`1. `, `2) `) from a section heading for display."""
    raw = section.strip()
    if not raw:
        return ""
    stripped = _AUTHOR_NUM_RE.sub("", raw).strip()
    return stripped or raw


@dataclass
class RawStep:
    """One sequential call/I/O step extracted from an entrypoint or helper body."""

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
    phase_id: str = ""
    phase_title: str = ""
    phase_anchor_step_id: str | None = None
    nested_in_step_id: str | None = None
    via_scope: str = ""


@dataclass
class _StepLinkCtx:
    """Mutable state threaded across statement-to-step linking in one scope."""

    ep_node: CodeNode
    finfo: FileInfo
    resolved: ResolvedProject
    scanner: BodyScanner
    last_def: dict[str, set[str]] = field(default_factory=dict)
    last_write: dict[str, set[str]] = field(default_factory=dict)
    edges_map: dict[tuple[str, str], set[str]] = field(default_factory=dict)
    raw_steps: list[RawStep] = field(default_factory=list)
    next_num: int = 1


def compact_label(text: str) -> str:
    """Normalize whitespace and bound a step label length cleanly."""
    flat = " ".join(text.split())
    return flat if len(flat) <= _MAX_LABEL_CHARS else flat[: _MAX_LABEL_CHARS - 1] + "…"


def _call_used_vars(call: CallSite) -> list[str]:
    names = set(call.arg_names)
    if call.attr_chain:
        names.add(call.attr_chain[0])
    return sorted(names)


def _header_stmts(stmt: ast.stmt) -> list[ast.stmt]:
    """Emit header expressions (`with`, `for`, `if`, `while`, `match`) before their child blocks."""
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
        assign = ast.Assign(targets=[stmt.target], value=stmt.iter)
        return [ast.copy_location(assign, stmt.iter)]
    if isinstance(stmt, (ast.If, ast.While)):
        return [ast.copy_location(ast.Expr(value=stmt.test), stmt.test)]
    if isinstance(stmt, ast.Match):
        return [ast.copy_location(ast.Expr(value=stmt.subject), stmt.subject)]
    return []


def _flatten_stmts(stmts: list[ast.stmt]) -> list[ast.stmt]:
    """Flatten compound control blocks in source order without entering nested defs/classes."""
    flat: list[ast.stmt] = []
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        blocks = iter_child_stmt_blocks(stmt)
        if blocks:
            flat.extend(_header_stmts(stmt))
            for block in blocks:
                flat.extend(_flatten_stmts(block))
        else:
            flat.append(stmt)
    return flat


def _mutated_names(target: ast.AST) -> list[str]:
    if isinstance(target, (ast.Subscript, ast.Attribute)):
        cur: ast.AST = target.value
        while isinstance(cur, (ast.Subscript, ast.Attribute)):
            cur = cur.value
        return [cur.id] if isinstance(cur, ast.Name) else []
    return []


def _extract_assign_parts(stmt: ast.stmt) -> tuple[list[str], ast.AST | None, list[str]]:
    if isinstance(stmt, ast.Assign):
        assigned: list[str] = []
        mutated: list[str] = []
        for tgt in stmt.targets:
            assigned.extend(target_names(tgt))
            mutated.extend(_mutated_names(tgt))
        return assigned, stmt.value, mutated
    if isinstance(stmt, ast.AnnAssign):
        return target_names(stmt.target), stmt.value, _mutated_names(stmt.target)
    if isinstance(stmt, ast.AugAssign):
        names = target_names(stmt.target) or _mutated_names(stmt.target)
        return names, stmt.value, names
    if isinstance(stmt, ast.Expr):
        return [], stmt.value, []
    return [], None, []


def _loaded_names(node: ast.AST | None) -> list[str]:
    return list(collect_load_names([node])) if node is not None else []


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


def _stmt_label(stmt: ast.stmt, rhs: ast.AST | None, assigned: list[str], callee: str, args: str) -> str:
    if callee:
        if assigned and not _is_direct_call_expr(rhs):
            return compact_label(f"{callee}{args}  [in {', '.join(assigned)}]")
        if assigned and _is_chained_call_expr(rhs):
            try:
                rhs_src = ast.unparse(rhs)  # type: ignore[arg-type]
                return compact_label(f"{', '.join(assigned)} = {rhs_src}")
            except Exception:
                pass
        prefix = f"{', '.join(assigned)} = " if assigned else ""
        return compact_label(f"{prefix}{callee}{args}")
    try:
        return compact_label(ast.unparse(stmt))
    except Exception:
        return compact_label("step")


def _build_gather_steps(
    stmt: ast.stmt,
    rhs: ast.AST | None,
    assigned: list[str],
    gather_calls: list[tuple[CallSite, str | None]],
    reads_set: set[str],
    writes_set: set[str],
    resolved: ResolvedProject,
    next_num: int,
) -> list[RawStep]:
    steps: list[RawStep] = []
    for idx, (call, tid) in enumerate(gather_calls):
        step_assigned = (
            [assigned[idx]] if len(assigned) == len(gather_calls) else (assigned if idx == 0 else [])
        )
        t_reads, t_writes = resolved.node_all_artifacts.get(tid, (set(), set())) if tid else (set(), set())
        step_reads = sorted((reads_set if idx == 0 else set()) | t_reads)
        step_writes = sorted((writes_set if idx == 0 else set()) | t_writes)
        num = next_num + idx
        steps.append(
            RawStep(
                id=f"S{num}",
                num=num,
                label=_stmt_label(stmt, rhs, step_assigned, call.callee_expr, call.args_text),
                callee_name=call.callee_expr,
                target_node_id=tid,
                args=call.args_text,
                assigned_vars=step_assigned,
                used_vars=_call_used_vars(call),
                reads=step_reads,
                writes=step_writes,
                line=call.line,
                section=call.section,
                parallel=True,
                parallel_kind=call.parallel_kind,
            )
        )
    return steps


def _extract_stmt_steps(
    stmt: ast.stmt,
    ep_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    scanner: BodyScanner,
    next_num: int,
) -> list[RawStep]:
    """Convert one statement into zero, one, or multiple `RawStep`s."""
    scanner.calls.clear()
    scanner.artifacts.clear()
    scanner.data_io_calls.clear()
    scanner.visit(stmt)

    assigned, rhs, mutated = _extract_assign_parts(stmt)
    used = sorted(set(_loaded_names(rhs if rhs is not None else stmt)) | set(mutated))
    effective_assigned = assigned or mutated
    reads_set = {a.path for a in scanner.artifacts if a.mode == "read"}
    writes_set = {a.path for a in scanner.artifacts if a.mode == "write"}
    end_ln = stmt.end_lineno or stmt.lineno
    for ln in range(stmt.lineno, end_ln + 1):
        for art_mode, art_key in resolved.node_artifacts_by_line.get((ep_node.id, ln), ()):
            (reads_set if art_mode == "read" else writes_set).add(art_key)
    reads, writes = sorted(reads_set), sorted(writes_set)

    resolved_calls = [
        (c, resolved.call_target_map.get((ep_node.id, c.line, c.callee_expr))) for c in scanner.calls
    ]
    significant = [(c, tid) for c, tid in resolved_calls if tid is not None or c.parallel]
    if not significant and not reads and not writes:
        return []

    gather_calls = [(c, tid) for c, tid in significant if c.parallel_kind.startswith("asyncio.")]
    if len(gather_calls) >= 2:
        return _build_gather_steps(stmt, rhs, assigned, gather_calls, reads_set, writes_set, resolved, next_num)

    if significant:
        chosen_call, chosen_tid = next(((c, tid) for c, tid in significant if tid is not None), significant[0])
        if chosen_tid and chosen_tid in resolved.node_all_artifacts:
            t_reads, t_writes = resolved.node_all_artifacts[chosen_tid]
            reads, writes = sorted(reads_set | t_reads), sorted(writes_set | t_writes)
        is_par = any(c.parallel for c, _ in significant) or (
            chosen_tid is not None and chosen_tid in resolved.parallel_helpers
        )
        p_kind = next((c.parallel_kind for c, _ in significant if c.parallel), "")
        if not p_kind and chosen_tid is not None and chosen_tid in resolved.parallel_helpers:
            kinds = resolved.parallel_helpers[chosen_tid]
            p_kind = kinds[0] if kinds else "parallel"
        is_container_assign = bool(effective_assigned) and not _is_direct_call_expr(rhs)
        step_used = _call_used_vars(chosen_call) if is_container_assign else used
        return [
            RawStep(
                id=f"S{next_num}",
                num=next_num,
                label=_stmt_label(stmt, rhs, effective_assigned, chosen_call.callee_expr, chosen_call.args_text),
                callee_name=chosen_call.callee_expr,
                target_node_id=chosen_tid,
                args=chosen_call.args_text,
                assigned_vars=effective_assigned,
                used_vars=step_used,
                reads=reads,
                writes=writes,
                line=chosen_call.line,
                section=chosen_call.section,
                parallel=is_par,
                parallel_kind=p_kind,
                assigned_in_container=is_container_assign,
            )
        ]

    via = scanner.artifacts[0].via if scanner.artifacts else (scanner.data_io_calls[0].via if scanner.data_io_calls else "io")
    return [
        RawStep(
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
    step: RawStep,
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


def _collect_local_closures(
    stmts: list[ast.stmt],
    file_id: str,
    standalone_defs: set[tuple[str, int, str]],
) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    closures: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if (file_id, stmt.lineno, stmt.name) not in standalone_defs:
                closures[stmt.name] = stmt
            continue
        if isinstance(stmt, ast.ClassDef):
            continue
        for block in iter_child_stmt_blocks(stmt):
            closures.update(_collect_local_closures(block, file_id, standalone_defs))
    return closures


def _extract_arg_closure_names(
    expr: ast.AST, closures: dict[str, ast.FunctionDef | ast.AsyncFunctionDef]
) -> list[str]:
    candidates: list[ast.AST] = []
    if isinstance(expr, ast.Name):
        candidates = [expr]
    elif isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
        candidates = list(expr.elts)
    elif isinstance(expr, ast.Dict):
        candidates = [v for v in expr.values if v is not None]
    elif isinstance(expr, ast.Lambda) and isinstance(expr.body, ast.Call):
        candidates = [expr.body.func]
    return [c.id for c in candidates if isinstance(c, ast.Name) and c.id in closures]


def _referenced_closures(
    stmt: ast.stmt, closures: dict[str, ast.FunctionDef | ast.AsyncFunctionDef]
) -> list[str]:
    calls = sorted(
        (n for n in ast.walk(stmt) if isinstance(n, ast.Call)),
        key=lambda c: (c.lineno, c.col_offset),
    )
    found: list[str] = []
    seen: set[str] = set()
    for call in calls:
        for expr in (*call.args, *(kw.value for kw in call.keywords)):
            for name in _extract_arg_closure_names(expr, closures):
                if name not in seen:
                    seen.add(name)
                    found.append(name)
    return found


def _closure_param_names(args: ast.arguments) -> set[str]:
    names = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    if args.vararg:
        names.add(args.vararg.arg)
    if args.kwarg:
        names.add(args.kwarg.arg)
    return names


def _expand_closure_steps(
    parent_step: RawStep,
    closure_def: ast.FunctionDef | ast.AsyncFunctionDef,
    pre_last_def: dict[str, set[str]],
    pre_last_write: dict[str, set[str]],
    ctx: _StepLinkCtx,
) -> list[RawStep]:
    """Emit depth-1 nested steps for a local closure passed as a callback argument."""
    shadowed = _closure_param_names(closure_def.args)
    nested_last_def = {k: set(v) for k, v in pre_last_def.items() if k not in shadowed}
    nested_last_write = {k: set(v) for k, v in pre_last_write.items()}
    child_scanner = BodyScanner(
        ctx.scanner.constants,
        ctx.finfo.sections,
        initial_var_classes={**ctx.scanner.var_classes, **param_var_classes(closure_def.args)},
        current_scope=closure_def.name,
    )
    nested_steps: list[RawStep] = []
    for c_stmt in _flatten_stmts(closure_def.body):
        c_produced = _extract_stmt_steps(c_stmt, ctx.ep_node, ctx.finfo, ctx.resolved, child_scanner, ctx.next_num)
        if not c_produced:
            _propagate_non_step_assign(c_stmt, nested_last_def)
            continue
        ctx.next_num += len(c_produced)
        for c_step in c_produced:
            tagged = replace(
                c_step,
                section=parent_step.section or c_step.section,
                nested_in_step_id=parent_step.id,
                via_scope=closure_def.name,
                parallel=c_step.parallel or parent_step.parallel,
                parallel_kind=c_step.parallel_kind or (parent_step.parallel_kind if parent_step.parallel else ""),
            )
            nested_steps.append(tagged)
            _record_step_links(tagged, nested_last_def, nested_last_write, ctx.edges_map)
        for c_step in c_produced:
            for var in c_step.assigned_vars:
                nested_last_def[var] = {c_step.id}
            for path_str in c_step.writes:
                nested_last_write[path_str] = {c_step.id}
    return nested_steps


def _emit_nested_for_stmt(
    stmt: ast.stmt,
    produced: list[RawStep],
    local_closures: dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
    pre_last_def: dict[str, set[str]],
    pre_last_write: dict[str, set[str]],
    ctx: _StepLinkCtx,
) -> None:
    refs = _referenced_closures(stmt, local_closures)
    if not refs:
        return
    for parent in produced:
        parent_refs = refs if len(produced) == 1 else [r for r in refs if r in parent.used_vars]
        for ref_name in parent_refs:
            ctx.raw_steps.extend(
                _expand_closure_steps(parent, local_closures[ref_name], pre_last_def, pre_last_write, ctx)
            )


def _link_step_dependencies(
    stmts: list[ast.stmt],
    ep_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    start_num: int = 1,
    local_closures: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] | None = None,
) -> tuple[list[RawStep], list[dict]]:
    """Build step nodes and def-use / artifact edges across flattened statements."""
    ctx = _StepLinkCtx(
        ep_node=ep_node,
        finfo=finfo,
        resolved=resolved,
        scanner=BodyScanner(finfo.constants, finfo.sections, initial_var_classes=finfo.var_classes),
        next_num=start_num,
    )
    for stmt in stmts:
        produced = _extract_stmt_steps(stmt, ep_node, finfo, resolved, ctx.scanner, ctx.next_num)
        if not produced:
            _propagate_non_step_assign(stmt, ctx.last_def)
            continue
        ctx.next_num += len(produced)
        pre_last_def = {k: set(v) for k, v in ctx.last_def.items()}
        pre_last_write = {k: set(v) for k, v in ctx.last_write.items()}
        for step in produced:
            ctx.raw_steps.append(step)
            _record_step_links(step, ctx.last_def, ctx.last_write, ctx.edges_map)
        for step in produced:
            for var in step.assigned_vars:
                ctx.last_def[var] = {step.id}
            for path_str in step.writes:
                ctx.last_write[path_str] = {step.id}
        if local_closures:
            _emit_nested_for_stmt(stmt, produced, local_closures, pre_last_def, pre_last_write, ctx)

    edges_out = [
        {"f": src, "t": dst, "vars": sorted(reasons)}
        for (src, dst), reasons in sorted(
            ctx.edges_map.items(),
            key=lambda item: (id_sort_key(item[0][0]), id_sort_key(item[0][1])),
        )
    ]
    return ctx.raw_steps, edges_out


def transitive_reduce(step_ids: list[str], edges: list[dict]) -> list[dict]:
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
            if cur not in seen:
                seen.add(cur)
                stack.extend(children[cur])
        return False

    return [e for e in edges if not reaches_indirect(e["f"], e["t"])]


def _is_local_delegate_target(target: CodeNode | None, ep_node: CodeNode) -> bool:
    return (
        target is not None
        and target.file_id == ep_node.file_id
        and target.id != ep_node.id
        and (target.kind == "function" or target.trigger == "cli")
    )


def unwrap_main_delegate(
    ep_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
) -> tuple[CodeNode, str]:
    """Unwrap `__main__` when its sole same-file function call is the terminal resolved step."""
    if ep_node.trigger != "main":
        return ep_node, ""
    flat = _flatten_stmts(ep_node.body_stmts)
    steps, _ = _link_step_dependencies(flat, ep_node, finfo, resolved)
    resolved_steps = [s for s in steps if s.target_node_id]
    if not resolved_steps:
        return ep_node, ""
    local_steps = [
        s for s in resolved_steps if _is_local_delegate_target(node_by_id.get(s.target_node_id or ""), ep_node)
    ]
    if len(local_steps) != 1 or local_steps[0].id != resolved_steps[-1].id:
        return ep_node, ""
    target = node_by_id.get(local_steps[0].target_node_id or "")
    return (target, target.name) if (target is not None and target.body_stmts) else (ep_node, "")


def _use_explicit_sections(steps: list[RawStep]) -> bool:
    return len({s.section for s in steps if s.section}) >= 2


def _split_section_runs(steps: list[RawStep], use_sections: bool) -> list[tuple[str, list[RawStep]]]:
    if not use_sections:
        return [("", list(steps))] if steps else []
    runs: list[tuple[str, list[RawStep]]] = []
    for step in steps:
        if runs and runs[-1][0] == step.section:
            runs[-1][1].append(step)
        else:
            runs.append((step.section, [step]))
    return runs


def _step_target_key(step: RawStep) -> tuple[str | None, str]:
    return (step.target_node_id, "" if step.target_node_id else step.callee_name)


def _target_file_id(step: RawStep, node_by_id: dict[str, CodeNode]) -> str:
    target = node_by_id.get(step.target_node_id) if step.target_node_id else None
    return target.file_id if target is not None else ""


def _can_merge_repeated(phases: list[tuple[list[RawStep], str, bool]], step: RawStep, has_nested: set[str]) -> bool:
    if not phases or step.parallel or step.id in has_nested:
        return False
    prev_steps = phases[-1][0]
    if prev_steps[0].parallel or prev_steps[0].id in has_nested:
        return False
    key = _step_target_key(step)
    return all(_step_target_key(st) == key for st in prev_steps)


def _append_step_or_merge(
    phases: list[tuple[list[RawStep], str, bool]],
    step: RawStep,
    *,
    claimable: bool,
    has_nested: set[str],
) -> None:
    if _can_merge_repeated(phases, step, has_nested):
        prev_steps, prev_anchor, _ = phases[-1]
        prev_steps.append(step)
        phases[-1] = (prev_steps, prev_anchor, False)
    else:
        phases.append(([step], step.id, claimable))


def _absorb_same_file_prefix(
    phases: list[tuple[list[RawStep], str, bool]], anchor: RawStep, deps_of: dict[str, set[str]]
) -> list[RawStep]:
    needed = set(deps_of.get(anchor.id, ()))
    absorbed_rev: list[RawStep] = []
    while phases:
        prev_steps, _, claimable = phases[-1]
        if not claimable or prev_steps[0].id not in needed:
            break
        phases.pop()
        absorbed_rev.append(prev_steps[0])
        needed.update(deps_of.get(prev_steps[0].id, ()))
    absorbed_rev.reverse()
    return absorbed_rev


def _segment_unsectioned_run(
    run: list[RawStep],
    deps_of: dict[str, set[str]],
    exec_file_id: str,
    node_by_id: dict[str, CodeNode],
    has_nested: set[str],
) -> list[tuple[list[RawStep], str | None, str]]:
    phases: list[tuple[list[RawStep], str, bool]] = []
    for step in run:
        tfid = _target_file_id(step, node_by_id)
        if step.parallel:
            phases.append(([step], step.id, False))
        elif tfid and tfid != exec_file_id:
            absorbed = _absorb_same_file_prefix(phases, step, deps_of)
            if absorbed:
                phases.append(([*absorbed, step], step.id, False))
            else:
                _append_step_or_merge(phases, step, claimable=False, has_nested=has_nested)
        elif tfid == exec_file_id:
            _append_step_or_merge(phases, step, claimable=step.id not in has_nested, has_nested=has_nested)
        else:
            _append_step_or_merge(phases, step, claimable=False, has_nested=has_nested)
    return [(p_steps, anchor_id, p_steps[-1].callee_name) for p_steps, anchor_id, _ in phases]


def _section_phase_anchor(run: list[RawStep], exec_file_id: str, node_by_id: dict[str, CodeNode]) -> str | None:
    if len(run) == 1:
        return run[0].id
    last_fid = _target_file_id(run[-1], node_by_id)
    if (
        last_fid
        and last_fid != exec_file_id
        and not run[-1].parallel
        and all(_target_file_id(s, node_by_id) == exec_file_id and not s.parallel for s in run[:-1])
    ):
        return run[-1].id
    return None


def _partition_nested_steps(steps: list[RawStep]) -> tuple[list[RawStep], dict[str, list[RawStep]]]:
    top_steps: list[RawStep] = []
    children_by_parent: dict[str, list[RawStep]] = {}
    for step in steps:
        if step.nested_in_step_id:
            children_by_parent.setdefault(step.nested_in_step_id, []).append(step)
        else:
            top_steps.append(step)
    return top_steps, children_by_parent


def _annotate_notebook_phase(
    top_steps: list[RawStep],
    children_by_parent: dict[str, list[RawStep]],
    title: str,
    phase_start: int,
) -> tuple[list[RawStep], int]:
    if not top_steps:
        return [], phase_start
    pid = f"P{phase_start}"
    annotated: list[RawStep] = []
    for step in top_steps:
        annotated.append(replace(step, phase_id=pid, phase_title=title, phase_anchor_step_id=None))
        for child in children_by_parent.get(step.id, ()):
            annotated.append(replace(child, phase_id=pid, phase_title=title, phase_anchor_step_id=None))
    return annotated, phase_start + 1


def _annotate_phases(
    steps: list[RawStep],
    reduced_edges: list[dict],
    exec_node: CodeNode,
    node_by_id: dict[str, CodeNode],
    phase_start: int = 1,
    *,
    collapse_same_file: bool = False,
) -> tuple[list[RawStep], int]:
    top_steps, children_by_parent = _partition_nested_steps(steps)
    if exec_node.kind == "notebook":
        return _annotate_notebook_phase(top_steps, children_by_parent, exec_node.name, phase_start)

    deps_of: dict[str, set[str]] = {}
    for edge in reduced_edges:
        deps_of.setdefault(edge["t"], set()).add(edge["f"])

    use_sections = _use_explicit_sections(top_steps)
    raw_phases: list[tuple[list[RawStep], str | None, str]] = []
    has_nested = set(children_by_parent)
    for sec_title, run in _split_section_runs(top_steps, use_sections):
        if sec_title:
            raw_phases.append((run, _section_phase_anchor(run, exec_node.file_id, node_by_id), sec_title))
        elif (
            collapse_same_file
            and not use_sections
            and not any(_target_file_id(s, node_by_id) not in {"", exec_node.file_id} for s in run)
        ):
            raw_phases.append((run, None, exec_node.name))
        else:
            raw_phases.extend(_segment_unsectioned_run(run, deps_of, exec_node.file_id, node_by_id, has_nested))

    annotated: list[RawStep] = []
    phase_num = phase_start
    for p_steps, anchor_id, title in raw_phases:
        pid = f"P{phase_num}"
        phase_num += 1
        for step in p_steps:
            annotated.append(replace(step, phase_id=pid, phase_title=title, phase_anchor_step_id=anchor_id))
            for child in children_by_parent.get(step.id, ()):
                annotated.append(replace(child, phase_id=pid, phase_title=title, phase_anchor_step_id=anchor_id))
    return annotated, phase_num


def build_body_steps(
    exec_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
    start_num: int = 1,
    phase_start: int = 1,
    *,
    collapse_same_file: bool = False,
) -> tuple[list[RawStep], list[dict], int]:
    """Flatten, link, transitive-reduce, and annotate spine phases for one body."""
    standalone_defs = {(n.file_id, n.line, n.name.rsplit(".", 1)[-1]) for n in node_by_id.values()}
    local_closures = _collect_local_closures(exec_node.body_stmts, exec_node.file_id, standalone_defs)
    flat = _flatten_stmts(exec_node.body_stmts)
    steps, raw_edges = _link_step_dependencies(
        flat, exec_node, finfo, resolved, start_num=start_num, local_closures=local_closures
    )
    reduced_edges = transitive_reduce([s.id for s in steps], raw_edges)
    annotated, next_phase = _annotate_phases(
        steps, reduced_edges, exec_node, node_by_id, phase_start=phase_start, collapse_same_file=collapse_same_file
    )
    return annotated, reduced_edges, next_phase


def _group_stages(step_dicts: list[dict]) -> list[dict]:
    if not step_dicts:
        return []
    runs: list[tuple[str, str, list[str]]] = []
    for step in step_dicts:
        key = step.get("phaseId") or step.get("section", "")
        title = step.get("phaseTitle") or step.get("section", "")
        if runs and runs[-1][0] == key:
            runs[-1][2].append(step["id"])
        else:
            runs.append((key, title, [step["id"]]))
    return [{"title": title, "stepCount": len(sids), "stepIds": sids} for _, title, sids in runs]


def serialize_step(
    s: RawStep,
    source_file_id: str,
    caller_node_id: str,
    deps: list[dict] | None = None,
    *,
    include_section_display: bool = False,
    section_override: str | None = None,
    condition: str = "",
) -> dict:
    """Convert one `RawStep` to its JSON payload dict."""
    section = s.section if section_override is None else section_override
    item: dict = {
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
        "section": section,
        "parallel": s.parallel,
        "parallelKind": s.parallel_kind,
        "assignedInContainer": s.assigned_in_container,
        "phaseId": s.phase_id,
        "phaseTitle": s.phase_title,
        "phaseAnchorStepId": s.phase_anchor_step_id,
        "nestedInStepId": s.nested_in_step_id,
        "viaScope": s.via_scope,
        "sourceFileId": source_file_id,
        "callerNodeId": caller_node_id,
        "directDeps": list(deps) if deps is not None else [],
    }
    if include_section_display:
        item["sectionDisplay"] = _display_section(section)
    if condition:
        item["condition"] = condition
    return item


def attach_direct_deps(step_dicts: list[dict], reduced_edges: list[dict]) -> None:
    """Populate `directDeps` on each serialized step dict from transitive-reduced edges."""
    num_by_id = {s["id"]: s["num"] for s in step_dicts}
    deps_by_target: dict[str, list[dict]] = {}
    for edge in reduced_edges:
        deps_by_target.setdefault(edge["t"], []).append(
            {"stepId": edge["f"], "stepNum": num_by_id[edge["f"]], "vars": edge["vars"]}
        )
    for sd in step_dicts:
        sd["directDeps"] = deps_by_target.get(sd["id"], [])


def _serialize_standard_flow(
    node: CodeNode, finfo: FileInfo, resolved: ResolvedProject, node_by_id: dict[str, CodeNode]
) -> tuple[list[dict], list[dict], list[dict], str, str]:
    exec_node, delegated_to = unwrap_main_delegate(node, finfo, resolved, node_by_id)
    steps, reduced_edges, _ = build_body_steps(exec_node, finfo, resolved, node_by_id, collapse_same_file=True)
    is_notebook = exec_node.kind == "notebook"
    top_steps = [s for s in steps if not s.nested_in_step_id]
    stage_kind = "stages" if (is_notebook or _use_explicit_sections(top_steps)) else "phases"

    step_dicts = [
        serialize_step(s, exec_node.file_id, exec_node.id, include_section_display=is_notebook)
        for s in steps
    ]
    attach_direct_deps(step_dicts, reduced_edges)
    stages = (
        [{"title": exec_node.name, "stepCount": len(step_dicts), "stepIds": [s["id"] for s in step_dicts]}]
        if is_notebook
        else _group_stages(step_dicts)
    )
    return step_dicts, reduced_edges, stages, stage_kind, delegated_to


def compose_flow_dict(
    node: CodeNode,
    step_dicts: list[dict],
    reduced_edges: list[dict],
    stages: list[dict],
    stage_kind: str,
    delegated_to: str,
    stage_edges: list[dict] | None = None,
) -> dict:
    """Assemble the serialized Step Flow dict for one entrypoint."""
    if node.trigger == "dag":
        display_title = node.route_label or f"DAG {node.name}"
    elif node.route_label:
        display_title = node.route_label
    elif delegated_to:
        display_title = f"{node.name} → {delegated_to}"
    else:
        display_title = node.name

    flow: dict = {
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
    if stage_edges is not None:
        flow["stageEdges"] = stage_edges
    return flow


def build_stepflows(
    resolved: ResolvedProject,
    absorbed_ep_ids: set[str] | None = None,
    extra_flows: list[dict] | None = None,
) -> list[dict]:
    """Build per-entrypoint sequential Step Flow walkthroughs merged with pre-built DAG flows."""
    file_by_id = {f["id"]: finfo for f, finfo in zip(resolved.files, resolved.file_infos, strict=True)}
    node_by_id = {n.id: n for n in resolved.nodes}
    absorbed = absorbed_ep_ids or set()
    flows = list(extra_flows or ())
    handled_ids = {f["entrypointId"] for f in flows}

    for node in resolved.nodes:
        if not node.has_stepflow or node.id in handled_ids or node.id in absorbed:
            continue
        finfo = file_by_id[node.file_id]
        step_dicts, reduced_edges, stages, stage_kind, delegated_to = _serialize_standard_flow(
            node, finfo, resolved, node_by_id
        )
        flows.append(compose_flow_dict(node, step_dicts, reduced_edges, stages, stage_kind, delegated_to))

    title_counts = Counter(f["displayTitle"] for f in flows)
    file_title_counts = Counter((f["displayTitle"], f["file"]) for f in flows)
    for f in flows:
        if title_counts[f["displayTitle"]] > 1:
            if file_title_counts[(f["displayTitle"], f["file"])] > 1:
                f["displayTitle"] = f"{f['displayTitle']} ({f['file']}:{f['line']})"
            else:
                f["displayTitle"] = f"{f['displayTitle']} ({f['file']})"

    flows.sort(key=lambda f: id_sort_key(f["entrypointId"]))
    return flows
