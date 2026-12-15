"""Per-entrypoint sequential Step Flow & stage extraction.

For each entrypoint (`notebook`, `__main__`, bare script, CLI command, API route),
unwraps trivial `__main__ -> main()` delegates, walks statements in source order,
groups steps into execution-unit stages/phases, and computes transitive-reduced
direct variable / literal-artifact dependencies.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, replace
from pathlib import Path

import dagflow
from astparse import CallSite, FileInfo, _BodyScanner, _param_var_classes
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
    phase_id: str = ""
    phase_title: str = ""
    phase_anchor_step_id: str | None = None
    nested_in_step_id: str | None = None
    via_scope: str = ""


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
    reads_set = {a.path for a in scanner.artifacts if a.mode == "read"}
    writes_set = {a.path for a in scanner.artifacts if a.mode == "write"}
    end_ln = stmt.end_lineno or stmt.lineno
    for ln in range(stmt.lineno, end_ln + 1):
        for art_mode, art_key in resolved.node_artifacts_by_line.get((ep_node.id, ln), ()):
            if art_mode == "read":
                reads_set.add(art_key)
            else:
                writes_set.add(art_key)
    reads = sorted(reads_set)
    writes = sorted(writes_set)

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
        if chosen_tid and chosen_tid in resolved.node_all_artifacts:
            t_reads, t_writes = resolved.node_all_artifacts[chosen_tid]
            reads = sorted(reads_set | t_reads)
            writes = sorted(writes_set | t_writes)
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
                parallel=is_par,
                parallel_kind=p_kind,
                assigned_in_container=is_container_assign,
            )
        ]

    via = (
        scanner.artifacts[0].via
        if scanner.artifacts
        else (scanner.data_io_calls[0].via if scanner.data_io_calls else "io")
    )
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


def _child_stmt_lists(stmt: ast.stmt) -> list[list[ast.stmt]]:
    if isinstance(stmt, (ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.If)):
        orelse = getattr(stmt, "orelse", None)
        return [stmt.body, orelse] if orelse else [stmt.body]
    if isinstance(stmt, ast.Try) or (
        hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar)
    ):
        blocks = [stmt.body, *[h.body for h in stmt.handlers]]  # type: ignore[attr-defined]
        if stmt.orelse:  # type: ignore[attr-defined]
            blocks.append(stmt.orelse)  # type: ignore[attr-defined]
        if stmt.finalbody:  # type: ignore[attr-defined]
            blocks.append(stmt.finalbody)  # type: ignore[attr-defined]
        return blocks
    return []


def _collect_local_closures(
    stmts: list[ast.stmt],
    file_id: str,
    standalone_defs: set[tuple[str, int, str]],
) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    """Index local helper defs inside a body, skipping standalone extracted symbols."""
    closures: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if (file_id, stmt.lineno, stmt.name) not in standalone_defs:
                closures[stmt.name] = stmt
            continue
        if isinstance(stmt, ast.ClassDef):
            continue
        for block in _child_stmt_lists(stmt):
            closures.update(_collect_local_closures(block, file_id, standalone_defs))
    return closures


def _extract_arg_closure_names(
    expr: ast.AST,
    closures: dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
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
    stmt: ast.stmt,
    closures: dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
) -> list[str]:
    """Find local closure names passed into call arguments or keywords of `stmt`."""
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
    parent_step: _RawStep,
    closure_def: ast.FunctionDef | ast.AsyncFunctionDef,
    ep_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    outer_scanner: _BodyScanner,
    outer_last_def: dict[str, set[str]],
    last_write: dict[str, set[str]],
    edges_map: dict[tuple[str, str], set[str]],
    next_num: int,
) -> tuple[list[_RawStep], int]:
    """Emit depth-1 nested steps for a local closure passed as a callback argument."""
    shadowed = _closure_param_names(closure_def.args)
    nested_last_def: dict[str, set[str]] = {
        k: set(v) for k, v in outer_last_def.items() if k not in shadowed
    }
    child_scanner = _BodyScanner(
        outer_scanner.constants,
        finfo.sections,
        initial_var_classes={**outer_scanner.var_classes, **_param_var_classes(closure_def.args)},
        current_scope=closure_def.name,
    )
    nested_steps: list[_RawStep] = []
    for c_stmt in _flatten_stmts(closure_def.body):
        c_produced = _extract_stmt_steps(c_stmt, ep_node, finfo, resolved, child_scanner, next_num)
        if not c_produced:
            _propagate_non_step_assign(c_stmt, nested_last_def)
            continue
        next_num += len(c_produced)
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
            _record_step_links(tagged, nested_last_def, last_write, edges_map)
        for c_step in c_produced:
            for var in c_step.assigned_vars:
                nested_last_def[var] = {c_step.id}
            for path_str in c_step.writes:
                last_write[path_str] = {c_step.id}
    return nested_steps, next_num


def _emit_nested_for_stmt(
    stmt: ast.stmt,
    produced: list[_RawStep],
    local_closures: dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
    ep_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    scanner: _BodyScanner,
    outer_last_def: dict[str, set[str]],
    last_write: dict[str, set[str]],
    edges_map: dict[tuple[str, str], set[str]],
    raw_steps: list[_RawStep],
    next_num: int,
) -> int:
    refs = _referenced_closures(stmt, local_closures)
    if not refs:
        return next_num
    for parent in produced:
        parent_refs = refs if len(produced) == 1 else [r for r in refs if r in parent.used_vars]
        for ref_name in parent_refs:
            nested, next_num = _expand_closure_steps(
                parent,
                local_closures[ref_name],
                ep_node,
                finfo,
                resolved,
                scanner,
                outer_last_def,
                last_write,
                edges_map,
                next_num,
            )
            raw_steps.extend(nested)
    return next_num


def _link_step_dependencies(
    stmts: list[ast.stmt],
    ep_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    start_num: int = 1,
    local_closures: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] | None = None,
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
        if local_closures:
            next_num = _emit_nested_for_stmt(
                stmt,
                produced,
                local_closures,
                ep_node,
                finfo,
                resolved,
                scanner,
                last_def,
                last_write,
                edges_map,
                raw_steps,
                next_num,
            )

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


def _is_local_delegate_target(target: CodeNode | None, ep_node: CodeNode) -> bool:
    return (
        target is not None
        and target.file_id == ep_node.file_id
        and target.id != ep_node.id
        and (target.kind == "function" or target.trigger == "cli")
    )


def _unwrap_main_delegate(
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
        s for s in resolved_steps
        if _is_local_delegate_target(node_by_id.get(s.target_node_id or ""), ep_node)
    ]
    if len(local_steps) != 1 or local_steps[0].id != resolved_steps[-1].id:
        return ep_node, ""
    target = node_by_id.get(local_steps[0].target_node_id or "")
    if target is None or not target.body_stmts:
        return ep_node, ""
    return target, target.name


def _use_explicit_sections(steps: list[_RawStep]) -> bool:
    return len({s.section for s in steps}) >= 2


def _split_section_runs(
    steps: list[_RawStep], use_sections: bool
) -> list[tuple[str, list[_RawStep]]]:
    if not use_sections:
        return [("", list(steps))] if steps else []
    runs: list[tuple[str, list[_RawStep]]] = []
    for step in steps:
        if runs and runs[-1][0] == step.section:
            runs[-1][1].append(step)
        else:
            runs.append((step.section, [step]))
    return runs


def _step_target_key(step: _RawStep) -> tuple[str | None, str]:
    return (step.target_node_id, "" if step.target_node_id else step.callee_name)


def _is_cross_file_step(
    step: _RawStep, exec_file_id: str, node_by_id: dict[str, CodeNode]
) -> bool:
    if not step.target_node_id:
        return False
    target = node_by_id.get(step.target_node_id)
    return target is not None and target.file_id != exec_file_id


def _is_same_file_step(
    step: _RawStep, exec_file_id: str, node_by_id: dict[str, CodeNode]
) -> bool:
    if not step.target_node_id:
        return False
    target = node_by_id.get(step.target_node_id)
    return target is not None and target.file_id == exec_file_id


def _has_cross_file_step(
    run: list[_RawStep], exec_file_id: str, node_by_id: dict[str, CodeNode]
) -> bool:
    return any(_is_cross_file_step(s, exec_file_id, node_by_id) for s in run)


def _can_merge_repeated(
    phases: list[tuple[list[_RawStep], str, bool]],
    step: _RawStep,
    has_nested: set[str],
) -> bool:
    if not phases or step.parallel or step.id in has_nested:
        return False
    prev_steps = phases[-1][0]
    if prev_steps[0].parallel or prev_steps[0].id in has_nested:
        return False
    key = _step_target_key(step)
    return all(_step_target_key(st) == key for st in prev_steps)


def _append_step_or_merge(
    phases: list[tuple[list[_RawStep], str, bool]],
    step: _RawStep,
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
    phases: list[tuple[list[_RawStep], str, bool]],
    anchor: _RawStep,
    deps_of: dict[str, set[str]],
) -> list[_RawStep]:
    needed = set(deps_of.get(anchor.id, ()))
    absorbed_rev: list[_RawStep] = []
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
    run: list[_RawStep],
    deps_of: dict[str, set[str]],
    exec_file_id: str,
    node_by_id: dict[str, CodeNode],
    has_nested: set[str],
) -> list[tuple[list[_RawStep], str | None, str]]:
    phases: list[tuple[list[_RawStep], str, bool]] = []
    for step in run:
        if step.parallel:
            phases.append(([step], step.id, False))
        elif _is_cross_file_step(step, exec_file_id, node_by_id):
            absorbed = _absorb_same_file_prefix(phases, step, deps_of)
            if absorbed:
                phases.append(([*absorbed, step], step.id, False))
            else:
                _append_step_or_merge(phases, step, claimable=False, has_nested=has_nested)
        elif _is_same_file_step(step, exec_file_id, node_by_id):
            _append_step_or_merge(
                phases, step, claimable=step.id not in has_nested, has_nested=has_nested
            )
        else:
            _append_step_or_merge(phases, step, claimable=False, has_nested=has_nested)
    return [(p_steps, anchor_id, p_steps[-1].callee_name) for p_steps, anchor_id, _ in phases]


def _section_phase_anchor(
    run: list[_RawStep], exec_file_id: str, node_by_id: dict[str, CodeNode]
) -> str | None:
    if len(run) == 1:
        return run[0].id
    if (
        _is_cross_file_step(run[-1], exec_file_id, node_by_id)
        and not run[-1].parallel
        and all(_is_same_file_step(s, exec_file_id, node_by_id) and not s.parallel for s in run[:-1])
    ):
        return run[-1].id
    return None


def _partition_nested_steps(
    steps: list[_RawStep],
) -> tuple[list[_RawStep], dict[str, list[_RawStep]]]:
    top_steps: list[_RawStep] = []
    children_by_parent: dict[str, list[_RawStep]] = {}
    for step in steps:
        if step.nested_in_step_id:
            children_by_parent.setdefault(step.nested_in_step_id, []).append(step)
        else:
            top_steps.append(step)
    return top_steps, children_by_parent


def _annotate_notebook_phase(
    top_steps: list[_RawStep],
    children_by_parent: dict[str, list[_RawStep]],
    title: str,
    phase_start: int,
) -> tuple[list[_RawStep], int]:
    if not top_steps:
        return [], phase_start
    pid = f"P{phase_start}"
    annotated: list[_RawStep] = []
    for step in top_steps:
        annotated.append(
            replace(step, phase_id=pid, phase_title=title, phase_anchor_step_id=None)
        )
        for child in children_by_parent.get(step.id, ()):
            annotated.append(
                replace(child, phase_id=pid, phase_title=title, phase_anchor_step_id=None)
            )
    return annotated, phase_start + 1


def _annotate_phases(
    steps: list[_RawStep],
    reduced_edges: list[dict],
    exec_node: CodeNode,
    node_by_id: dict[str, CodeNode],
    phase_start: int = 1,
    *,
    collapse_same_file: bool = False,
) -> tuple[list[_RawStep], int]:
    top_steps, children_by_parent = _partition_nested_steps(steps)
    if exec_node.kind == "notebook":
        return _annotate_notebook_phase(top_steps, children_by_parent, exec_node.name, phase_start)

    deps_of: dict[str, set[str]] = {}
    for edge in reduced_edges:
        deps_of.setdefault(edge["t"], set()).add(edge["f"])

    use_sections = _use_explicit_sections(top_steps)
    raw_phases: list[tuple[list[_RawStep], str | None, str]] = []
    has_nested = set(children_by_parent)
    for sec_title, run in _split_section_runs(top_steps, use_sections):
        if sec_title:
            anchor = _section_phase_anchor(run, exec_node.file_id, node_by_id)
            raw_phases.append((run, anchor, sec_title))
        elif (
            collapse_same_file
            and not use_sections
            and not _has_cross_file_step(run, exec_node.file_id, node_by_id)
        ):
            raw_phases.append((run, None, exec_node.name))
        else:
            raw_phases.extend(
                _segment_unsectioned_run(run, deps_of, exec_node.file_id, node_by_id, has_nested)
            )

    annotated: list[_RawStep] = []
    phase_num = phase_start
    for p_steps, anchor_id, title in raw_phases:
        pid = f"P{phase_num}"
        phase_num += 1
        for step in p_steps:
            annotated.append(
                replace(step, phase_id=pid, phase_title=title, phase_anchor_step_id=anchor_id)
            )
            for child in children_by_parent.get(step.id, ()):
                annotated.append(
                    replace(child, phase_id=pid, phase_title=title, phase_anchor_step_id=anchor_id)
                )
    return annotated, phase_num


def _build_body_steps(
    exec_node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
    start_num: int = 1,
    phase_start: int = 1,
    *,
    collapse_same_file: bool = False,
) -> tuple[list[_RawStep], list[dict], int]:
    """Flatten, link, transitive-reduce, and annotate spine phases for one body."""
    standalone_defs = {(n.file_id, n.line, n.name) for n in node_by_id.values()}
    local_closures = _collect_local_closures(
        exec_node.body_stmts, exec_node.file_id, standalone_defs
    )
    flat = _flatten_stmts(exec_node.body_stmts)
    steps, raw_edges = _link_step_dependencies(
        flat,
        exec_node,
        finfo,
        resolved,
        start_num=start_num,
        local_closures=local_closures,
    )
    reduced_edges = _transitive_reduce([s.id for s in steps], raw_edges)
    annotated, next_phase = _annotate_phases(
        steps,
        reduced_edges,
        exec_node,
        node_by_id,
        phase_start=phase_start,
        collapse_same_file=collapse_same_file,
    )
    return annotated, reduced_edges, next_phase


def _group_stages(step_dicts: list[dict]) -> list[dict]:
    """Group consecutive steps by phase (or section fallback) into stage step ID lists."""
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

    return [
        {"title": title, "stepCount": len(step_ids), "stepIds": step_ids}
        for _, title, step_ids in runs
    ]


def _step_dict(
    s: _RawStep,
    exec_node: CodeNode,
    deps: list[dict],
    *,
    include_section_display: bool,
) -> dict:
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
        "section": s.section,
        "parallel": s.parallel,
        "parallelKind": s.parallel_kind,
        "assignedInContainer": s.assigned_in_container,
        "phaseId": s.phase_id,
        "phaseTitle": s.phase_title,
        "phaseAnchorStepId": s.phase_anchor_step_id,
        "nestedInStepId": s.nested_in_step_id,
        "viaScope": s.via_scope,
        "sourceFileId": exec_node.file_id,
        "callerNodeId": exec_node.id,
        "directDeps": deps,
    }
    if include_section_display:
        item["sectionDisplay"] = _display_section(s.section)
    return item


def _serialize_standard_flow(
    node: CodeNode,
    finfo: FileInfo,
    resolved: ResolvedProject,
    node_by_id: dict[str, CodeNode],
) -> tuple[list[dict], list[dict], list[dict], str, str]:
    exec_node, delegated_to = _unwrap_main_delegate(node, finfo, resolved, node_by_id)
    steps, reduced_edges, _ = _build_body_steps(
        exec_node, finfo, resolved, node_by_id, collapse_same_file=True
    )
    is_notebook = exec_node.kind == "notebook"
    stage_kind = "stages" if (is_notebook or _use_explicit_sections(steps)) else "phases"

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
        _step_dict(
            s,
            exec_node,
            deps_by_target.get(s.id, []),
            include_section_display=is_notebook,
        )
        for s in steps
    ]
    stages = (
        [
            {
                "title": exec_node.name,
                "stepCount": len(step_dicts),
                "stepIds": [s["id"] for s in step_dicts],
            }
        ]
        if is_notebook
        else _group_stages(step_dicts)
    )
    return step_dicts, reduced_edges, stages, stage_kind, delegated_to


def _compose_flow_dict(
    node: CodeNode,
    step_dicts: list[dict],
    reduced_edges: list[dict],
    stages: list[dict],
    stage_kind: str,
    delegated_to: str,
    stage_edges: list[dict] | None = None,
) -> dict:
    if node.trigger == "dag":
        display_title = node.route_label or f"DAG {node.name}"
    elif node.route_label:
        display_title = node.route_label
    elif delegated_to:
        display_title = f"{node.name} → {delegated_to}"
    else:
        display_title = node.name

    flow = {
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
            _build_body_steps,
            _transitive_reduce,
            _unwrap_main_delegate,
        )
        if dag_res is not None:
            step_dicts, reduced_edges, stages, stage_kind, absorbed, stage_edges = dag_res
            absorbed_ep_ids.update(absorbed)
            handled_ids.add(node.id)
            flows.append(
                _compose_flow_dict(
                    node, step_dicts, reduced_edges, stages, stage_kind, "",
                    stage_edges=stage_edges,
                )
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
