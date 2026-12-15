"""Cross-file symbol, call, artifact, and module-dependency resolution.

Takes parsed `FileInfo` objects from `astparse.py`, assigns deterministic IDs,
resolves project-internal calls (direct, aliased, relative, `self.method()`,
local instance variables, dotted module chains), aggregates call and artifact
edges, flags high-signal dynamic/ambiguous calls, and builds file-level edges.
"""

from __future__ import annotations

import ast
import builtins
import re
import sys
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from astparse import (
    READ_METHODS,
    SAVE_FIRST_ARG_FUNCS,
    WRITE_METHODS,
    ArtifactRef,
    CallSite,
    DataIoCall,
    EntrypointBlock,
    FileInfo,
    FuncDef,
    ValueRef,
    _attr_chain,
    _eval_path_expr,
)

_ID_RE = re.compile(r"^([A-Za-z]+)(\d+)$")
_STDLIB_NAMES = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}
_SOURCE_ROOT_PREFIXES = (
    "src",
    "dags",
    "plugins",
    "include",
    "app",
    "lib",
    "pipelines",
    "workflows",
)
_EXTERNAL_RECEIVER_NAMES = frozenset(
    {
        "logger",
        "log",
        "ti",
        "task_instance",
        "dag",
        "conn",
        "cursor",
        "cur",
        "session",
        "db",
        "engine",
        "spark",
        "s3",
        "gcs",
        "bq",
        "request",
        "req",
        "response",
        "resp",
        "context",
        "ctx",
        "kwargs",
        "super",
    }
)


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


def orphans_of(
    nodes: list[dict],
    edges: list[tuple[str, str, str]],
    referenced: set[str] | None = None,
) -> list[str]:
    """Return sorted IDs of non-dunder `function` nodes with zero incoming calls or value refs."""
    called = {dst for src, dst, kind in edges if kind == "call" and src != dst}
    used = called | (referenced or set())
    orphans: list[str] = []
    for node in nodes:
        if node.get("kind") != "function":
            continue
        short_name = str(node.get("name", "")).rsplit(".", 1)[-1]
        if short_name.startswith("__") and short_name.endswith("__"):
            continue
        if node["id"] not in used:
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
        # Airflow / DB / HTTP / I/O / Logging / Spark / Standard Python methods
        "execute",
        "run",
        "poke",
        "pre_execute",
        "post_execute",
        "get_conn",
        "get_hook",
        "get_records",
        "get_first",
        "get_pandas_df",
        "xcom_pull",
        "xcom_push",
        "set_downstream",
        "set_upstream",
        "override",
        "expand",
        "expand_kwargs",
        "partial",
        "query",
        "commit",
        "rollback",
        "cursor",
        "fetchall",
        "fetchone",
        "fetchmany",
        "connect",
        "send",
        "request",
        "post",
        "put",
        "delete",
        "patch",
        "json",
        "raise_for_status",
        "upload",
        "download",
        "upload_file",
        "download_file",
        "put_object",
        "get_object",
        "list_objects",
        "load",
        "dump",
        "loads",
        "dumps",
        "save",
        "open",
        "flush",
        "exists",
        "is_file",
        "is_dir",
        "mkdir",
        "unlink",
        "glob",
        "rglob",
        "resolve",
        "log",
        "info",
        "debug",
        "warning",
        "warn",
        "error",
        "exception",
        "critical",
        "start",
        "stop",
        "setup",
        "teardown",
        "cleanup",
        "reset",
        "clear",
        "add",
        "remove",
        "discard",
        "insert",
        "count",
        "index",
        "sort",
        "reverse",
        "setdefault",
        "encode",
        "decode",
        "startswith",
        "endswith",
        "match",
        "search",
        "sub",
        "findall",
        "compile",
        "build",
        "create",
        "parse",
        "check",
        "verify",
        "process",
        "handle",
        "render",
        "export",
        "publish",
        "notify",
        "fetch",
        "extract",
        "select",
        "filter",
        "where",
        "order_by",
        "limit",
        "distinct",
        "rename",
        "drop",
        "assign",
        "astype",
        "concat",
        "to_sql",
        "to_csv",
        "to_parquet",
        "to_json",
        "to_frame",
        "describe",
        "show",
        "collect",
        "cache",
        "persist",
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
    local_imports: dict[str, str] = field(default_factory=dict)
    local_module_imports: set[str] = field(default_factory=set)
    airflow_role: str = ""
    airflow_id: str = ""
    enclosing_func: str = ""
    value_refs: list[ValueRef] = field(default_factory=list)
    data_io_calls: list[DataIoCall] = field(default_factory=list)
    parallel_kinds: tuple[str, ...] = ()
    var_aliases: dict[str, tuple[str, ...]] = field(default_factory=dict)
    local_constants: dict[str, str] = field(default_factory=dict)
    local_list_constants: dict[str, list[str]] = field(default_factory=dict)
    nested_closure_names: frozenset[str] = field(default_factory=frozenset)


@dataclass
class ArtifactNode:
    """Normalized literal file or dataset artifact touched by project code."""

    id: str
    name: str
    path: str
    reads_by: list[str] = field(default_factory=list)
    writes_by: list[str] = field(default_factory=list)
    artifact_kind: str = "file"  # "file" | "dataset"
    zone: str = ""
    namespace: str = ""
    dataset: str = ""
    write_modes: list[str] = field(default_factory=list)
    partition_by: list[str] = field(default_factory=list)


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
    internal_roots: set[str] = field(default_factory=set)
    cmd_targets: dict[tuple[str, int, int], list[tuple[str, str]]] = field(default_factory=dict)
    resolved_leaf_imports: dict[str, set[str]] = field(default_factory=dict)
    referenced_nodes: set[str] = field(default_factory=set)
    parallel_helpers: dict[str, list[str]] = field(default_factory=dict)
    node_artifacts_by_line: dict[tuple[str, int], list[tuple[str, str]]] = field(
        default_factory=dict
    )
    node_all_artifacts: dict[str, tuple[set[str], set[str]]] = field(default_factory=dict)


@dataclass
class _SymbolIndex:
    """Cross-file lookup maps built from all discovered files."""

    file_by_id: dict[str, FileInfo]
    node_by_id: dict[str, CodeNode]
    file_id_by_mod: dict[str, str]
    file_id_by_rel: dict[str, str]
    unique_path_suffix: dict[str, str]
    nodes_by_file: dict[str, list[CodeNode]]
    file_aliases: dict[str, set[str]]
    leaf_mods: dict[str, list[str]]
    module_symbols: dict[tuple[str, str], str]
    module_classes: dict[tuple[str, str], dict[str, str]]
    local_symbols: dict[str, dict[str, str]]
    local_classes: dict[str, dict[str, dict[str, str]]]
    project_methods: dict[str, set[str]]
    internal_roots: set[str]
    local_class_consts: dict[str, dict[str, dict[str, str | list[str]]]] = field(
        default_factory=dict
    )
    module_class_consts: dict[tuple[str, str], dict[str, str | list[str]]] = field(
        default_factory=dict
    )
    local_class_const_exprs: dict[str, dict[str, dict[str, ast.expr]]] = field(default_factory=dict)
    module_class_const_exprs: dict[tuple[str, str], dict[str, ast.expr]] = field(
        default_factory=dict
    )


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
        local_imports=dict(fn.local_imports),
        local_module_imports=set(fn.local_module_imports),
        airflow_role=fn.airflow_role,
        airflow_id=fn.airflow_id,
        enclosing_func=fn.enclosing_func,
        value_refs=list(fn.value_refs),
        data_io_calls=list(fn.data_io_calls),
        parallel_kinds=fn.parallel_kinds,
        var_aliases=dict(fn.var_aliases),
        local_constants=dict(fn.local_constants),
        local_list_constants=dict(fn.local_list_constants),
        nested_closure_names=fn.nested_closure_names,
    )


def _ep_to_node(node_id: str, file_id: str, file_info: FileInfo, ep: EntrypointBlock) -> CodeNode:
    kind = "notebook" if ep.kind == "notebook" else "entrypoint"
    sig = f"{ep.name} [{ep.kind}]"
    route_lbl = f"DAG {ep.name}" if ep.kind == "dag" else ""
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
        route_label=route_lbl,
        var_classes=dict(ep.var_classes),
        source_calls=list(ep.calls),
        source_artifacts=list(ep.artifacts),
        body_stmts=list(ep.body_stmts),
        airflow_role="dag" if ep.kind == "dag" else "",
        airflow_id=ep.name if ep.kind == "dag" else "",
        value_refs=list(ep.value_refs),
        data_io_calls=list(ep.data_io_calls),
        parallel_kinds=ep.parallel_kinds,
        var_aliases=dict(ep.var_aliases),
        local_constants=dict(ep.local_constants),
        local_list_constants=dict(ep.local_list_constants),
        nested_closure_names=ep.nested_closure_names,
    )


def _compute_file_aliases(
    sorted_files: list[FileInfo],
    file_ids: dict[str, str],
    scan_prefixes: list[str] | None,
) -> dict[str, set[str]]:
    dot_prefixes = list(_SOURCE_ROOT_PREFIXES)
    for raw in scan_prefixes or ():
        clean = raw.strip("/").replace("/", ".")
        if clean and clean not in dot_prefixes:
            dot_prefixes.append(clean)

    aliases: dict[str, set[str]] = {}
    suffix_owners: dict[str, set[str]] = {}
    for f in sorted_files:
        fid = file_ids[f.rel_path]
        base_mods = {m for m in (f.module, f.short_module) if m}
        for pfx in dot_prefixes:
            for mod in list(base_mods):
                if mod.startswith(pfx + "."):
                    base_mods.add(mod[len(pfx) + 1 :])
        aliases[fid] = base_mods
        for mod in base_mods:
            parts = mod.split(".")
            for idx in range(1, len(parts) - 1):
                suffix = ".".join(parts[idx:])
                suffix_owners.setdefault(suffix, set()).add(fid)

    for suffix, owners in suffix_owners.items():
        if len(owners) == 1:
            aliases[next(iter(owners))].add(suffix)
    return aliases


def _compute_path_index(
    sorted_files: list[FileInfo], file_ids: dict[str, str]
) -> tuple[dict[str, str], dict[str, str]]:
    file_id_by_rel = {f.rel_path: file_ids[f.rel_path] for f in sorted_files}
    suffix_owners: dict[str, set[str]] = {}
    for f in sorted_files:
        fid = file_ids[f.rel_path]
        parts = f.rel_path.split("/")
        for idx in range(len(parts)):
            suf = "/".join(parts[idx:])
            suffix_owners.setdefault(suf, set()).add(fid)
    unique_path_suffix = {
        suf: next(iter(owners)) for suf, owners in suffix_owners.items() if len(owners) == 1
    }
    return file_id_by_rel, unique_path_suffix


def _compute_leaf_mods(
    sorted_files: list[FileInfo], file_id_by_mod: dict[str, str]
) -> dict[str, list[str]]:
    by_leaf: dict[str, list[str]] = {}
    for f in sorted_files:
        if not f.module:
            continue
        leaf = f.module.rsplit(".", 1)[-1]
        if not leaf or leaf in _STDLIB_NAMES or leaf in file_id_by_mod:
            continue
        bucket = by_leaf.setdefault(leaf, [])
        if f.module not in bucket:
            bucket.append(f.module)
    return by_leaf


def _build_index(
    sorted_files: list[FileInfo],
    file_ids: dict[str, str],
    nodes: list[CodeNode],
    scan_prefixes: list[str] | None = None,
) -> _SymbolIndex:
    file_by_id = {file_ids[f.rel_path]: f for f in sorted_files}
    node_by_id = {n.id: n for n in nodes}
    file_id_by_rel, unique_path_suffix = _compute_path_index(sorted_files, file_ids)
    file_aliases = _compute_file_aliases(sorted_files, file_ids, scan_prefixes)
    file_id_by_mod: dict[str, str] = {}
    for f in sorted_files:
        fid = file_ids[f.rel_path]
        for mod in sorted(file_aliases[fid]):
            file_id_by_mod.setdefault(mod, fid)
    leaf_mods = _compute_leaf_mods(sorted_files, file_id_by_mod)

    mod_syms: dict[tuple[str, str], str] = {}
    mod_cls: dict[tuple[str, str], dict[str, str]] = {}
    loc_syms: dict[str, dict[str, str]] = {fid: {} for fid in file_by_id}
    loc_cls: dict[str, dict[str, dict[str, str]]] = {fid: {} for fid in file_by_id}
    nodes_by_file: dict[str, list[CodeNode]] = {fid: [] for fid in file_by_id}
    proj_methods: dict[str, set[str]] = {}

    for node in nodes:
        nodes_by_file[node.file_id].append(node)
        aliases = file_aliases[node.file_id]
        loc_syms[node.file_id][node.qualname] = node.id
        for mod in aliases:
            mod_syms.setdefault((mod, node.qualname), node.id)
        if node.class_name:
            method = node.qualname.split(".", 1)[-1]
            loc_cls[node.file_id].setdefault(node.class_name, {})[method] = node.id
            proj_methods.setdefault(method, set()).add(node.id)
            for mod in aliases:
                mod_cls.setdefault((mod, node.class_name), {})[method] = node.id

    local_class_consts: dict[str, dict[str, dict[str, str | list[str]]]] = {
        fid: {} for fid in file_by_id
    }
    module_class_consts: dict[tuple[str, str], dict[str, str | list[str]]] = {}
    local_class_const_exprs: dict[str, dict[str, dict[str, ast.expr]]] = {
        fid: {} for fid in file_by_id
    }
    module_class_const_exprs: dict[tuple[str, str], dict[str, ast.expr]] = {}
    for f in sorted_files:
        fid = file_ids[f.rel_path]
        aliases = file_aliases[fid]
        for cls_name, c_vals in f.class_constants.items():
            local_class_consts[fid][cls_name] = dict(c_vals)
            for mod in aliases:
                module_class_consts.setdefault((mod, cls_name), dict(c_vals))
        for cls_name, c_exprs in f.class_const_exprs.items():
            local_class_const_exprs[fid][cls_name] = dict(c_exprs)
            for mod in aliases:
                module_class_const_exprs.setdefault((mod, cls_name), dict(c_exprs))

    internal_roots = {mod.split(".", 1)[0] for mod in file_id_by_mod if mod}
    return _SymbolIndex(
        file_by_id=file_by_id,
        node_by_id=node_by_id,
        file_id_by_mod=file_id_by_mod,
        file_id_by_rel=file_id_by_rel,
        unique_path_suffix=unique_path_suffix,
        nodes_by_file=nodes_by_file,
        file_aliases=file_aliases,
        leaf_mods=leaf_mods,
        module_symbols=mod_syms,
        module_classes=mod_cls,
        local_symbols=loc_syms,
        local_classes=loc_cls,
        project_methods=proj_methods,
        internal_roots=internal_roots,
        local_class_consts=local_class_consts,
        module_class_consts=module_class_consts,
        local_class_const_exprs=local_class_const_exprs,
        module_class_const_exprs=module_class_const_exprs,
    )


def _common_pkg_depth(mod_a: str, mod_b: str) -> int:
    pkg_a = mod_a.split(".")[:-1]
    pkg_b = mod_b.split(".")[:-1]
    depth = 0
    for pa, pb in zip(pkg_a, pkg_b, strict=False):
        if pa != pb:
            break
        depth += 1
    return depth


def _resolve_leaf_mod(mod: str, finfo: FileInfo | None, idx: _SymbolIndex) -> str | None:
    if "." in mod or mod in _STDLIB_NAMES:
        return None
    owners = idx.leaf_mods.get(mod, [])
    if not owners:
        return None
    if len(owners) == 1:
        return owners[0]
    if finfo is not None and finfo.module:
        scored = [(_common_pkg_depth(finfo.module, cand), cand) for cand in owners]
        best_depth = max(d for d, _ in scored)
        if best_depth >= 1:
            top = [cand for d, cand in scored if d == best_depth]
            if len(top) == 1:
                return top[0]
    return None


def _candidate_modules(
    mod: str, finfo: FileInfo | None, idx: _SymbolIndex, *, allow_leaf: bool = True
) -> list[str]:
    if not mod:
        return []
    cands = [mod]
    if finfo is not None and "." in finfo.module and mod.split(".", 1)[0] not in _STDLIB_NAMES:
        pkg = finfo.module.rsplit(".", 1)[0]
        sib = f"{pkg}.{mod}"
        if sib != mod and sib in idx.file_id_by_mod:
            cands.append(sib)
    if allow_leaf:
        leaf_mod = _resolve_leaf_mod(mod, finfo, idx)
        if leaf_mod and leaf_mod not in cands:
            cands.append(leaf_mod)
    return cands


def _pick_class_entry(
    file_id: str, cls_name: str, idx: _SymbolIndex, prefer_exec: bool = False
) -> str | None:
    methods = _class_methods_by_location(file_id, cls_name, idx)
    if prefer_exec:
        return methods.get("execute") or methods.get("poke") or methods.get("__init__")
    return methods.get("__init__")


def _resolve_sym_in_mod(
    mod: str,
    sym: str,
    idx: _SymbolIndex,
    prefer_exec: bool = False,
    depth: int = 0,
) -> str | None:
    if (mod, sym) in idx.module_symbols:
        return idx.module_symbols[(mod, sym)]
    if (mod, sym) in idx.module_classes:
        owner_fid = idx.file_id_by_mod.get(mod)
        if owner_fid:
            return _pick_class_entry(owner_fid, sym, idx, prefer_exec=prefer_exec)
        return idx.module_classes[(mod, sym)].get("__init__")
    if depth >= 5:
        return None
    owner_fid = idx.file_id_by_mod.get(mod)
    if not owner_fid:
        return None
    owner_finfo = idx.file_by_id[owner_fid]
    reexport = owner_finfo.imports.get(sym, "")
    if reexport and "." in reexport:
        next_mod, next_sym = reexport.rsplit(".", 1)
        for cand_mod in _candidate_modules(next_mod, owner_finfo, idx):
            hit = _resolve_sym_in_mod(
                cand_mod, next_sym, idx, prefer_exec=prefer_exec, depth=depth + 1
            )
            if hit:
                return hit
    return None


def _resolve_class_in_mod(
    mod: str, cls_name: str, idx: _SymbolIndex, depth: int = 0
) -> tuple[str, str] | None:
    if (mod, cls_name) in idx.module_classes or (mod, cls_name) in idx.module_class_consts:
        owner_fid = idx.file_id_by_mod.get(mod)
        if owner_fid:
            return owner_fid, cls_name
    if depth >= 5:
        return None
    owner_fid = idx.file_id_by_mod.get(mod)
    if not owner_fid:
        return None
    owner_finfo = idx.file_by_id[owner_fid]
    top_cls = cls_name.split(".", 1)[0]
    reexport = owner_finfo.imports.get(cls_name, "") or owner_finfo.imports.get(top_cls, "")
    if reexport and "." in reexport:
        next_mod, next_top = reexport.rsplit(".", 1)
        next_cls = cls_name if "." not in cls_name else f"{next_top}.{cls_name.split('.', 1)[1]}"
        if "." not in cls_name:
            next_cls = next_top
        for cand_mod in _candidate_modules(next_mod, owner_finfo, idx):
            hit = _resolve_class_in_mod(cand_mod, next_cls, idx, depth=depth + 1)
            if hit is not None:
                return hit
    return None


def _resolve_imported_class_loc(
    parts: list[str],
    cls_name: str,
    finfo: FileInfo,
    idx: _SymbolIndex,
    eff_imports: dict[str, str],
) -> tuple[str, str] | None:
    base = eff_imports[parts[0]]
    if "." in base:
        b_mod, b_cls = base.rsplit(".", 1)
        nested_cls = f"{b_cls}.{'.'.join(parts[1:])}"
        for cand_mod in _candidate_modules(b_mod, finfo, idx):
            hit = _resolve_class_in_mod(cand_mod, nested_cls, idx)
            if hit is not None:
                return hit
    mod = ".".join([base, *parts[1:-1]]) if len(parts) > 2 else base
    for cand_mod in _candidate_modules(mod, finfo, idx):
        hit = _resolve_class_in_mod(cand_mod, cls_name, idx)
        if hit is not None:
            return hit
    return None


def _resolve_class_location(
    class_expr: str,
    file_id: str,
    finfo: FileInfo,
    idx: _SymbolIndex,
    eff_imports: dict[str, str],
    eff_mod_imports: set[str],
) -> tuple[str, str] | None:
    if "." not in class_expr:
        if class_expr in idx.local_classes[file_id] or class_expr in idx.local_class_consts[file_id]:
            return file_id, class_expr
        imported = eff_imports.get(class_expr, "")
        if "." in imported:
            mod, cls_name = imported.rsplit(".", 1)
            for cand_mod in _candidate_modules(mod, finfo, idx):
                hit = _resolve_class_in_mod(cand_mod, cls_name, idx)
                if hit is not None:
                    return hit
        return None
    if class_expr in idx.local_class_consts[file_id]:
        return file_id, class_expr
    mod_prefix, cls_name = class_expr.rsplit(".", 1)
    if mod_prefix in eff_mod_imports:
        for cand_mod in _candidate_modules(mod_prefix, finfo, idx):
            hit = _resolve_class_in_mod(cand_mod, cls_name, idx)
            if hit is not None:
                return hit
    parts = class_expr.split(".")
    if parts[0] in eff_imports:
        return _resolve_imported_class_loc(parts, cls_name, finfo, idx, eff_imports)
    return None


def _class_methods_by_location(
    file_id: str,
    cls_name: str,
    idx: _SymbolIndex,
    visited: set[tuple[str, str]] | None = None,
) -> dict[str, str]:
    seen = set() if visited is None else visited
    key = (file_id, cls_name)
    if key in seen or len(seen) >= 8:
        return {}
    seen.add(key)
    methods = dict(idx.local_classes.get(file_id, {}).get(cls_name, {}))
    finfo = idx.file_by_id.get(file_id)
    if finfo is None:
        return methods
    for base_expr in finfo.class_bases.get(cls_name, ()):
        base_loc = _resolve_class_location(
            base_expr, file_id, finfo, idx, finfo.imports, finfo.module_imports
        )
        if base_loc is not None:
            for m_name, m_id in _class_methods_by_location(
                base_loc[0], base_loc[1], idx, seen
            ).items():
                methods.setdefault(m_name, m_id)
    return methods


def _lookup_class_methods(
    class_expr: str,
    file_id: str,
    finfo: FileInfo,
    idx: _SymbolIndex,
    eff_imports: dict[str, str],
    eff_mod_imports: set[str],
) -> dict[str, str]:
    """Return `{method_name: node_id}` if `class_expr` refers to a project class."""
    loc = _resolve_class_location(class_expr, file_id, finfo, idx, eff_imports, eff_mod_imports)
    if loc is None:
        return {}
    return _class_methods_by_location(loc[0], loc[1], idx)


def _lookup_dotted_target(
    dotted: str, finfo: FileInfo, idx: _SymbolIndex, prefer_exec: bool = False
) -> str | None:
    """Resolve `pkg.mod.fn` or `pkg.mod.Class` (to `__init__` or `execute`)."""
    if "." not in dotted:
        return None
    mod_part, sym = dotted.rsplit(".", 1)
    for cand_mod in _candidate_modules(mod_part, finfo, idx):
        hit = _resolve_sym_in_mod(cand_mod, sym, idx, prefer_exec=prefer_exec)
        if hit:
            return hit
    return None


def _lookup_attr_class_in_bases(
    file_id: str,
    cls_name: str,
    attr_name: str,
    idx: _SymbolIndex,
    visited: set[tuple[str, str]] | None = None,
) -> tuple[str, str] | None:
    seen = set() if visited is None else visited
    key = (file_id, cls_name)
    if key in seen or len(seen) >= 8:
        return None
    seen.add(key)
    finfo = idx.file_by_id.get(file_id)
    if finfo is None:
        return None
    cls_expr = finfo.class_attr_classes.get(cls_name, {}).get(attr_name)
    if cls_expr:
        return file_id, cls_expr
    for base_expr in finfo.class_bases.get(cls_name, ()):
        base_loc = _resolve_class_location(
            base_expr, file_id, finfo, idx, finfo.imports, finfo.module_imports
        )
        if base_loc is not None:
            hit = _lookup_attr_class_in_bases(base_loc[0], base_loc[1], attr_name, idx, seen)
            if hit is not None:
                return hit
    return None


def _resolve_single_name(
    name: str,
    caller: CodeNode,
    finfo: FileInfo,
    idx: _SymbolIndex,
    eff_imports: dict[str, str],
    prefer_exec: bool = False,
    _alias_depth: int = 0,
) -> tuple[str | None, str]:
    fid = caller.file_id
    for scoped in (f"{caller.qualname}.{name}", f"{caller.enclosing_func}.{name}" if caller.enclosing_func else ""):
        if scoped and scoped in idx.local_symbols[fid]:
            return idx.local_symbols[fid][scoped], ""
    if name in idx.local_symbols[fid]:
        return idx.local_symbols[fid][name], ""
    if name in idx.local_classes[fid]:
        return _pick_class_entry(fid, name, idx, prefer_exec=prefer_exec), ""
    if name in eff_imports:
        return _lookup_dotted_target(eff_imports[name], finfo, idx, prefer_exec=prefer_exec), ""
    if _alias_depth < 2:
        alias_chain = caller.var_aliases.get(name) or finfo.module_var_aliases.get(name)
        if alias_chain:
            if len(alias_chain) == 1 and alias_chain[0] != name:
                return _resolve_single_name(
                    alias_chain[0], caller, finfo, idx, eff_imports,
                    prefer_exec=prefer_exec, _alias_depth=_alias_depth + 1,
                )
            if len(alias_chain) >= 2:
                eff_mod = finfo.module_imports | caller.local_module_imports
                return _resolve_chain(
                    alias_chain, caller, finfo, idx, eff_imports, eff_mod, prefer_exec=prefer_exec
                )
    if name in caller.param_names:
        return None, f"callback parameter '{name}'"
    return None, ""


def _resolve_imported_chain(
    chain: tuple[str, ...],
    finfo: FileInfo,
    idx: _SymbolIndex,
    eff_imports: dict[str, str],
    eff_mod_imports: set[str],
    prefer_exec: bool = False,
) -> str | None:
    for k in range(len(chain) - 1, 0, -1):
        mod_candidate = ".".join(chain[:k])
        if mod_candidate in eff_mod_imports:
            for cand_mod in _candidate_modules(mod_candidate, finfo, idx):
                target = _match_module_remainder(cand_mod, chain[k:], idx, prefer_exec=prefer_exec)
                if target:
                    return target
    head = chain[0]
    if head in eff_imports:
        base = eff_imports[head]
        for k in range(len(chain) - 1, 0, -1):
            mod = ".".join([base, *chain[1:k]]) if k > 1 else base
            for cand_mod in _candidate_modules(mod, finfo, idx):
                target = _match_module_remainder(cand_mod, chain[k:], idx, prefer_exec=prefer_exec)
                if target:
                    return target
    return None


def _resolve_var_method(
    var_expr: str,
    method: str,
    fid: str,
    finfo: FileInfo,
    idx: _SymbolIndex,
    eff_imports: dict[str, str],
    eff_mod_imports: set[str],
) -> str | None:
    methods = _lookup_class_methods(var_expr, fid, finfo, idx, eff_imports, eff_mod_imports)
    if method in methods:
        return methods[method]
    if "." not in var_expr and var_expr in idx.local_symbols[fid]:
        fn_id = idx.local_symbols[fid][var_expr]
    elif "." not in var_expr and var_expr in eff_imports:
        fn_id = _lookup_dotted_target(eff_imports[var_expr], finfo, idx)
    else:
        fn_id = _lookup_dotted_target(var_expr, finfo, idx)
    if not fn_id:
        return None
    fn_node = idx.node_by_id.get(fn_id)
    if fn_node is None or not fn_node.return_type:
        return None
    fn_finfo = idx.file_by_id[fn_node.file_id]
    ret_methods = _lookup_class_methods(
        fn_node.return_type,
        fn_node.file_id,
        fn_finfo,
        idx,
        {**fn_finfo.imports, **fn_node.local_imports},
        fn_finfo.module_imports | fn_node.local_module_imports,
    )
    return ret_methods.get(method)


def _resolve_chain(
    chain: tuple[str, ...],
    caller: CodeNode,
    finfo: FileInfo,
    idx: _SymbolIndex,
    eff_imports: dict[str, str],
    eff_mod_imports: set[str],
    prefer_exec: bool = False,
) -> tuple[str | None, str]:
    fid = caller.file_id
    head, tail = chain[0], chain[1:]

    if len(chain) == 2 and head in {"self", "cls"} and caller.class_name:
        methods = _class_methods_by_location(fid, caller.class_name, idx)
        return methods.get(tail[0]), ""

    if len(chain) == 3 and head == "self" and caller.class_name:
        attr_info = _lookup_attr_class_in_bases(fid, caller.class_name, chain[1], idx)
        if attr_info is not None:
            def_fid, attr_cls = attr_info
            def_finfo = idx.file_by_id[def_fid]
            methods = _lookup_class_methods(
                attr_cls, def_fid, def_finfo, idx, def_finfo.imports, def_finfo.module_imports
            )
            if chain[2] in methods:
                return methods[chain[2]], ""

    if len(chain) == 2 and head in caller.var_classes:
        target = _resolve_var_method(
            caller.var_classes[head], tail[0], fid, finfo, idx, eff_imports, eff_mod_imports
        )
        if target is not None:
            return target, ""

    cls_methods = _lookup_class_methods(
        ".".join(chain[:-1]), fid, finfo, idx, eff_imports, eff_mod_imports
    )
    if chain[-1] in cls_methods:
        return cls_methods[chain[-1]], ""

    imported_target = _resolve_imported_chain(
        chain, finfo, idx, eff_imports, eff_mod_imports, prefer_exec=prefer_exec
    )
    if imported_target is not None:
        return imported_target, ""

    eff_mod_roots = {m.split(".", 1)[0] for m in eff_mod_imports}
    if (
        len(chain) == 2
        and head not in eff_imports
        and head not in eff_mod_roots
        and head not in caller.var_classes
        and head not in _EXTERNAL_RECEIVER_NAMES
    ):
        method = chain[1]
        is_dunder = method.startswith("__") and method.endswith("__")
        if not is_dunder and method in idx.project_methods and method not in _GENERIC_METHODS:
            return None, f"untyped receiver method '.{method}()'"
    return None, ""


def _match_module_remainder(
    mod: str, rem: tuple[str, ...], idx: _SymbolIndex, prefer_exec: bool = False
) -> str | None:
    if len(rem) == 1:
        return _resolve_sym_in_mod(mod, rem[0], idx, prefer_exec=prefer_exec)
    if len(rem) == 2:
        cls_loc = _resolve_class_in_mod(mod, rem[0], idx)
        if cls_loc is not None:
            return _class_methods_by_location(cls_loc[0], cls_loc[1], idx).get(rem[1])
    return None


def _pick_file_target_node(dst_fid: str, subcommand: str, idx: _SymbolIndex) -> str | None:
    nodes = idx.nodes_by_file.get(dst_fid, [])
    if subcommand:
        for n in nodes:
            if n.trigger == "cli" and (
                n.name == subcommand or n.route_label == f"CLI {subcommand}"
            ):
                return n.id
    for n in nodes:
        if n.trigger in {"main", "script"}:
            return n.id
    cli_nodes = [n for n in nodes if n.trigger == "cli"]
    if len(cli_nodes) == 1:
        return cli_nodes[0].id
    top_fns = [n for n in nodes if n.kind == "function" and not n.class_name]
    for pref in ("main", "run"):
        for n in top_fns:
            if n.name == pref:
                return n.id
    if len(top_fns) == 1:
        return top_fns[0].id
    return None


def _resolve_script_file_id(script_ref: str, idx: _SymbolIndex) -> str | None:
    norm = script_ref.replace("\\", "/").lstrip("./")
    if dst_fid := idx.file_id_by_rel.get(norm):
        return dst_fid
    matches = [fid for rel, fid in idx.file_id_by_rel.items() if norm.endswith("/" + rel)]
    if len(matches) == 1:
        return matches[0]
    if dst_fid := idx.unique_path_suffix.get(norm):
        return dst_fid
    parts = [p for p in norm.split("/") if p]
    for start in range(1, len(parts)):
        suf = "/".join(parts[start:])
        if dst_fid := idx.unique_path_suffix.get(suf):
            return dst_fid
    return None


def _resolve_script_or_module_ref(
    call: CallSite, caller: CodeNode, finfo: FileInfo, idx: _SymbolIndex
) -> str | None:
    dst_fid: str | None = None
    if call.script_ref:
        dst_fid = _resolve_script_file_id(call.script_ref, idx)
    elif call.module_ref:
        dst_fid = _resolve_import_file_id(call.module_ref, finfo, idx)
    if not dst_fid or dst_fid == caller.file_id:
        return None
    return _pick_file_target_node(dst_fid, call.subcommand, idx)


def _resolve_attr_call(
    call: CallSite, caller: CodeNode, finfo: FileInfo, idx: _SymbolIndex
) -> tuple[str | None, str]:
    eff_imports = {**finfo.imports, **caller.local_imports} if caller.local_imports else finfo.imports
    eff_mod_imports = (
        finfo.module_imports | caller.local_module_imports
        if caller.local_module_imports
        else finfo.module_imports
    )
    if len(call.attr_chain) == 1:
        return _resolve_single_name(
            call.attr_chain[0],
            caller,
            finfo,
            idx,
            eff_imports,
            prefer_exec=call.is_operator_call,
        )
    if len(call.attr_chain) >= 2:
        return _resolve_chain(
            call.attr_chain,
            caller,
            finfo,
            idx,
            eff_imports,
            eff_mod_imports,
            prefer_exec=call.is_operator_call,
        )
    return None, ""


def _resolve_call(
    call: CallSite, caller: CodeNode, finfo: FileInfo, idx: _SymbolIndex
) -> tuple[str | None, str]:
    if call.is_dynamic:
        return None, call.dynamic_reason
    if call.script_ref or call.module_ref:
        return _resolve_script_or_module_ref(call, caller, finfo, idx), ""
    if call.is_callable_ref:
        target_id, _ = _resolve_attr_call(call, caller, finfo, idx)
        target_node = idx.node_by_id.get(target_id) if target_id else None
        if (
            target_node is None
            or target_node.kind not in {"function", "entrypoint"}
            or target_node.qualname.endswith(".__init__")
        ):
            return None, ""
        return target_id, ""
    return _resolve_attr_call(call, caller, finfo, idx)


def _artifact_display_name(path_str: str) -> str:
    name = Path(path_str).name
    return name or path_str


def _resolve_import_file_id(
    target_mod: str, finfo: FileInfo, idx: _SymbolIndex, *, allow_leaf: bool = True
) -> str | None:
    for cand in _candidate_modules(target_mod, finfo, idx, allow_leaf=allow_leaf):
        fid = idx.file_id_by_mod.get(cand)
        if fid:
            return fid
    return None


def _mod_defines_symbol(mod: str, sym: str, idx: _SymbolIndex) -> bool:
    if _resolve_sym_in_mod(mod, sym, idx) is not None:
        return True
    if _resolve_class_in_mod(mod, sym, idx) is not None:
        return True
    owner_fid = idx.file_id_by_mod.get(mod)
    if not owner_fid:
        return False
    owner_finfo = idx.file_by_id[owner_fid]
    return sym in owner_finfo.constants or sym in owner_finfo.var_classes


def _add_single_import_edge(
    target: str,
    finfo: FileInfo,
    src_fid: str,
    idx: _SymbolIndex,
    ensure: object,
    resolved_leaf_imports: dict[str, set[str]],
) -> None:
    mod_part = target.rsplit(".", 1)[0] if "." in target else target
    dst_fid = _resolve_import_file_id(target, finfo, idx, allow_leaf=False)
    if dst_fid and dst_fid != src_fid:
        ensure(src_fid, dst_fid)  # type: ignore[operator]
        return
    mod_fid = _resolve_import_file_id(mod_part, finfo, idx, allow_leaf=False)
    if mod_fid and mod_fid != src_fid:
        item = ensure(src_fid, mod_fid)  # type: ignore[operator]
        if "." in target:
            item["symbols"].add(target.rsplit(".", 1)[1])
        return
    if "." not in target:
        return
    sym = target.rsplit(".", 1)[1]
    leaf_mod = _resolve_leaf_mod(mod_part, finfo, idx)
    leaf_fid = idx.file_id_by_mod.get(leaf_mod) if leaf_mod and _mod_defines_symbol(leaf_mod, sym, idx) else None
    if leaf_fid and leaf_fid != src_fid:
        item = ensure(src_fid, leaf_fid)  # type: ignore[operator]
        item["symbols"].add(sym)
        resolved_leaf_imports.setdefault(src_fid, set()).add(mod_part)


def _add_import_file_edges(
    finfo: FileInfo,
    src_fid: str,
    file_nodes: list[CodeNode],
    idx: _SymbolIndex,
    ensure: object,
    resolved_leaf_imports: dict[str, set[str]],
) -> None:
    merged_imports = dict(finfo.imports)
    merged_mods = set(finfo.module_imports)
    for node in file_nodes:
        merged_imports.update(node.local_imports)
        merged_mods.update(node.local_module_imports)
    for mod in sorted(merged_mods):
        dst_fid = _resolve_import_file_id(mod, finfo, idx, allow_leaf=False)
        if dst_fid and dst_fid != src_fid:
            ensure(src_fid, dst_fid)  # type: ignore[operator]
    for target in sorted(merged_imports.values()):
        _add_single_import_edge(target, finfo, src_fid, idx, ensure, resolved_leaf_imports)


def _collect_file_edges(
    sorted_files: list[FileInfo],
    file_ids: dict[str, str],
    nodes: list[CodeNode],
    call_edges: dict[tuple[str, str], dict],
    idx: _SymbolIndex,
    resolved_leaf_imports: dict[str, set[str]],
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

    nodes_by_fid: dict[str, list[CodeNode]] = {}
    for node in nodes:
        nodes_by_fid.setdefault(node.file_id, []).append(node)

    for finfo in sorted_files:
        src_fid = file_ids[finfo.rel_path]
        _add_import_file_edges(
            finfo, src_fid, nodes_by_fid.get(src_fid, []), idx, ensure, resolved_leaf_imports
        )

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


def _has_file_ep(target_id: str, idx: _SymbolIndex) -> bool:
    node = idx.node_by_id.get(target_id)
    if node is None:
        return False
    if node.trigger in {"main", "script", "cli"}:
        return True
    return any(n.trigger in {"main", "script", "cli"} for n in idx.nodes_by_file.get(node.file_id, ()))


def _file_imports_file(src_fid: str, dst_fid: str, idx: _SymbolIndex) -> bool:
    if src_fid == dst_fid:
        return False
    finfo = idx.file_by_id.get(src_fid)
    if finfo is None:
        return False
    mods = set(finfo.module_imports)
    imports = dict(finfo.imports)
    for node in idx.nodes_by_file.get(src_fid, ()):
        mods.update(node.local_module_imports)
        imports.update(node.local_imports)
    for mod in mods:
        if _resolve_import_file_id(mod, finfo, idx, allow_leaf=True) == dst_fid:
            return True
    for target in imports.values():
        mod_part = target.rsplit(".", 1)[0] if "." in target else target
        if (
            _resolve_import_file_id(target, finfo, idx, allow_leaf=True) == dst_fid
            or _resolve_import_file_id(mod_part, finfo, idx, allow_leaf=True) == dst_fid
        ):
            return True
    return False


def _dedup_hits_by_target(hits: list[tuple[CallSite, str]]) -> list[tuple[CallSite, str]]:
    best: dict[str, tuple[CallSite, str]] = {}
    order: list[str] = []
    prio = {"scalar": 0, "cmd": 1, "single_seq": 2, "multi": 3}
    for call, tid in hits:
        if tid not in best:
            best[tid] = (call, tid)
            order.append(tid)
            continue
        prev_call, _ = best[tid]
        cur_rank = (prio.get(call.seq_kind, 4), -len(call.script_ref or call.module_ref))
        prev_rank = (prio.get(prev_call.seq_kind, 4), -len(prev_call.script_ref or prev_call.module_ref))
        if cur_rank < prev_rank:
            best[tid] = (call, tid)
    return [best[tid] for tid in order]


def _narrow_if_any(
    hits: list[tuple[CallSite, str]], keep_fn: object
) -> list[tuple[CallSite, str]]:
    subset = [h for h in hits if keep_fn(h)]  # type: ignore[operator]
    return subset if subset else hits


def _filter_cmd_group_hits(
    hits: list[tuple[CallSite, str]], idx: _SymbolIndex
) -> list[tuple[CallSite, str]]:
    filtered = [
        (call, tid)
        for call, tid in hits
        if not (call.seq_kind == "multi" and not _has_file_ep(tid, idx))
    ]
    filtered = _dedup_hits_by_target(filtered)
    if len(filtered) <= 1:
        return filtered
    filtered = _narrow_if_any(filtered, lambda h: _has_file_ep(h[1], idx))
    if len(filtered) <= 1:
        return filtered
    fids = {h[1]: idx.node_by_id[h[1]].file_id for h in filtered if h[1] in idx.node_by_id}
    imported_by_sibling = {
        tid
        for tid, fid in fids.items()
        if any(other_fid != fid and _file_imports_file(other_fid, fid, idx) for other_fid in fids.values())
    }
    filtered = _narrow_if_any(filtered, lambda h: h[1] not in imported_by_sibling)
    if len(filtered) <= 1:
        return filtered
    filtered = _narrow_if_any(filtered, lambda h: h[0].seq_kind != "multi")
    if len(filtered) <= 1:
        return filtered
    return _narrow_if_any(filtered, lambda h: h[0].seq_kind != "single_seq")


_BUILTIN_NAMES = frozenset(dir(builtins))
_DATA_IO_SUFFIXES = (
    "_table",
    "_dataset",
    "_delta",
    "_parquet",
    "_csv",
    "_json",
    "_bq",
    "_bigquery",
    "_iceberg",
    "_hive",
    "_lake",
    "_storage",
    "_s3",
    "_gcs",
    "_data",
    "_file",
    "_orc",
    "_avro",
    "_excel",
    "_feather",
    "_pickle",
)
_ZONE_KEYS = ("zone", "layer", "catalog", "bucket")
_NS_KEYS = ("namespace", "schema", "database", "db")
_DS_KEYS = (
    "dataset",
    "table",
    "table_name",
    "table_id",
    "path",
    "filepath",
    "filepath_or_buffer",
    "uri",
    "location",
    "destination",
)
_PART_KEYS = ("partition_by", "partitionBy", "partition_cols", "partitions")
_SQL_KW = frozenset({"SELECT", "WITH", "INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER"})


def _record_resolved_call(
    caller: CodeNode,
    call: CallSite,
    target_id: str,
    finfo: FileInfo,
    sym_idx: _SymbolIndex,
    call_edges: dict[tuple[str, str], dict],
    call_target_map: dict[tuple[str, int, str], str],
    resolved_leaf_imports: dict[str, set[str]],
    seen_calls: set[tuple[str, str, int, str, str]],
) -> bool:
    call_target_map[(caller.id, call.line, call.callee_expr)] = target_id
    sig = (caller.id, target_id, call.line, call.args_text, call.scope)
    bucket = call_edges.setdefault(
        (caller.id, target_id),
        {"calls": [], "parallel": False, "parallel_kinds": set()},
    )
    added = False
    if sig not in seen_calls:
        seen_calls.add(sig)
        bucket["calls"].append(
            {
                "line": call.line,
                "args": call.args_text,
                "section": call.section,
                "scope": call.scope,
            }
        )
        added = True
    if call.parallel:
        bucket["parallel"] = True
        if call.parallel_kind:
            bucket["parallel_kinds"].add(call.parallel_kind)
    if not (call.script_ref or call.module_ref):
        target_node = sym_idx.node_by_id.get(target_id)
        if target_node is not None and target_node.file_id != caller.file_id:
            dst_mod = sym_idx.file_by_id[target_node.file_id].module
            leaf = dst_mod.rsplit(".", 1)[-1] if dst_mod else ""
            if leaf and leaf in finfo.all_imports and leaf not in sym_idx.file_id_by_mod:
                resolved_leaf_imports.setdefault(caller.file_id, set()).add(leaf)
    return added


def _resolve_value_chain(
    chain: tuple[str, ...],
    finfo: FileInfo,
    idx: _SymbolIndex,
    caller: CodeNode | None = None,
) -> str | None:
    if not chain:
        return None
    if caller is not None:
        eff_imports = {**finfo.imports, **caller.local_imports} if caller.local_imports else finfo.imports
        eff_mods = (
            finfo.module_imports | caller.local_module_imports
            if caller.local_module_imports
            else finfo.module_imports
        )
        if len(chain) == 1:
            tid, _ = _resolve_single_name(chain[0], caller, finfo, idx, eff_imports)
            return tid
        tid, _ = _resolve_chain(chain, caller, finfo, idx, eff_imports, eff_mods)
        return tid
    fid = idx.file_id_by_mod.get(finfo.module) or next(
        (k for k, v in idx.file_by_id.items() if v is finfo), ""
    )
    if len(chain) == 1:
        name = chain[0]
        if fid and name in idx.local_symbols.get(fid, {}):
            return idx.local_symbols[fid][name]
        if fid and name in idx.local_classes.get(fid, {}):
            return _pick_class_entry(fid, name, idx)
        if name in finfo.imports:
            return _lookup_dotted_target(finfo.imports[name], finfo, idx)
        return None
    if fid:
        cls_methods = _lookup_class_methods(
            ".".join(chain[:-1]), fid, finfo, idx, finfo.imports, finfo.module_imports
        )
        if chain[-1] in cls_methods:
            return cls_methods[chain[-1]]
    return _resolve_imported_chain(chain, finfo, idx, finfo.imports, finfo.module_imports)


def _resolve_all_value_refs(
    sorted_files: list[FileInfo], nodes: list[CodeNode], sym_idx: _SymbolIndex
) -> set[str]:
    """Resolve non-call value references (args, defaults, decorators, aliases) without diagnostics."""
    referenced: set[str] = set()
    for caller in nodes:
        finfo = sym_idx.file_by_id[caller.file_id]
        for ref in caller.value_refs:
            tid = _resolve_value_chain(ref.chain, finfo, sym_idx, caller=caller)
            if tid and tid != caller.id:
                referenced.add(tid)
    for finfo in sorted_files:
        for ref in finfo.module_value_refs:
            tid = _resolve_value_chain(ref.chain, finfo, sym_idx, caller=None)
            if tid:
                referenced.add(tid)
    return referenced


def _bind_cb_param(
    param_name: str,
    target_node: CodeNode,
    call: CallSite,
    caller: CodeNode,
    finfo: FileInfo,
    sym_idx: _SymbolIndex,
) -> tuple[str, object]:
    """Return `(status, payload)` for `param_name` passed at `call` to `target_node`."""
    for kw_name, cb_arg in call.kw_cb_args:
        if kw_name == param_name:
            return ("arg", cb_arg)
    params = target_node.params
    if (
        target_node.class_name
        and params
        and params[0]["name"] in {"self", "cls"}
        and "staticmethod" not in " ".join(target_node.decorators)
    ):
        params = params[1:]
    for idx_p, p in enumerate(params):
        if p["name"] != param_name:
            continue
        if p["kind"] == "positional" and not call.has_star_args and idx_p < len(call.pos_cb_args):
            return ("arg", call.pos_cb_args[idx_p])
        if call.has_star_args:
            return ("dynamic", None)
        dflt = p.get("default", "")
        if dflt:
            return ("default", dflt)
        return ("none", None)
    return ("none", None)


def _is_known_external_cb(chain: tuple[str, ...], finfo: FileInfo, idx: _SymbolIndex) -> bool:
    if not chain:
        return False
    head = chain[0]
    if head in _BUILTIN_NAMES or head in _STDLIB_NAMES:
        return True
    if head in finfo.all_imports and head not in idx.internal_roots:
        return True
    imp = finfo.imports.get(head, "")
    return bool(imp and imp.split(".", 1)[0] not in idx.internal_roots and imp.split(".", 1)[0] in finfo.all_imports)


def _emit_cb_edge(
    wrapper: CodeNode,
    target_id: str,
    line: int,
    args_text: str,
    scope: str,
    is_par: bool,
    p_kind: str,
    sym_idx: _SymbolIndex,
    call_edges: dict[tuple[str, str], dict],
    call_target_map: dict[tuple[str, int, str], str],
    resolved_leaf_imports: dict[str, set[str]],
    seen_calls: set[tuple[str, str, int, str, str]],
) -> bool:
    target_node = sym_idx.node_by_id.get(target_id)
    if target_node is None or target_node.id == wrapper.id:
        return False
    w_finfo = sym_idx.file_by_id[wrapper.file_id]
    synth = CallSite(
        callee_expr=target_node.qualname,
        base_name=target_node.name,
        attr_chain=(target_node.name,),
        args_text=args_text,
        arg_names=(),
        line=line,
        parallel=is_par,
        parallel_kind=p_kind,
        scope=scope,
    )
    return _record_resolved_call(
        wrapper, synth, target_id, w_finfo, sym_idx,
        call_edges, call_target_map, resolved_leaf_imports, seen_calls,
    )


def _mark_scoped_edge_parallel(
    caller_id: str,
    target_id: str,
    p_kind: str,
    call_edges: dict[tuple[str, str], dict],
) -> None:
    bucket = call_edges.get((caller_id, target_id))
    if bucket is None:
        return
    bucket["parallel"] = True
    if p_kind:
        bucket["parallel_kinds"].add(p_kind)


def _resolve_default_cb_targets(
    dflt_expr: str,
    wrapper: CodeNode,
    finfo: FileInfo,
    sym_idx: _SymbolIndex,
) -> tuple[bool, list[str]]:
    if dflt_expr == "None":
        return True, []
    try:
        expr = ast.parse(dflt_expr, mode="eval").body
    except SyntaxError:
        return False, []
    chain = _attr_chain(expr)
    if not chain:
        return False, []
    tid = _resolve_value_chain(chain, finfo, sym_idx, caller=wrapper)
    if tid:
        return True, [tid]
    if _is_known_external_cb(chain, finfo, sym_idx):
        return True, []
    return False, []


def _resolve_lambda_cb_arg(
    cb_arg: object,
    wrapper: CodeNode,
    caller: CodeNode,
    cb_line: int,
    is_par: bool,
    p_kind: str,
    sym_idx: _SymbolIndex,
    closure_targets: dict[tuple[str, str], list[str]],
    call_edges: dict[tuple[str, str], dict],
    call_target_map: dict[tuple[str, int, str], str],
    resolved_leaf_imports: dict[str, set[str]],
    seen_calls: set[tuple[str, str, int, str, str]],
) -> None:
    caller_finfo = sym_idx.file_by_id[caller.file_id]
    for lcall in getattr(cb_arg, "lambda_calls", ()):
        targets: list[str] = []
        if len(lcall.attr_chain) == 1 and lcall.attr_chain[0] in caller.nested_closure_names:
            targets = list(closure_targets.get((caller.id, lcall.attr_chain[0]), ()))
        else:
            tid, _ = _resolve_call(lcall, caller, caller_finfo, sym_idx)
            if tid:
                targets = [tid]
        for tid in targets:
            _emit_cb_edge(
                wrapper, tid, cb_line, lcall.args_text, "<lambda>", is_par, p_kind,
                sym_idx, call_edges, call_target_map, resolved_leaf_imports, seen_calls,
            )
            if is_par:
                _mark_scoped_edge_parallel(caller.id, tid, p_kind, call_edges)


def _resolve_single_cb_arg(
    cb_arg: object,
    wrapper: CodeNode,
    param_name: str,
    caller: CodeNode,
    call: CallSite,
    cb_line: int,
    cb_args: str,
    is_par: bool,
    p_kind: str,
    sym_idx: _SymbolIndex,
    closure_targets: dict[tuple[str, str], list[str]],
    call_edges: dict[tuple[str, str], dict],
    call_target_map: dict[tuple[str, int, str], str],
    resolved_leaf_imports: dict[str, set[str]],
    seen_calls: set[tuple[str, str, int, str, str]],
    forwarded: list[tuple[str, str, str, str, bool]],
) -> bool:
    """Resolve one `CallbackArg` passed to `wrapper.param_name`; return True if dynamic."""
    kind = getattr(cb_arg, "kind", "dynamic")
    if kind == "none":
        return False
    if kind == "dynamic":
        return True
    if kind == "lambda":
        _resolve_lambda_cb_arg(
            cb_arg, wrapper, caller, cb_line, is_par, p_kind,
            sym_idx, closure_targets, call_edges, call_target_map,
            resolved_leaf_imports, seen_calls,
        )
        return False
    caller_finfo = sym_idx.file_by_id[caller.file_id]
    args_lbl = cb_args or call.args_text
    chain: tuple[str, ...] = getattr(cb_arg, "chain", ())
    if len(chain) == 1 and chain[0] in caller.nested_closure_names:
        for tid in closure_targets.get((caller.id, chain[0]), ()):
            _emit_cb_edge(
                wrapper, tid, cb_line, args_lbl, chain[0], is_par, p_kind,
                sym_idx, call_edges, call_target_map, resolved_leaf_imports, seen_calls,
            )
            if is_par:
                _mark_scoped_edge_parallel(caller.id, tid, p_kind, call_edges)
        return False
    if len(chain) == 1 and chain[0] in caller.param_names:
        forwarded.append((caller.id, chain[0], wrapper.id, param_name, is_par))
        return False
    tid = _resolve_value_chain(chain, caller_finfo, sym_idx, caller=caller)
    if tid:
        _emit_cb_edge(
            wrapper, tid, cb_line, args_lbl, "", is_par, p_kind,
            sym_idx, call_edges, call_target_map, resolved_leaf_imports, seen_calls,
        )
        return False
    return not _is_known_external_cb(chain, caller_finfo, sym_idx)


def _resolve_param_from_callsites(
    wrapper: CodeNode,
    param_name: str,
    calls_to_param: list[CallSite],
    cs_list: list[tuple[CodeNode, CallSite]],
    closure_targets: dict[tuple[str, str], list[str]],
    sym_idx: _SymbolIndex,
    call_edges: dict[tuple[str, str], dict],
    call_target_map: dict[tuple[str, int, str], str],
    resolved_leaf_imports: dict[str, set[str]],
    seen_calls: set[tuple[str, str, int, str, str]],
    forwarded_edges: list[tuple[str, str, str, str, bool]],
) -> bool:
    w_finfo = sym_idx.file_by_id[wrapper.file_id]
    is_par = any(c.parallel for c in calls_to_param)
    p_kind = next((c.parallel_kind for c in calls_to_param if c.parallel and c.parallel_kind), "")
    cb_line = calls_to_param[0].line if calls_to_param else wrapper.line
    cb_args = calls_to_param[0].args_text if calls_to_param else "()"
    if not cs_list:
        dflt_expr = next((p.get("default", "") for p in wrapper.params if p["name"] == param_name), "")
        ok, tids = _resolve_default_cb_targets(dflt_expr, wrapper, w_finfo, sym_idx) if dflt_expr else (False, [])
        for tid in tids:
            _emit_cb_edge(
                wrapper, tid, cb_line, cb_args, "", is_par, p_kind,
                sym_idx, call_edges, call_target_map, resolved_leaf_imports, seen_calls,
            )
        return not ok

    has_dyn = False
    for caller, call in cs_list:
        status, payload = _bind_cb_param(param_name, wrapper, call, caller, w_finfo, sym_idx)
        if status == "dynamic":
            has_dyn = True
        elif status == "default":
            ok, tids = _resolve_default_cb_targets(str(payload), wrapper, w_finfo, sym_idx)
            for tid in tids:
                _emit_cb_edge(
                    wrapper, tid, cb_line, cb_args or call.args_text, "", is_par, p_kind,
                    sym_idx, call_edges, call_target_map, resolved_leaf_imports, seen_calls,
                )
            has_dyn = has_dyn or not ok
        elif status == "arg" and _resolve_single_cb_arg(
            payload, wrapper, param_name, caller, call, cb_line, cb_args, is_par, p_kind,
            sym_idx, closure_targets, call_edges, call_target_map,
            resolved_leaf_imports, seen_calls, forwarded_edges,
        ):
            has_dyn = True
    return has_dyn


def _propagate_cb_forwarding(
    forwarded_edges: list[tuple[str, str, str, str, bool]],
    dynamic_params: set[tuple[str, str]],
) -> set[str]:
    par_wrappers: set[str] = set()
    for _ in range(4):
        changed = False
        for caller_id, c_param, w_id, w_param, is_par in forwarded_edges:
            if (w_id, w_param) in dynamic_params and (caller_id, c_param) not in dynamic_params:
                dynamic_params.add((caller_id, c_param))
                changed = True
            if is_par or w_id in par_wrappers:
                par_wrappers.add(caller_id)
        if not changed:
            break
    return par_wrappers


def _resolve_callback_callsites(
    cb_param_calls: dict[str, dict[str, list[CallSite]]],
    callsites_by_target: dict[str, list[tuple[CodeNode, CallSite]]],
    closure_targets: dict[tuple[str, str], list[str]],
    sym_idx: _SymbolIndex,
    call_edges: dict[tuple[str, str], dict],
    call_target_map: dict[tuple[str, int, str], str],
    resolved_leaf_imports: dict[str, set[str]],
    seen_calls: set[tuple[str, str, int, str, str]],
    unresolved: list[dict],
) -> set[str]:
    """Resolve wrapper callback parameters at call sites; return parallel-forwarding wrapper IDs."""
    dynamic_params: set[tuple[str, str]] = set()
    forwarded_edges: list[tuple[str, str, str, str, bool]] = []

    for w_id, param_map in cb_param_calls.items():
        wrapper = sym_idx.node_by_id[w_id]
        cs_list = callsites_by_target.get(w_id, [])
        for param_name, calls_to_param in param_map.items():
            if _resolve_param_from_callsites(
                wrapper, param_name, calls_to_param, cs_list, closure_targets,
                sym_idx, call_edges, call_target_map, resolved_leaf_imports,
                seen_calls, forwarded_edges,
            ):
                dynamic_params.add((w_id, param_name))

    par_wrappers = _propagate_cb_forwarding(forwarded_edges, dynamic_params)
    for w_id, param_map in cb_param_calls.items():
        wrapper = sym_idx.node_by_id[w_id]
        for param_name, calls_to_param in param_map.items():
            if (w_id, param_name) in dynamic_params:
                for call in calls_to_param:
                    unresolved.append(
                        {
                            "callerId": wrapper.id,
                            "caller": wrapper.qualname,
                            "file": wrapper.file,
                            "line": call.line,
                            "expr": call.callee_expr,
                            "args": call.args_text,
                            "reason": f"callback parameter '{param_name}'",
                        }
                    )
    return par_wrappers


def _propagate_parallelism(
    nodes: list[CodeNode],
    call_edges: dict[tuple[str, str], dict],
    par_wrappers: set[str],
) -> dict[str, list[str]]:
    """Mark parallel helpers and propagate ⚡ + kinds to call edges into them."""
    helpers: dict[str, set[str]] = {}
    for node in nodes:
        kinds = set(node.parallel_kinds)
        for c in node.source_calls:
            if c.parallel and c.parallel_kind:
                kinds.add(c.parallel_kind)
        if node.parallel_calls > 0 or kinds or node.id in par_wrappers:
            helpers[node.id] = kinds or {"parallel"}

    for (src, dst), entry in call_edges.items():
        if dst in helpers:
            entry["parallel"] = True
            entry["parallel_kinds"].update(helpers[dst])
        elif src in par_wrappers and entry["parallel"]:
            helpers.setdefault(src, set()).update(entry["parallel_kinds"])

    return {nid: sorted(kinds) for nid, kinds in helpers.items()}


def _resolve_all_calls(
    nodes: list[CodeNode], sym_idx: _SymbolIndex
) -> tuple[
    dict[tuple[str, str], dict],
    dict[tuple[str, int, str], str],
    list[dict],
    dict[tuple[str, int, int], list[tuple[str, str]]],
    dict[str, set[str]],
    dict[str, list[str]],
]:
    """Resolve all project call sites, callbacks, parallelism, and high-signal unresolved calls."""
    call_edges: dict[tuple[str, str], dict] = {}
    call_target_map: dict[tuple[str, int, str], str] = {}
    unresolved: list[dict] = []
    cmd_targets: dict[tuple[str, int, int], list[tuple[str, str]]] = {}
    resolved_leaf_imports: dict[str, set[str]] = {}
    seen_calls: set[tuple[str, str, int, str, str]] = set()
    cb_param_calls: dict[str, dict[str, list[CallSite]]] = {}
    callsites_by_target: dict[str, list[tuple[CodeNode, CallSite]]] = {}
    closure_targets: dict[tuple[str, str], list[str]] = {}

    for caller in nodes:
        finfo = sym_idx.file_by_id[caller.file_id]
        cmd_groups: dict[tuple[int, int], list[CallSite]] = {}
        for call in caller.source_calls:
            if call.script_ref or call.module_ref:
                cmd_groups.setdefault((call.line, call.col), []).append(call)
                continue
            target_id, reason = _resolve_call(call, caller, finfo, sym_idx)
            if target_id is not None:
                _record_resolved_call(
                    caller, call, target_id, finfo, sym_idx, call_edges, call_target_map,
                    resolved_leaf_imports, seen_calls,
                )
                callsites_by_target.setdefault(target_id, []).append((caller, call))
                if call.scope and not call.scope.startswith("<"):
                    top_scope = call.scope.split(".", 1)[0]
                    closure_targets.setdefault((caller.id, top_scope), []).append(target_id)
            elif reason.startswith("callback parameter '") and reason.endswith("'"):
                pname = reason[len("callback parameter '") : -1]
                cb_param_calls.setdefault(caller.id, {}).setdefault(pname, []).append(call)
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
        for (line, col), group in cmd_groups.items():
            hits = [
                (c, tid)
                for c in group
                if (tid := _resolve_call(c, caller, finfo, sym_idx)[0]) is not None
            ]
            for call, target_id in _filter_cmd_group_hits(hits, sym_idx):
                _record_resolved_call(
                    caller, call, target_id, finfo, sym_idx, call_edges, call_target_map,
                    resolved_leaf_imports, seen_calls,
                )
                cmd_targets.setdefault((caller.id, line, col), []).append(
                    (call.callee_expr, target_id)
                )

    par_wrappers = _resolve_callback_callsites(
        cb_param_calls, callsites_by_target, closure_targets, sym_idx,
        call_edges, call_target_map, resolved_leaf_imports, seen_calls, unresolved,
    )
    parallel_helpers = _propagate_parallelism(nodes, call_edges, par_wrappers)
    unresolved.sort(key=lambda u: (u["file"], u["line"], u["expr"]))
    return call_edges, call_target_map, unresolved, cmd_targets, resolved_leaf_imports, parallel_helpers


def _lookup_class_const(
    cls_loc: tuple[str, str],
    attr_name: str,
    idx: _SymbolIndex,
    visited: set[tuple[str, str]] | None = None,
) -> tuple[str, str | list[str] | None, ast.expr | None]:
    seen = set() if visited is None else visited
    if cls_loc in seen or len(seen) >= 8:
        return "", None, None
    seen.add(cls_loc)
    fid, cls_name = cls_loc
    vals = idx.local_class_consts.get(fid, {}).get(cls_name, {})
    exprs = idx.local_class_const_exprs.get(fid, {}).get(cls_name, {})
    if attr_name in vals or attr_name in exprs:
        return fid, vals.get(attr_name), exprs.get(attr_name)
    finfo = idx.file_by_id.get(fid)
    if finfo is None:
        return "", None, None
    for base_expr in finfo.class_bases.get(cls_name.rsplit(".", 1)[-1], ()):
        b_loc = _resolve_class_location(base_expr, fid, finfo, idx, finfo.imports, finfo.module_imports)
        if b_loc is not None:
            hit_fid, hit_val, hit_expr = _lookup_class_const(b_loc, attr_name, idx, seen)
            if hit_fid:
                return hit_fid, hit_val, hit_expr
    return "", None, None


def _resolve_imported_const_sym(
    imp: str,
    caller: CodeNode,
    finfo: FileInfo,
    idx: _SymbolIndex,
    depth: int,
) -> str | list[str] | None:
    if "." not in imp:
        return None
    mod_part, sym = imp.rsplit(".", 1)
    for cand_mod in _candidate_modules(mod_part, finfo, idx):
        owner_fid = idx.file_id_by_mod.get(cand_mod)
        if not owner_fid:
            continue
        owner_f = idx.file_by_id[owner_fid]
        if sym in owner_f.constants:
            return owner_f.constants[sym]
        if sym in owner_f.list_constants:
            return owner_f.list_constants[sym]
        if sym in owner_f.const_exprs:
            return _resolve_const_expr(
                owner_f.const_exprs[sym], caller, owner_f, idx, depth + 1, use_caller_locals=False
            )
    return None


def _resolve_const_name(
    name: str,
    caller: CodeNode,
    finfo: FileInfo,
    idx: _SymbolIndex,
    depth: int,
    cls_loc: tuple[str, str] | None = None,
    use_caller_locals: bool = True,
) -> str | list[str] | None:
    if cls_loc is not None:
        owner_fid, val, expr = _lookup_class_const(cls_loc, name, idx)
        if val is not None:
            return val
        if expr is not None and owner_fid in idx.file_by_id:
            return _resolve_const_expr(
                expr, caller, idx.file_by_id[owner_fid], idx, depth + 1,
                cls_loc=(owner_fid, cls_loc[1]), use_caller_locals=False,
            )
    if use_caller_locals:
        if name in caller.local_constants:
            return caller.local_constants[name]
        if name in caller.local_list_constants:
            return caller.local_list_constants[name]
    if name in finfo.constants:
        return finfo.constants[name]
    if name in finfo.list_constants:
        return finfo.list_constants[name]
    if name in finfo.const_exprs:
        return _resolve_const_expr(
            finfo.const_exprs[name], caller, finfo, idx, depth + 1, use_caller_locals=use_caller_locals
        )
    eff_imports = {**finfo.imports, **caller.local_imports} if (use_caller_locals and caller.local_imports) else finfo.imports
    return _resolve_imported_const_sym(eff_imports.get(name, ""), caller, finfo, idx, depth)


def _module_const_candidates(chain: tuple[str, ...], eff_imports: dict[str, str]) -> list[str]:
    cands: list[str] = []
    if chain[0] in eff_imports:
        imp_mod = eff_imports[chain[0]]
        extra = imp_mod if len(chain) == 2 else f"{imp_mod}.{'.'.join(chain[1:-1])}"
        cands.append(extra)
    raw_mod = ".".join(chain[:-1])
    if raw_mod not in cands:
        cands.append(raw_mod)
    return cands


def _resolve_const_attr(
    chain: tuple[str, ...],
    caller: CodeNode,
    finfo: FileInfo,
    idx: _SymbolIndex,
    depth: int,
    use_caller_locals: bool = True,
) -> str | list[str] | None:
    eff_imports = {**finfo.imports, **caller.local_imports} if (use_caller_locals and caller.local_imports) else finfo.imports
    eff_mods = (
        (finfo.module_imports | caller.local_module_imports)
        if (use_caller_locals and caller.local_module_imports)
        else finfo.module_imports
    )
    cls_loc = _resolve_class_location(".".join(chain[:-1]), caller.file_id, finfo, idx, eff_imports, eff_mods)
    if cls_loc is not None:
        owner_fid, val, expr = _lookup_class_const(cls_loc, chain[-1], idx)
        if val is not None:
            return val
        if expr is not None and owner_fid in idx.file_by_id:
            return _resolve_const_expr(
                expr, caller, idx.file_by_id[owner_fid], idx, depth + 1,
                cls_loc=(owner_fid, cls_loc[1]), use_caller_locals=False,
            )
    attr = chain[-1]
    for mod_cand in _module_const_candidates(chain, eff_imports):
        for cand_mod in _candidate_modules(mod_cand, finfo, idx):
            owner_fid = idx.file_id_by_mod.get(cand_mod)
            if not owner_fid:
                continue
            owner_f = idx.file_by_id[owner_fid]
            if attr in owner_f.constants:
                return owner_f.constants[attr]
            if attr in owner_f.list_constants:
                return owner_f.list_constants[attr]
            if attr in owner_f.const_exprs:
                return _resolve_const_expr(
                    owner_f.const_exprs[attr], caller, owner_f, idx, depth + 1, use_caller_locals=False
                )
    return None


def _resolve_joined_const(
    expr: ast.JoinedStr,
    caller: CodeNode,
    finfo: FileInfo,
    idx: _SymbolIndex,
    depth: int,
    cls_loc: tuple[str, str] | None = None,
    use_caller_locals: bool = True,
) -> str | None:
    parts: list[str] = []
    for p in expr.values:
        if isinstance(p, ast.Constant) and isinstance(p.value, str):
            parts.append(p.value)
        elif isinstance(p, ast.FormattedValue):
            if isinstance(p.value, ast.Constant) and isinstance(p.value.value, (str, int, float, bool)):
                parts.append(str(p.value.value))
            else:
                sub = _resolve_const_expr(
                    p.value, caller, finfo, idx, depth + 1, cls_loc=cls_loc, use_caller_locals=use_caller_locals
                )
                if not isinstance(sub, str):
                    return None
                parts.append(sub)
        else:
            return None
    return "".join(parts)


def _resolve_const_expr(
    expr: ast.AST | None,
    caller: CodeNode,
    finfo: FileInfo,
    idx: _SymbolIndex,
    depth: int = 0,
    cls_loc: tuple[str, str] | None = None,
    use_caller_locals: bool = True,
) -> str | list[str] | None:
    """Resolve literal strings, paths, string lists, and cross-file `Config.*` class constants."""
    if expr is None or depth >= 6:
        return None
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.Name):
        return _resolve_const_name(
            expr.id, caller, finfo, idx, depth, cls_loc=cls_loc, use_caller_locals=use_caller_locals
        )
    if isinstance(expr, ast.Attribute) and (chain := _attr_chain(expr)):
        return _resolve_const_attr(
            chain, caller, finfo, idx, depth, use_caller_locals=use_caller_locals
        )
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Div, ast.Add)):
        left = _resolve_const_expr(
            expr.left, caller, finfo, idx, depth + 1, cls_loc=cls_loc, use_caller_locals=use_caller_locals
        )
        right = _resolve_const_expr(
            expr.right, caller, finfo, idx, depth + 1, cls_loc=cls_loc, use_caller_locals=use_caller_locals
        )
        if not (isinstance(left, str) and isinstance(right, str)):
            return None
        return f"{left.rstrip('/')}/{right.lstrip('/')}" if isinstance(expr.op, ast.Div) else left + right
    if isinstance(expr, ast.JoinedStr):
        return _resolve_joined_const(
            expr, caller, finfo, idx, depth, cls_loc=cls_loc, use_caller_locals=use_caller_locals
        )
    if isinstance(expr, (ast.List, ast.Tuple)):
        items = [
            _resolve_const_expr(
                e, caller, finfo, idx, depth + 1, cls_loc=cls_loc, use_caller_locals=use_caller_locals
            )
            for e in expr.elts
        ]
        return items if all(isinstance(v, str) for v in items) else None  # type: ignore[return-value]
    if isinstance(expr, ast.Call):
        consts = {**finfo.constants, **caller.local_constants} if use_caller_locals else finfo.constants
        return _eval_path_expr(expr, consts)
    return None


@dataclass(frozen=True)
class _ResolvedArtifactUse:
    key: str
    name: str
    artifact_kind: str
    mode: str
    via: str
    line: int
    section: str
    zone: str = ""
    namespace: str = ""
    dataset: str = ""
    write_mode: str = ""
    partition_by: tuple[str, ...] = ()


def _bind_io_args(
    io_call: DataIoCall,
    caller: CodeNode,
    call_target_map: dict[tuple[str, int, str], str],
    idx: _SymbolIndex,
) -> dict[str, ast.expr]:
    kw_map: dict[str, ast.expr] = {k: v for k, v in io_call.kw_exprs}
    tid = call_target_map.get((caller.id, io_call.line, io_call.via))
    callee = idx.node_by_id.get(tid) if tid else None
    if callee is not None and callee.params:
        params = callee.params[1:] if (callee.class_name and callee.params[0]["name"] in {"self", "cls"}) else callee.params
        for p_idx, p in enumerate(params):
            if p_idx < len(io_call.pos_exprs) and p["name"] not in kw_map:
                kw_map[p["name"]] = io_call.pos_exprs[p_idx]
    return kw_map


def _pick_first_kw(bound: dict[str, ast.expr], keys: tuple[str, ...]) -> ast.expr | None:
    for k in keys:
        if k in bound:
            return bound[k]
    return None


def _pick_positional_ds_expr(io_call: DataIoCall) -> ast.expr | None:
    pos = io_call.pos_exprs
    if not pos:
        return None
    method = io_call.callee_chain[-1] if io_call.callee_chain else ""
    if io_call.mode == "write" and method not in WRITE_METHODS and method != "open" and len(pos) >= 2:
        if method in SAVE_FIRST_ARG_FUNCS or (
            len(io_call.callee_chain) >= 2 and io_call.callee_chain[-2] in {"np", "numpy"} and method == "save"
        ):
            return pos[0]
        return pos[1]
    return pos[0]


def _is_sql_inline(text: str, via: str) -> bool:
    method = via.rsplit(".", 1)[-1]
    stripped = text.lstrip()
    if not stripped:
        return True
    first_tok = stripped.split(None, 1)[0].upper()
    if first_tok in _SQL_KW and len(stripped) > len(first_tok) and stripped[len(first_tok)].isspace():
        return True
    return method == "read_sql" and not stripped.lower().endswith(".sql")


def _is_io_passthrough(expr: ast.expr, caller: CodeNode) -> bool:
    if not isinstance(expr, ast.Name) or expr.id not in caller.param_names:
        return False
    return caller.name.rsplit(".", 1)[-1].startswith(("read_", "write_", "load_", "save_"))


def _should_flag_nonliteral_io(
    io_call: DataIoCall, has_explicit_kw: bool, expr: ast.expr, caller: CodeNode
) -> bool:
    if _is_io_passthrough(expr, caller):
        return False
    if has_explicit_kw:
        return True
    method = io_call.callee_chain[-1] if io_call.callee_chain else ""
    return method in (READ_METHODS | WRITE_METHODS) or method.endswith(_DATA_IO_SUFFIXES)


def _resolve_single_io_call(
    io_call: DataIoCall,
    caller: CodeNode,
    finfo: FileInfo,
    sym_idx: _SymbolIndex,
    call_target_map: dict[tuple[str, int, str], str],
) -> tuple[_ResolvedArtifactUse | None, dict | None]:
    bound = _bind_io_args(io_call, caller, call_target_map, sym_idx)
    z_expr = _pick_first_kw(bound, _ZONE_KEYS)
    ns_expr = _pick_first_kw(bound, _NS_KEYS)
    ds_expr = _pick_first_kw(bound, _DS_KEYS)
    has_explicit_kw = any(k in bound for k in (*_ZONE_KEYS, *_NS_KEYS, *_DS_KEYS))
    if ds_expr is None:
        ds_expr = _pick_positional_ds_expr(io_call)
    if ds_expr is None:
        return None, None

    ds_val = _resolve_const_expr(ds_expr, caller, finfo, sym_idx)
    z_val = _resolve_const_expr(z_expr, caller, finfo, sym_idx) if z_expr is not None else ""
    ns_val = _resolve_const_expr(ns_expr, caller, finfo, sym_idx) if ns_expr is not None else ""

    if not isinstance(ds_val, str) or (z_expr is not None and not isinstance(z_val, str)) or (
        ns_expr is not None and not isinstance(ns_val, str)
    ):
        if _should_flag_nonliteral_io(io_call, has_explicit_kw, ds_expr, caller):
            return None, {
                "callerId": caller.id,
                "caller": caller.qualname,
                "file": caller.file,
                "line": io_call.line,
                "expr": io_call.via,
                "args": io_call.args_text,
                "reason": f"non-literal {io_call.mode} dataset",
            }
        return None, None

    if not ds_val.strip() or _is_sql_inline(ds_val, io_call.via):
        return None, None

    zone = str(z_val).strip("/") if z_val else ""
    ns = str(ns_val).strip("/") if ns_val else ""
    ds_clean = ds_val.replace("\\", "/").strip()
    if zone or ns:
        parts = [p for p in (zone, ns, ds_clean.strip("/")) if p]
        key = "/".join(parts)
        art_kind = "dataset"
        name = ds_clean
    else:
        key = ds_clean
        art_kind = "dataset" if ("/" not in key and "." not in key) else "file"
        name = _artifact_display_name(key)

    mode_expr = bound.get("mode")
    w_mode_val = _resolve_const_expr(mode_expr, caller, finfo, sym_idx) if mode_expr is not None else ""
    write_mode = w_mode_val if (io_call.mode == "write" and isinstance(w_mode_val, str)) else ""

    part_expr = _pick_first_kw(bound, _PART_KEYS)
    part_val = _resolve_const_expr(part_expr, caller, finfo, sym_idx) if part_expr is not None else None
    part_by: tuple[str, ...] = ()
    if isinstance(part_val, list):
        part_by = tuple(part_val)
    elif isinstance(part_val, str) and part_val:
        part_by = (part_val,)

    return (
        _ResolvedArtifactUse(
            key=key,
            name=name,
            artifact_kind=art_kind,
            mode=io_call.mode,
            via=io_call.via,
            line=io_call.line,
            section=io_call.section,
            zone=zone,
            namespace=ns,
            dataset=ds_clean,
            write_mode=write_mode,
            partition_by=part_by,
        ),
        None,
    )


def _collect_all_artifact_uses(
    nodes: list[CodeNode],
    sym_idx: _SymbolIndex,
    call_target_map: dict[tuple[str, int, str], str],
    unresolved: list[dict],
) -> tuple[
    dict[str, list[_ResolvedArtifactUse]],
    dict[tuple[str, int], list[tuple[str, str]]],
]:
    uses_by_node: dict[str, list[_ResolvedArtifactUse]] = {}
    by_line: dict[tuple[str, int], list[tuple[str, str]]] = {}

    for node in nodes:
        finfo = sym_idx.file_by_id[node.file_id]
        items: list[_ResolvedArtifactUse] = []
        seen_keys: set[tuple[str, str, int]] = set()

        for io_call in node.data_io_calls:
            resolved_use, diag = _resolve_single_io_call(
                io_call, node, finfo, sym_idx, call_target_map
            )
            if diag is not None:
                unresolved.append(diag)
            if resolved_use is not None:
                sig = (resolved_use.key, resolved_use.mode, resolved_use.line)
                if sig not in seen_keys:
                    seen_keys.add(sig)
                    items.append(resolved_use)
                    by_line.setdefault((node.id, resolved_use.line), []).append(
                        (resolved_use.mode, resolved_use.key)
                    )

        for ref in node.source_artifacts:
            sig = (ref.path, ref.mode, ref.line)
            if sig not in seen_keys:
                seen_keys.add(sig)
                items.append(
                    _ResolvedArtifactUse(
                        key=ref.path,
                        name=_artifact_display_name(ref.path),
                        artifact_kind="file",
                        mode=ref.mode,
                        via=ref.via,
                        line=ref.line,
                        section=ref.section,
                    )
                )
                by_line.setdefault((node.id, ref.line), []).append((ref.mode, ref.path))

        if items:
            uses_by_node[node.id] = items

    unresolved.sort(key=lambda u: (u["file"], u["line"], u["expr"]))
    return uses_by_node, by_line


def _compute_node_all_artifacts(
    nodes: list[CodeNode],
    uses_by_node: dict[str, list[_ResolvedArtifactUse]],
    call_edges: dict[tuple[str, str], dict],
) -> dict[str, tuple[set[str], set[str]]]:
    children: dict[str, list[str]] = {}
    for src, dst in call_edges:
        if src != dst:
            children.setdefault(src, []).append(dst)

    direct_rw: dict[str, tuple[set[str], set[str]]] = {}
    for nid, uses in uses_by_node.items():
        reads = {u.key for u in uses if u.mode == "read"}
        writes = {u.key for u in uses if u.mode == "write"}
        direct_rw[nid] = (reads, writes)

    memo: dict[str, tuple[set[str], set[str]]] = {}

    def walk(nid: str, visiting: set[str]) -> tuple[set[str], set[str]]:
        if nid in memo:
            return memo[nid]
        r_set, w_set = direct_rw.get(nid, (set(), set()))
        reads, writes = set(r_set), set(w_set)
        visiting.add(nid)
        for ch in children.get(nid, ()):
            if ch not in visiting:
                cr, cw = walk(ch, visiting)
                reads.update(cr)
                writes.update(cw)
        visiting.remove(nid)
        memo[nid] = (reads, writes)
        return memo[nid]

    for n in nodes:
        walk(n.id, set())
    return memo


def _record_art_use(
    node_id: str,
    ref: _ResolvedArtifactUse,
    art: ArtifactNode,
    art_edges: dict[tuple[str, str, str], list[dict]],
) -> None:
    if ref.write_mode and ref.write_mode not in art.write_modes:
        art.write_modes.append(ref.write_mode)
    for p_col in ref.partition_by:
        if p_col not in art.partition_by:
            art.partition_by.append(p_col)
    if ref.mode == "read":
        if node_id not in art.reads_by:
            art.reads_by.append(node_id)
        edge_key = (art.id, node_id, "read")
    else:
        if node_id not in art.writes_by:
            art.writes_by.append(node_id)
        edge_key = (node_id, art.id, "write")
    entry: dict = {"line": ref.line, "args": ref.via, "section": ref.section}
    if ref.write_mode:
        entry["mode"] = ref.write_mode
    if ref.partition_by:
        entry["partitionBy"] = list(ref.partition_by)
    art_edges.setdefault(edge_key, []).append(entry)


def _collect_artifacts(
    nodes: list[CodeNode],
    uses_by_node: dict[str, list[_ResolvedArtifactUse]],
) -> tuple[list[ArtifactNode], dict[tuple[str, str, str], list[dict]]]:
    """Assign `A<k>` IDs to normalized literal file/dataset artifacts and build read/write edges."""
    meta_by_key: dict[str, _ResolvedArtifactUse] = {}
    for uses in uses_by_node.values():
        for u in uses:
            prev = meta_by_key.get(u.key)
            if prev is None or (prev.artifact_kind == "file" and u.artifact_kind == "dataset"):
                meta_by_key[u.key] = u

    sorted_paths = sorted(meta_by_key)
    art_map = {
        path_str: ArtifactNode(
            id=f"A{idx}",
            name=meta_by_key[path_str].name,
            path=path_str,
            artifact_kind=meta_by_key[path_str].artifact_kind,
            zone=meta_by_key[path_str].zone,
            namespace=meta_by_key[path_str].namespace,
            dataset=meta_by_key[path_str].dataset,
        )
        for idx, path_str in enumerate(sorted_paths, 1)
    }
    art_edges: dict[tuple[str, str, str], list[dict]] = {}
    for node in nodes:
        for ref in uses_by_node.get(node.id, ()):
            _record_art_use(node.id, ref, art_map[ref.key], art_edges)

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
                "calls": sorted(
                    info["calls"], key=lambda c: (c["line"], c["args"], c.get("scope", ""))
                ),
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
        touches_project = bool(cand.artifacts or cand.data_io_calls) or any(
            _resolve_call(c, temp, finfo, sym_idx)[0] is not None for c in cand.calls
        )
        if touches_project:
            finfo.entrypoints.append(cand)
            promoted = True
    return promoted


def resolve_project(
    file_infos: list[FileInfo], scan_prefixes: list[str] | None = None
) -> ResolvedProject:
    """Resolve symbols, calls, artifacts, and file imports across parsed files."""
    sorted_files = sorted(file_infos, key=lambda f: f.rel_path)
    file_ids = {f.rel_path: f"M{i}" for i, f in enumerate(sorted_files, 1)}

    raw_nodes, nodes_per_file, parse_errors = _collect_raw_nodes(sorted_files, file_ids)
    sym_idx = _build_index(sorted_files, file_ids, raw_nodes, scan_prefixes=scan_prefixes)
    if _promote_script_candidates(sorted_files, file_ids, sym_idx):
        raw_nodes, nodes_per_file, parse_errors = _collect_raw_nodes(sorted_files, file_ids)
        sym_idx = _build_index(sorted_files, file_ids, raw_nodes, scan_prefixes=scan_prefixes)
    (
        call_edges,
        call_target_map,
        unresolved,
        cmd_targets,
        resolved_leaf_imports,
        parallel_helpers,
    ) = _resolve_all_calls(raw_nodes, sym_idx)
    referenced_nodes = _resolve_all_value_refs(sorted_files, raw_nodes, sym_idx)
    uses_by_node, node_artifacts_by_line = _collect_all_artifact_uses(
        raw_nodes, sym_idx, call_target_map, unresolved
    )
    node_all_artifacts = _compute_node_all_artifacts(raw_nodes, uses_by_node, call_edges)
    artifacts, art_edges = _collect_artifacts(raw_nodes, uses_by_node)
    edges_out = _serialize_edges(call_edges, art_edges)
    file_edges = _collect_file_edges(
        sorted_files, file_ids, raw_nodes, call_edges, sym_idx, resolved_leaf_imports
    )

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
        internal_roots=sym_idx.internal_roots,
        cmd_targets=cmd_targets,
        resolved_leaf_imports=resolved_leaf_imports,
        referenced_nodes=referenced_nodes,
        parallel_helpers=parallel_helpers,
        node_artifacts_by_line=node_artifacts_by_line,
        node_all_artifacts=node_all_artifacts,
    )
