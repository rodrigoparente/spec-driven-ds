"""Cross-file symbol, call, artifact, and module-dependency resolution.

Takes parsed `FileInfo` objects from `astparse.py`, assigns deterministic IDs,
resolves project-internal calls (direct, aliased, relative, `self.method()`,
local instance variables, dotted module chains), aggregates call and artifact
edges, flags high-signal dynamic/ambiguous calls, and builds file-level edges.
"""

from __future__ import annotations

import ast
import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from astparse import ArtifactRef, CallSite, EntrypointBlock, FileInfo, FuncDef

_ID_RE = re.compile(r"^([A-Za-z]+)(\d+)$")


def id_sort_key(node_id: str) -> tuple[str, int, str]:
    """Deterministic sort key ordering `N2` before `N10`."""
    match = _ID_RE.match(node_id)
    if match:
        return (match.group(1), int(match.group(2)), node_id)
    return ("~", 0, node_id)


def adjacency(
    ids: list[str], edges: list[tuple[str, str]]
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Return sorted `(parents, children)` adjacency maps over `ids`."""
    known = set(ids)
    parents: dict[str, set[str]] = {i: set() for i in ids}
    children: dict[str, set[str]] = {i: set() for i in ids}
    for src, dst in edges:
        if src in known and dst in known and src != dst:
            parents[dst].add(src)
            children[src].add(dst)
    return (
        {i: sorted(parents[i], key=id_sort_key) for i in ids},
        {i: sorted(children[i], key=id_sort_key) for i in ids},
    )


def layers_of(ids: list[str], edges: list[tuple[str, str]]) -> tuple[dict[str, int], list[str]]:
    """Compute longest-path DAG layers; break and report cycles safely."""
    ordered_ids = sorted(ids, key=id_sort_key)
    known = set(ordered_ids)
    self_loops = {src for src, dst in edges if src == dst and src in known}
    parents, children = adjacency(ordered_ids, edges)

    indegree = {i: len(parents[i]) for i in ordered_ids}
    queue = deque(i for i in ordered_ids if indegree[i] == 0)
    topo: list[str] = []
    seen: set[str] = set()

    while queue:
        node = queue.popleft()
        if node in seen:
            continue
        seen.add(node)
        topo.append(node)
        for child in children[node]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)

    cyclic = sorted(self_loops | (known - seen), key=id_sort_key)
    topo.extend(i for i in ordered_ids if i not in seen)

    layer: dict[str, int] = {}
    for node in topo:
        parent_layers = [layer[p] for p in parents[node] if p in layer]
        layer[node] = max(parent_layers) + 1 if parent_layers else 0
    for node in ordered_ids:
        layer.setdefault(node, 0)
    return layer, cyclic


def orphans_of(nodes: list[dict], edges: list[tuple[str, str, str]]) -> list[str]:
    """Return sorted IDs of non-dunder `function` nodes with zero incoming call edges."""
    called = {dst for src, dst, kind in edges if kind == "call" and src != dst}
    orphans: list[str] = []
    for node in nodes:
        if node.get("kind") != "function":
            continue
        short_name = str(node.get("name", "")).rsplit(".", 1)[-1]
        if short_name.startswith("__") and short_name.endswith("__"):
            continue
        if node["id"] not in called:
            orphans.append(node["id"])
    return sorted(orphans, key=id_sort_key)


_GENERIC_METHODS = frozenset(
    {
        "get",
        "items",
        "keys",
        "values",
        "append",
        "extend",
        "copy",
        "update",
        "pop",
        "read",
        "write",
        "close",
        "format",
        "join",
        "split",
        "strip",
        "replace",
        "lower",
        "upper",
        "fit",
        "predict",
        "transform",
        "fit_transform",
        "score",
        "head",
        "tail",
        "merge",
        "groupby",
        "apply",
        "map",
        "fillna",
        "dropna",
        "reset_index",
        "set_index",
        "sort_values",
        "to_dict",
        "tolist",
        "numpy",
        "item",
    }
)


@dataclass
class CodeNode:
    """Resolved code entity (notebook, entrypoint, or function/method)."""

    id: str
    kind: str  # "notebook" | "entrypoint" | "function"
    name: str
    qualname: str
    file_id: str
    file: str
    module: str
    line: int
    end_line: int
    section: str
    signature: str
    params: list[dict[str, str]]
    return_type: str
    docstring: str
    decorators: list[str]
    is_async: bool
    parallel_calls: int
    has_stepflow: bool
    trigger: str = ""
    route_label: str = ""
    class_name: str | None = None
    param_names: frozenset[str] = field(default_factory=frozenset)
    var_classes: dict[str, str] = field(default_factory=dict)
    source_calls: list[CallSite] = field(default_factory=list)
    source_artifacts: list[ArtifactRef] = field(default_factory=list)
    body_stmts: list[ast.stmt] = field(default_factory=list)


@dataclass
class ArtifactNode:
    """Normalized literal file artifact touched by project code."""

    id: str
    name: str
    path: str
    reads_by: list[str] = field(default_factory=list)
    writes_by: list[str] = field(default_factory=list)


@dataclass
class ResolvedProject:
    """Complete resolved symbol/call/artifact graph before layering."""

    file_infos: list[FileInfo]
    files: list[dict]
    nodes: list[CodeNode]
    artifacts: list[ArtifactNode]
    edges: list[dict]
    file_edges: list[dict]
    unresolved: list[dict]
    parse_errors: list[dict]
    call_target_map: dict[tuple[str, int, str], str]


@dataclass
class _SymbolIndex:
    """Cross-file lookup maps built from all discovered files."""

    file_by_id: dict[str, FileInfo]
    file_id_by_mod: dict[str, str]
    module_symbols: dict[tuple[str, str], str]
    module_classes: dict[tuple[str, str], dict[str, str]]
    local_symbols: dict[str, dict[str, str]]
    local_classes: dict[str, dict[str, dict[str, str]]]
    project_methods: dict[str, set[str]]


def _func_to_node(node_id: str, file_id: str, file_info: FileInfo, fn: FuncDef) -> CodeNode:
    kind = "entrypoint" if fn.is_cli_or_api else "function"
    params = [
        {
            "name": p.name,
            "kind": p.kind,
            "annotation": p.annotation,
            "default": p.default,
        }
        for p in fn.params
    ]
    return CodeNode(
        id=node_id,
        kind=kind,
        name=fn.qualname,
        qualname=fn.qualname,
        file_id=file_id,
        file=file_info.rel_path,
        module=file_info.module,
        line=fn.line,
        end_line=fn.end_line,
        section=fn.section,
        signature=fn.signature,
        params=params,
        return_type=fn.return_type,
        docstring=fn.docstring,
        decorators=list(fn.decorators),
        is_async=fn.is_async,
        parallel_calls=sum(1 for c in fn.calls if c.parallel),
        has_stepflow=fn.is_cli_or_api,
        trigger=fn.trigger,
        route_label=fn.route_label,
        class_name=fn.class_name,
        param_names=frozenset(p.name for p in fn.params),
        var_classes=dict(fn.var_classes),
        source_calls=list(fn.calls),
        source_artifacts=list(fn.artifacts),
        body_stmts=list(fn.body_stmts),
    )


def _ep_to_node(node_id: str, file_id: str, file_info: FileInfo, ep: EntrypointBlock) -> CodeNode:
    kind = "notebook" if ep.kind == "notebook" else "entrypoint"
    sig = f"{ep.name} [{ep.kind}]"
    return CodeNode(
        id=node_id,
        kind=kind,
        name=ep.name,
        qualname=ep.name,
        file_id=file_id,
        file=file_info.rel_path,
        module=file_info.module,
        line=ep.line,
        end_line=ep.end_line,
        section=ep.section,
        signature=sig,
        params=[],
        return_type="",
        docstring="",
        decorators=[],
        is_async=False,
        parallel_calls=sum(1 for c in ep.calls if c.parallel),
        has_stepflow=True,
        trigger=ep.kind,
        route_label="",
        var_classes=dict(ep.var_classes),
        source_calls=list(ep.calls),
        source_artifacts=list(ep.artifacts),
        body_stmts=list(ep.body_stmts),
    )


def _build_index(
    sorted_files: list[FileInfo],
    file_ids: dict[str, str],
    nodes: list[CodeNode],
) -> _SymbolIndex:
    file_by_id = {file_ids[f.rel_path]: f for f in sorted_files}
    file_id_by_mod: dict[str, str] = {}
    for f in sorted_files:
        fid = file_ids[f.rel_path]
        for mod in {f.module, f.short_module} - {""}:
            file_id_by_mod[mod] = fid

    mod_syms: dict[tuple[str, str], str] = {}
    mod_cls: dict[tuple[str, str], dict[str, str]] = {}
    loc_syms: dict[str, dict[str, str]] = {fid: {} for fid in file_by_id}
    loc_cls: dict[str, dict[str, dict[str, str]]] = {fid: {} for fid in file_by_id}
    proj_methods: dict[str, set[str]] = {}

    for node in nodes:
        finfo = file_by_id[node.file_id]
        loc_syms[node.file_id][node.qualname] = node.id
        for mod in {finfo.module, finfo.short_module} - {""}:
            mod_syms[(mod, node.qualname)] = node.id
        if node.class_name:
            method = node.qualname.split(".", 1)[-1]
            loc_cls[node.file_id].setdefault(node.class_name, {})[method] = node.id
            proj_methods.setdefault(method, set()).add(node.id)
            for mod in {finfo.module, finfo.short_module} - {""}:
                mod_cls.setdefault((mod, node.class_name), {})[method] = node.id

    return _SymbolIndex(
        file_by_id=file_by_id,
        file_id_by_mod=file_id_by_mod,
        module_symbols=mod_syms,
        module_classes=mod_cls,
        local_symbols=loc_syms,
        local_classes=loc_cls,
        project_methods=proj_methods,
    )


def _lookup_dotted_target(dotted: str, idx: _SymbolIndex) -> str | None:
    """Resolve `pkg.mod.fn` or `pkg.mod.Class` (to `__init__`)."""
    if "." not in dotted:
        return None
    mod_part, sym = dotted.rsplit(".", 1)
    if (mod_part, sym) in idx.module_symbols:
        return idx.module_symbols[(mod_part, sym)]
    if (mod_part, sym) in idx.module_classes:
        return idx.module_classes[(mod_part, sym)].get("__init__")
    return None


def _lookup_class_methods(
    class_expr: str, file_id: str, finfo: FileInfo, idx: _SymbolIndex
) -> dict[str, str]:
    """Return `{method_name: node_id}` if `class_expr` refers to a project class."""
    if "." not in class_expr:
        if class_expr in idx.local_classes[file_id]:
            return idx.local_classes[file_id][class_expr]
        imported = finfo.imports.get(class_expr, "")
        if "." in imported:
            mod, cls_name = imported.rsplit(".", 1)
            return idx.module_classes.get((mod, cls_name), {})
        return {}
    mod_prefix, cls_name = class_expr.rsplit(".", 1)
    if mod_prefix in finfo.module_imports:
        found = idx.module_classes.get((mod_prefix, cls_name), {})
        if found:
            return found
    parts = class_expr.split(".")
    if parts[0] in finfo.imports:
        base = finfo.imports[parts[0]]
        mod = ".".join([base, *parts[1:-1]]) if len(parts) > 2 else base
        return idx.module_classes.get((mod, cls_name), {})
    return {}


def _resolve_single_name(
    name: str, caller: CodeNode, finfo: FileInfo, idx: _SymbolIndex
) -> tuple[str | None, str]:
    fid = caller.file_id
    if name in idx.local_symbols[fid]:
        return idx.local_symbols[fid][name], ""
    if name in idx.local_classes[fid]:
        return idx.local_classes[fid][name].get("__init__"), ""
    if name in finfo.imports:
        return _lookup_dotted_target(finfo.imports[name], idx), ""
    if name in caller.param_names:
        return None, f"callback parameter '{name}'"
    return None, ""


def _resolve_imported_chain(
    chain: tuple[str, ...], finfo: FileInfo, idx: _SymbolIndex
) -> str | None:
    for k in range(len(chain) - 1, 0, -1):
        mod_candidate = ".".join(chain[:k])
        if mod_candidate in finfo.module_imports:
            target = _match_module_remainder(mod_candidate, chain[k:], idx)
            if target:
                return target
    head = chain[0]
    if head in finfo.imports:
        base = finfo.imports[head]
        for k in range(len(chain) - 1, 0, -1):
            mod = ".".join([base, *chain[1:k]]) if k > 1 else base
            target = _match_module_remainder(mod, chain[k:], idx)
            if target:
                return target
    return None


def _resolve_chain(
    chain: tuple[str, ...], caller: CodeNode, finfo: FileInfo, idx: _SymbolIndex
) -> tuple[str | None, str]:
    fid = caller.file_id
    head, tail = chain[0], chain[1:]

    if len(chain) == 2 and head in {"self", "cls"} and caller.class_name:
        target = idx.local_classes[fid].get(caller.class_name, {}).get(tail[0])
        return target, ""

    if len(chain) == 2 and head in caller.var_classes:
        methods = _lookup_class_methods(caller.var_classes[head], fid, finfo, idx)
        if tail[0] in methods:
            return methods[tail[0]], ""

    cls_methods = _lookup_class_methods(".".join(chain[:-1]), fid, finfo, idx)
    if chain[-1] in cls_methods:
        return cls_methods[chain[-1]], ""

    imported_target = _resolve_imported_chain(chain, finfo, idx)
    if imported_target is not None:
        return imported_target, ""

    if len(chain) == 2 and head not in finfo.imports and head not in caller.var_classes:
        method = chain[1]
        if method in idx.project_methods and method not in _GENERIC_METHODS:
            return None, f"untyped receiver method '.{method}()'"
    return None, ""


def _match_module_remainder(mod: str, rem: tuple[str, ...], idx: _SymbolIndex) -> str | None:
    if len(rem) == 1:
        sym = rem[0]
        if (mod, sym) in idx.module_symbols:
            return idx.module_symbols[(mod, sym)]
        if (mod, sym) in idx.module_classes:
            return idx.module_classes[(mod, sym)].get("__init__")
    elif len(rem) == 2:
        return idx.module_classes.get((mod, rem[0]), {}).get(rem[1])
    return None


def _resolve_call(
    call: CallSite, caller: CodeNode, finfo: FileInfo, idx: _SymbolIndex
) -> tuple[str | None, str]:
    if call.is_dynamic:
        return None, call.dynamic_reason
    if len(call.attr_chain) == 1:
        return _resolve_single_name(call.attr_chain[0], caller, finfo, idx)
    if len(call.attr_chain) >= 2:
        return _resolve_chain(call.attr_chain, caller, finfo, idx)
    return None, ""


def _artifact_display_name(path_str: str) -> str:
    name = Path(path_str).name
    return name or path_str


def _collect_file_edges(
    sorted_files: list[FileInfo],
    file_ids: dict[str, str],
    nodes: list[CodeNode],
    call_edges: dict[tuple[str, str], dict],
    idx: _SymbolIndex,
) -> list[dict]:
    node_by_id = {n.id: n for n in nodes}
    agg: dict[tuple[str, str], dict] = {}

    def ensure(src_fid: str, dst_fid: str) -> dict:
        key = (src_fid, dst_fid)
        if key not in agg:
            agg[key] = {
                "source": src_fid,
                "target": dst_fid,
                "callCount": 0,
                "symbols": set(),
                "parallel": False,
            }
        return agg[key]

    for (src_nid, dst_nid), entry in call_edges.items():
        src_fid = node_by_id[src_nid].file_id
        dst_fid = node_by_id[dst_nid].file_id
        if src_fid == dst_fid:
            continue
        item = ensure(src_fid, dst_fid)
        item["callCount"] += len(entry["calls"])
        item["symbols"].add(node_by_id[dst_nid].qualname)
        item["parallel"] = item["parallel"] or entry["parallel"]

    for finfo in sorted_files:
        src_fid = file_ids[finfo.rel_path]
        for mod in sorted(finfo.module_imports):
            dst_fid = idx.file_id_by_mod.get(mod)
            if dst_fid and dst_fid != src_fid:
                ensure(src_fid, dst_fid)
        for target in sorted(finfo.imports.values()):
            mod_part = target.rsplit(".", 1)[0] if "." in target else target
            dst_fid = idx.file_id_by_mod.get(target) or idx.file_id_by_mod.get(mod_part)
            if dst_fid and dst_fid != src_fid:
                item = ensure(src_fid, dst_fid)
                if "." in target and target not in idx.file_id_by_mod:
                    item["symbols"].add(target.rsplit(".", 1)[1])

    return [
        {
            "source": item["source"],
            "target": item["target"],
            "callCount": item["callCount"],
            "importedSymbols": sorted(item["symbols"]),
            "parallel": item["parallel"],
        }
        for _, item in sorted(agg.items())
    ]


def _collect_raw_nodes(
    sorted_files: list[FileInfo], file_ids: dict[str, str]
) -> tuple[list[CodeNode], dict[str, int], list[dict]]:
    """Assign deterministic `N<k>` IDs to entrypoints and functions across files."""
    raw_nodes: list[CodeNode] = []
    nodes_per_file: dict[str, int] = {file_ids[f.rel_path]: 0 for f in sorted_files}
    parse_errors: list[dict] = []

    for finfo in sorted_files:
        fid = file_ids[finfo.rel_path]
        if finfo.parse_error:
            parse_errors.append({"file": finfo.rel_path, "error": finfo.parse_error})
            continue
        items: list[tuple[int, str, CodeNode]] = []
        for ep in finfo.entrypoints:
            items.append((ep.line, ep.name, _ep_to_node("", fid, finfo, ep)))
        for fn in finfo.functions:
            items.append((fn.line, fn.qualname, _func_to_node("", fid, finfo, fn)))
        items.sort(key=lambda t: (t[0], t[1]))
        nodes_per_file[fid] = len(items)
        raw_nodes.extend(t[2] for t in items)

    for idx_num, node in enumerate(raw_nodes, 1):
        node.id = f"N{idx_num}"
    return raw_nodes, nodes_per_file, parse_errors


def _resolve_all_calls(
    nodes: list[CodeNode], sym_idx: _SymbolIndex
) -> tuple[dict[tuple[str, str], dict], dict[tuple[str, int, str], str], list[dict]]:
    """Resolve all project call sites and record high-signal unresolved calls."""
    call_edges: dict[tuple[str, str], dict] = {}
    call_target_map: dict[tuple[str, int, str], str] = {}
    unresolved: list[dict] = []

    for caller in nodes:
        finfo = sym_idx.file_by_id[caller.file_id]
        for call in caller.source_calls:
            target_id, reason = _resolve_call(call, caller, finfo, sym_idx)
            if target_id is not None:
                call_target_map[(caller.id, call.line, call.callee_expr)] = target_id
                bucket = call_edges.setdefault(
                    (caller.id, target_id),
                    {"calls": [], "parallel": False, "parallel_kinds": set()},
                )
                bucket["calls"].append(
                    {
                        "line": call.line,
                        "args": call.args_text,
                        "section": call.section,
                    }
                )
                if call.parallel:
                    bucket["parallel"] = True
                    bucket["parallel_kinds"].add(call.parallel_kind)
            elif reason:
                unresolved.append(
                    {
                        "callerId": caller.id,
                        "caller": caller.qualname,
                        "file": caller.file,
                        "line": call.line,
                        "expr": call.callee_expr,
                        "args": call.args_text,
                        "reason": reason,
                    }
                )

    unresolved.sort(key=lambda u: (u["file"], u["line"], u["expr"]))
    return call_edges, call_target_map, unresolved


def _collect_artifacts(
    nodes: list[CodeNode],
) -> tuple[list[ArtifactNode], dict[tuple[str, str, str], list[dict]]]:
    """Assign `A<k>` IDs to normalized literal artifacts and build read/write edges."""
    sorted_paths = sorted({a.path for n in nodes for a in n.source_artifacts})
    art_map = {
        path_str: ArtifactNode(id=f"A{idx}", name=_artifact_display_name(path_str), path=path_str)
        for idx, path_str in enumerate(sorted_paths, 1)
    }
    art_edges: dict[tuple[str, str, str], list[dict]] = {}

    for node in nodes:
        for ref in node.source_artifacts:
            art = art_map[ref.path]
            if ref.mode == "read":
                if node.id not in art.reads_by:
                    art.reads_by.append(node.id)
                edge_key = (art.id, node.id, "read")
            else:
                if node.id not in art.writes_by:
                    art.writes_by.append(node.id)
                edge_key = (node.id, art.id, "write")
            art_edges.setdefault(edge_key, []).append(
                {
                    "line": ref.line,
                    "args": ref.via,
                    "section": ref.section,
                }
            )

    return [art_map[p] for p in sorted_paths], art_edges


def _serialize_edges(
    call_edges: dict[tuple[str, str], dict],
    art_edges: dict[tuple[str, str, str], list[dict]],
) -> list[dict]:
    """Sort and serialize call and artifact edges deterministically."""
    edges_out: list[dict] = []
    for (src, dst), info in sorted(
        call_edges.items(), key=lambda item: (id_sort_key(item[0][0]), id_sort_key(item[0][1]))
    ):
        edges_out.append(
            {
                "f": src,
                "t": dst,
                "kind": "call",
                "calls": sorted(info["calls"], key=lambda c: (c["line"], c["args"])),
                "parallel": info["parallel"],
                "parallelKinds": sorted(info["parallel_kinds"]),
            }
        )
    for (src, dst, kind), calls in sorted(
        art_edges.items(),
        key=lambda item: (id_sort_key(item[0][0]), id_sort_key(item[0][1]), item[0][2]),
    ):
        edges_out.append(
            {
                "f": src,
                "t": dst,
                "kind": kind,
                "calls": sorted(calls, key=lambda c: (c["line"], c["args"])),
                "parallel": False,
                "parallelKinds": [],
            }
        )
    return edges_out


def _promote_script_candidates(
    sorted_files: list[FileInfo], file_ids: dict[str, str], sym_idx: _SymbolIndex
) -> bool:
    """Promote bare script top-level blocks that touch project calls or artifacts."""
    promoted = False
    for finfo in sorted_files:
        cand = finfo.script_candidate
        if cand is None or cand in finfo.entrypoints:
            continue
        fid = file_ids[finfo.rel_path]
        temp = _ep_to_node("_cand", fid, finfo, cand)
        touches_project = bool(cand.artifacts) or any(
            _resolve_call(c, temp, finfo, sym_idx)[0] is not None for c in cand.calls
        )
        if touches_project:
            finfo.entrypoints.append(cand)
            promoted = True
    return promoted


def resolve_project(file_infos: list[FileInfo]) -> ResolvedProject:
    """Resolve symbols, calls, artifacts, and file imports across parsed files."""
    sorted_files = sorted(file_infos, key=lambda f: f.rel_path)
    file_ids = {f.rel_path: f"M{i}" for i, f in enumerate(sorted_files, 1)}

    raw_nodes, nodes_per_file, parse_errors = _collect_raw_nodes(sorted_files, file_ids)
    sym_idx = _build_index(sorted_files, file_ids, raw_nodes)
    if _promote_script_candidates(sorted_files, file_ids, sym_idx):
        raw_nodes, nodes_per_file, parse_errors = _collect_raw_nodes(sorted_files, file_ids)
        sym_idx = _build_index(sorted_files, file_ids, raw_nodes)
    call_edges, call_target_map, unresolved = _resolve_all_calls(raw_nodes, sym_idx)
    artifacts, art_edges = _collect_artifacts(raw_nodes)
    edges_out = _serialize_edges(call_edges, art_edges)
    file_edges = _collect_file_edges(sorted_files, file_ids, raw_nodes, call_edges, sym_idx)

    files_out = [
        {
            "id": file_ids[f.rel_path],
            "path": f.rel_path,
            "isNotebook": f.is_notebook,
            "docstring": f.docstring,
            "nodeCount": nodes_per_file[file_ids[f.rel_path]],
            "parseError": f.parse_error,
        }
        for f in sorted_files
    ]

    return ResolvedProject(
        file_infos=sorted_files,
        files=files_out,
        nodes=raw_nodes,
        artifacts=artifacts,
        edges=edges_out,
        file_edges=file_edges,
        unresolved=unresolved,
        parse_errors=parse_errors,
        call_target_map=call_target_map,
    )
