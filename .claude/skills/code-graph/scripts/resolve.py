"""Cross-file symbol, call, artifact, and module-dependency resolution.

Takes parsed `FileInfo` objects from `astparse.py`, assigns deterministic IDs,
resolves project-internal calls (direct, aliased, relative, `self.method()`,
local/factory return types, callbacks, parallel wrappers, dotted module chains),
aggregates call/artifact edges and diagnostics, and builds file-level edges.
"""

from __future__ import annotations

import ast
import builtins
import re
import sys
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from astparse import (
    DS_KEYS,
    NS_KEYS,
    PART_KEYS,
    READ_METHODS,
    SAVE_FIRST_ARG_FUNCS,
    SOURCE_ROOT_PREFIXES,
    SQL_KEYWORDS,
    WRITE_METHODS,
    ZONE_KEYS,
    ArtifactRef,
    CallbackArg,
    CallSite,
    DataIoCall,
    EntrypointBlock,
    FileInfo,
    FuncDef,
    ValueRef,
    attr_chain,
    eval_path_expr,
)

_ID_RE = re.compile(r"^([A-Za-z]+)(\d+)$")
STDLIB_NAMES = frozenset(sys.stdlib_module_names) | {"__future__"}
_BUILTIN_NAMES = frozenset(dir(builtins))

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


def _tarjan_visit(
    root: str,
    children: dict[str, list[str]],
    index_map: dict[str, int],
    lowlink: dict[str, int],
    on_stack: set[str],
    tarjan_stack: list[str],
    sccs: list[list[str]],
) -> None:
    call_stack: list[tuple[str, int]] = [(root, 0)]
    next_idx = len(index_map)
    index_map[root] = lowlink[root] = next_idx
    tarjan_stack.append(root)
    on_stack.add(root)
    while call_stack:
        v, ci = call_stack[-1]
        nbrs = children[v]
        if ci < len(nbrs):
            call_stack[-1] = (v, ci + 1)
            w = nbrs[ci]
            if w == v:
                continue
            if w not in index_map:
                idx = len(index_map)
                index_map[w] = lowlink[w] = idx
                tarjan_stack.append(w)
                on_stack.add(w)
                call_stack.append((w, 0))
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], index_map[w])
            continue
        call_stack.pop()
        if call_stack:
            parent = call_stack[-1][0]
            lowlink[parent] = min(lowlink[parent], lowlink[v])
        if lowlink[v] == index_map[v]:
            scc: list[str] = []
            while True:
                popped = tarjan_stack.pop()
                on_stack.remove(popped)
                scc.append(popped)
                if popped == v:
                    break
            sccs.append(scc)


def layers_of(ids: list[str], edges: list[tuple[str, str]]) -> tuple[dict[str, int], list[str]]:
    """Compute condensed-DAG longest-path layers via Tarjan SCC; only report true cyclic members."""
    ordered_ids = sorted(ids, key=id_sort_key)
    known = set(ordered_ids)
    self_loops = {src for src, dst in edges if src == dst and src in known}
    parents, children = adjacency(ordered_ids, edges)

    index_map: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    tarjan_stack: list[str] = []
    sccs: list[list[str]] = []
    for root in ordered_ids:
        if root not in index_map:
            _tarjan_visit(root, children, index_map, lowlink, on_stack, tarjan_stack, sccs)

    cyclic = sorted(
        {n for scc in sccs for n in scc if len(scc) > 1 or n in self_loops},
        key=id_sort_key,
    )
    scc_of = {n: scc_id for scc_id, scc in enumerate(sccs) for n in scc}
    scc_layer: dict[int, int] = {}
    layer: dict[str, int] = {}
    for scc in reversed(sccs):
        sid = scc_of[scc[0]]
        p_layers = [
            scc_layer[scc_of[p]]
            for n in scc
            for p in parents[n]
            if scc_of[p] != sid and scc_of[p] in scc_layer
        ]
        lvl = max(p_layers) + 1 if p_layers else 0
        scc_layer[sid] = lvl
        for n in scc:
            layer[n] = lvl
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


def has_file_entrypoint(file_nodes: list[CodeNode] | tuple[CodeNode, ...]) -> bool:
    """Return True when any node in a file is a `main`, `script`, or `cli` entrypoint."""
    return any(n.trigger in {"main", "script", "cli"} for n in file_nodes)


@dataclass
class CodeNode:
    """Resolved code entity (notebook, entrypoint, or function/method)."""

    id: str
    kind: str  # "notebook" | "entrypoint" | "function"
    name: str
    qualname: str
    file_id: str
    file: str
    line: int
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
    node_artifacts_by_line: dict[tuple[str, int], list[tuple[str, str]]] = field(default_factory=dict)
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
    leaf_mods: dict[str, list[str]]
    local_symbols: dict[str, dict[str, str]]
    local_classes: dict[str, dict[str, dict[str, str]]]
    project_methods: set[str]
    internal_roots: set[str]
    dot_prefixes: tuple[str, ...]


@dataclass
class _CallResolveCtx:
    """Shared mutable accumulators passed across call and callback resolution passes."""

    sym_idx: _SymbolIndex
    call_edges: dict[tuple[str, str], dict] = field(default_factory=dict)
    call_target_map: dict[tuple[str, int, str], str] = field(default_factory=dict)
    unresolved: list[dict] = field(default_factory=list)
    cmd_targets: dict[tuple[str, int, int], list[tuple[str, str]]] = field(default_factory=dict)
    resolved_leaf_imports: dict[str, set[str]] = field(default_factory=dict)
    seen_calls: set[tuple[str, str, int, str, str]] = field(default_factory=set)
    closure_targets: dict[tuple[str, str], list[str]] = field(default_factory=dict)


def _func_to_node(node_id: str, file_id: str, file_info: FileInfo, fn: FuncDef) -> CodeNode:
    params = [
        {"name": p.name, "kind": p.kind, "annotation": p.annotation, "default": p.default}
        for p in fn.params
    ]
    return CodeNode(
        id=node_id,
        kind="entrypoint" if fn.is_cli_or_api else "function",
        name=fn.qualname,
        qualname=fn.qualname,
        file_id=file_id,
        file=file_info.rel_path,
        line=fn.line,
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
    return CodeNode(
        id=node_id,
        kind="notebook" if ep.kind == "notebook" else "entrypoint",
        name=ep.name,
        qualname=ep.name,
        file_id=file_id,
        file=file_info.rel_path,
        line=ep.line,
        signature=f"{ep.name} [{ep.kind}]",
        params=[],
        return_type="",
        docstring="",
        decorators=[],
        is_async=False,
        parallel_calls=sum(1 for c in ep.calls if c.parallel),
        has_stepflow=True,
        trigger=ep.kind,
        route_label=f"DAG {ep.name}" if ep.kind == "dag" else "",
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


def _effective_imports(
    finfo: FileInfo, caller: CodeNode | None = None, *, use_caller_locals: bool = True
) -> tuple[dict[str, str], set[str]]:
    if caller is None or not use_caller_locals:
        return finfo.imports, finfo.module_imports
    eff_imports = {**finfo.imports, **caller.local_imports} if caller.local_imports else finfo.imports
    eff_mods = (
        finfo.module_imports | caller.local_module_imports
        if caller.local_module_imports
        else finfo.module_imports
    )
    return eff_imports, eff_mods


def _strip_one_root(mod: str, dot_prefixes: tuple[str, ...]) -> str:
    for pfx in dot_prefixes:
        if mod.startswith(pfx + "."):
            return mod[len(pfx) + 1 :]
    return mod


def _dot_prefixes(scan_prefixes: list[str] | None) -> tuple[str, ...]:
    prefixes = list(SOURCE_ROOT_PREFIXES)
    for raw in scan_prefixes or ():
        clean = raw.strip("/").replace("/", ".")
        if clean and clean not in prefixes:
            prefixes.append(clean)
    return tuple(prefixes)


def _compute_mod_index(
    sorted_files: list[FileInfo],
    file_ids: dict[str, str],
    dot_prefixes: tuple[str, ...],
) -> tuple[dict[str, str], set[str]]:
    """Map canonical modules and unambiguous stripped aliases; derive clean internal package roots."""
    file_id_by_mod: dict[str, str] = {}
    alias_owners: dict[str, set[str]] = {}
    internal_roots: set[str] = set()

    for f in sorted_files:
        fid = file_ids[f.rel_path]
        if not f.module:
            continue
        file_id_by_mod.setdefault(f.module, fid)
        internal_roots.add(f.module.split(".", 1)[0])
        cands = [f.module]
        stripped = _strip_one_root(f.module, dot_prefixes)
        if stripped and stripped != f.module:
            internal_roots.add(stripped.split(".", 1)[0])
            alias_owners.setdefault(stripped, set()).add(fid)
            cands.append(stripped)
        if f.short_module and f.short_module not in cands:
            alias_owners.setdefault(f.short_module, set()).add(fid)
            cands.append(f.short_module)
        for mod in cands:
            parts = mod.split(".")
            for idx in range(1, len(parts) - 1):
                alias_owners.setdefault(".".join(parts[idx:]), set()).add(fid)

    for alias, owners in sorted(alias_owners.items()):
        if len(owners) == 1 and alias not in file_id_by_mod:
            file_id_by_mod[alias] = next(iter(owners))
    return file_id_by_mod, internal_roots


def _compute_path_index(
    sorted_files: list[FileInfo], file_ids: dict[str, str]
) -> tuple[dict[str, str], dict[str, str]]:
    file_id_by_rel = {f.rel_path: file_ids[f.rel_path] for f in sorted_files}
    suffix_owners: dict[str, set[str]] = {}
    for f in sorted_files:
        fid = file_ids[f.rel_path]
        parts = f.rel_path.split("/")
        for idx in range(len(parts)):
            suffix_owners.setdefault("/".join(parts[idx:]), set()).add(fid)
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
        if not leaf or leaf in STDLIB_NAMES or leaf in file_id_by_mod:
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
    dot_prefixes = _dot_prefixes(scan_prefixes)
    file_id_by_rel, unique_path_suffix = _compute_path_index(sorted_files, file_ids)
    file_id_by_mod, internal_roots = _compute_mod_index(sorted_files, file_ids, dot_prefixes)
    leaf_mods = _compute_leaf_mods(sorted_files, file_id_by_mod)

    loc_syms: dict[str, dict[str, str]] = {fid: {} for fid in file_by_id}
    loc_cls: dict[str, dict[str, dict[str, str]]] = {fid: {} for fid in file_by_id}
    nodes_by_file: dict[str, list[CodeNode]] = {fid: [] for fid in file_by_id}
    proj_methods: set[str] = set()

    for node in nodes:
        nodes_by_file[node.file_id].append(node)
        loc_syms[node.file_id][node.qualname] = node.id
        if node.class_name:
            method = node.qualname.split(".", 1)[-1]
            loc_cls[node.file_id].setdefault(node.class_name, {})[method] = node.id
            proj_methods.add(method)

    return _SymbolIndex(
        file_by_id=file_by_id,
        node_by_id=node_by_id,
        file_id_by_mod=file_id_by_mod,
        file_id_by_rel=file_id_by_rel,
        unique_path_suffix=unique_path_suffix,
        nodes_by_file=nodes_by_file,
        leaf_mods=leaf_mods,
        local_symbols=loc_syms,
        local_classes=loc_cls,
        project_methods=proj_methods,
        internal_roots=internal_roots,
        dot_prefixes=dot_prefixes,
    )


def _file_id_for_finfo(finfo: FileInfo, idx: _SymbolIndex) -> str:
    return idx.file_id_by_rel.get(finfo.rel_path) or next(
        (fid for fid, f in idx.file_by_id.items() if f is finfo), ""
    )


def _has_class(fid: str, cls_name: str, idx: _SymbolIndex) -> bool:
    if cls_name in idx.local_classes.get(fid, {}):
        return True
    finfo = idx.file_by_id.get(fid)
    if finfo is None:
        return False
    return cls_name in finfo.class_bases or cls_name in finfo.class_constants or cls_name in finfo.class_const_exprs


def _common_pkg_depth(mod_a: str, mod_b: str, dot_prefixes: tuple[str, ...]) -> int:
    def _depth(a: str, b: str) -> int:
        depth = 0
        for pa, pb in zip(a.split(".")[:-1], b.split(".")[:-1], strict=False):
            if pa != pb:
                break
            depth += 1
        return depth

    return max(
        _depth(mod_a, mod_b),
        _depth(_strip_one_root(mod_a, dot_prefixes), _strip_one_root(mod_b, dot_prefixes)),
    )


def _resolve_leaf_mod(mod: str, finfo: FileInfo | None, idx: _SymbolIndex) -> str | None:
    if "." in mod or mod in STDLIB_NAMES:
        return None
    owners = idx.leaf_mods.get(mod, [])
    if not owners:
        return None
    if len(owners) == 1:
        return owners[0]
    if finfo is not None and finfo.module:
        scored = [(_common_pkg_depth(finfo.module, cand, idx.dot_prefixes), cand) for cand in owners]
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
    if finfo is not None and finfo.module and mod.split(".", 1)[0] not in STDLIB_NAMES:
        is_init = Path(finfo.rel_path).name == "__init__.py"
        pkg = finfo.module if is_init else (finfo.module.rsplit(".", 1)[0] if "." in finfo.module else "")
        if pkg:
            sib = f"{pkg}.{mod}"
            if sib != mod and sib in idx.file_id_by_mod:
                cands.append(sib)
    if allow_leaf:
        leaf_mod = _resolve_leaf_mod(mod, finfo, idx)
        if leaf_mod and leaf_mod not in cands:
            cands.append(leaf_mod)
    return cands


def _iter_class_mro(
    file_id: str, cls_name: str, idx: _SymbolIndex
) -> list[tuple[str, str, FileInfo]]:
    """BFS class MRO `(fid, cls_name, finfo)` up to depth limit 8."""
    queue: deque[tuple[str, str]] = deque([(file_id, cls_name)])
    seen: set[tuple[str, str]] = set()
    ordered: list[tuple[str, str, FileInfo]] = []
    while queue and len(ordered) < 8:
        cur_fid, cur_cls = queue.popleft()
        key = (cur_fid, cur_cls)
        if key in seen:
            continue
        seen.add(key)
        finfo = idx.file_by_id.get(cur_fid)
        if finfo is None:
            continue
        ordered.append((cur_fid, cur_cls, finfo))
        bases = finfo.class_bases.get(cur_cls) or finfo.class_bases.get(cur_cls.rsplit(".", 1)[-1], ())
        for base_expr in bases:
            base_loc = _resolve_class_location(
                base_expr, cur_fid, finfo, idx, finfo.imports, finfo.module_imports
            )
            if base_loc is not None and base_loc not in seen:
                queue.append(base_loc)
    return ordered


def _class_methods_by_location(file_id: str, cls_name: str, idx: _SymbolIndex) -> dict[str, str]:
    methods: dict[str, str] = {}
    for fid, cname, _ in _iter_class_mro(file_id, cls_name, idx):
        for m_name, m_id in idx.local_classes.get(fid, {}).get(cname, {}).items():
            methods.setdefault(m_name, m_id)
    return methods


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
    owner_fid = idx.file_id_by_mod.get(mod)
    if not owner_fid:
        return None
    if sym in idx.local_symbols[owner_fid]:
        return idx.local_symbols[owner_fid][sym]
    if _has_class(owner_fid, sym, idx):
        return _pick_class_entry(owner_fid, sym, idx, prefer_exec=prefer_exec)
    if depth >= 5:
        return None
    owner_finfo = idx.file_by_id[owner_fid]
    reexport = owner_finfo.imports.get(sym, "")
    if reexport and "." in reexport:
        next_mod, next_sym = reexport.rsplit(".", 1)
        for cand_mod in _candidate_modules(next_mod, owner_finfo, idx):
            hit = _resolve_sym_in_mod(cand_mod, next_sym, idx, prefer_exec=prefer_exec, depth=depth + 1)
            if hit:
                return hit
    return None


def _resolve_class_in_mod(
    mod: str, cls_name: str, idx: _SymbolIndex, depth: int = 0
) -> tuple[str, str] | None:
    owner_fid = idx.file_id_by_mod.get(mod)
    if not owner_fid:
        return None
    if _has_class(owner_fid, cls_name, idx):
        return owner_fid, cls_name
    if depth >= 5:
        return None
    owner_finfo = idx.file_by_id[owner_fid]
    top_cls = cls_name.split(".", 1)[0]
    reexport = owner_finfo.imports.get(cls_name, "") or owner_finfo.imports.get(top_cls, "")
    if reexport and "." in reexport:
        next_mod, next_top = reexport.rsplit(".", 1)
        next_cls = next_top if "." not in cls_name else f"{next_top}.{cls_name.split('.', 1)[1]}"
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
            if hit := _resolve_class_in_mod(cand_mod, nested_cls, idx):
                return hit
    mod = ".".join([base, *parts[1:-1]]) if len(parts) > 2 else base
    for cand_mod in _candidate_modules(mod, finfo, idx):
        if hit := _resolve_class_in_mod(cand_mod, cls_name, idx):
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
        if _has_class(file_id, class_expr, idx):
            return file_id, class_expr
        imported = eff_imports.get(class_expr, "")
        if "." in imported:
            mod, cls_name = imported.rsplit(".", 1)
            for cand_mod in _candidate_modules(mod, finfo, idx):
                if hit := _resolve_class_in_mod(cand_mod, cls_name, idx):
                    return hit
        return None
    if _has_class(file_id, class_expr, idx):
        return file_id, class_expr
    mod_prefix, cls_name = class_expr.rsplit(".", 1)
    if mod_prefix in eff_mod_imports:
        for cand_mod in _candidate_modules(mod_prefix, finfo, idx):
            if hit := _resolve_class_in_mod(cand_mod, cls_name, idx):
                return hit
    parts = class_expr.split(".")
    if parts[0] in eff_imports:
        return _resolve_imported_class_loc(parts, cls_name, finfo, idx, eff_imports)
    return None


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
    return _class_methods_by_location(loc[0], loc[1], idx) if loc is not None else {}


def _lookup_dotted_target(
    dotted: str, finfo: FileInfo, idx: _SymbolIndex, prefer_exec: bool = False
) -> str | None:
    """Resolve `pkg.mod.fn` or `pkg.mod.Class` (to `__init__` or `execute`)."""
    if "." not in dotted:
        return None
    mod_part, sym = dotted.rsplit(".", 1)
    for cand_mod in _candidate_modules(mod_part, finfo, idx):
        if hit := _resolve_sym_in_mod(cand_mod, sym, idx, prefer_exec=prefer_exec):
            return hit
    return None


def _lookup_attr_class_in_bases(
    file_id: str, cls_name: str, attr_name: str, idx: _SymbolIndex
) -> tuple[str, str] | None:
    for fid, cname, finfo in _iter_class_mro(file_id, cls_name, idx):
        if cls_expr := finfo.class_attr_classes.get(cname, {}).get(attr_name):
            return fid, cls_expr
    return None


def _primary_return_type(ret_text: str) -> str:
    clean = ret_text.strip()
    if not clean:
        return ""
    if clean.startswith(("Optional[", "typing.Optional[")) and clean.endswith("]"):
        clean = clean[clean.index("[") + 1 : -1].strip()
    elif clean.startswith(("Annotated[", "typing.Annotated[")) and clean.endswith("]"):
        inner = clean[clean.index("[") + 1 : -1]
        clean = inner.split(",", 1)[0].strip()
    elif " | " in clean:
        for part in clean.split("|"):
            tok = part.strip()
            if tok and tok != "None":
                clean = tok
                break
    return clean.split("[", 1)[0].strip()


def _resolve_single_name(
    name: str,
    caller: CodeNode,
    finfo: FileInfo,
    idx: _SymbolIndex,
    eff_imports: dict[str, str],
    prefer_exec: bool = False,
    _alias_depth: int = 0,
    _seen: frozenset[tuple[str, tuple[str, ...]]] = frozenset(),
) -> tuple[str | None, str]:
    fid = caller.file_id
    nested_key = f"{caller.qualname}.{name}"
    if nested_key in idx.local_symbols[fid]:
        return idx.local_symbols[fid][nested_key], ""
    if name in caller.local_imports:
        return _lookup_dotted_target(caller.local_imports[name], finfo, idx, prefer_exec=prefer_exec), ""
    if name in caller.param_names and name not in {"self", "cls"}:
        return None, f"callback parameter '{name}'"
    if caller.enclosing_func and (enc := f"{caller.enclosing_func}.{name}") in idx.local_symbols[fid]:
        return idx.local_symbols[fid][enc], ""
    if name in idx.local_symbols[fid]:
        return idx.local_symbols[fid][name], ""
    if _has_class(fid, name, idx):
        return _pick_class_entry(fid, name, idx, prefer_exec=prefer_exec), ""
    if name in eff_imports:
        return _lookup_dotted_target(eff_imports[name], finfo, idx, prefer_exec=prefer_exec), ""
    if _alias_depth < 2 and (caller.id, (name,)) not in _seen:
        alias_chain = caller.var_aliases.get(name) or finfo.module_var_aliases.get(name)
        next_seen = _seen | {(caller.id, (name,))}
        if alias_chain and len(alias_chain) == 1 and alias_chain[0] != name:
            return _resolve_single_name(
                alias_chain[0],
                caller,
                finfo,
                idx,
                eff_imports,
                prefer_exec=prefer_exec,
                _alias_depth=_alias_depth + 1,
                _seen=next_seen,
            )
        if alias_chain and len(alias_chain) >= 2:
            _, eff_mod = _effective_imports(finfo, caller)
            return _resolve_chain(
                alias_chain,
                caller,
                finfo,
                idx,
                eff_imports,
                eff_mod,
                prefer_exec=prefer_exec,
                _seen=next_seen,
            )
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
        mod_cand = ".".join(chain[:k])
        if mod_cand in eff_mod_imports:
            for cand_mod in _candidate_modules(mod_cand, finfo, idx):
                if target := _match_module_remainder(cand_mod, chain[k:], idx, prefer_exec=prefer_exec):
                    return target
    head = chain[0]
    if head in eff_imports:
        base = eff_imports[head]
        for k in range(len(chain) - 1, 0, -1):
            mod = ".".join([base, *chain[1:k]]) if k > 1 else base
            for cand_mod in _candidate_modules(mod, finfo, idx):
                if target := _match_module_remainder(cand_mod, chain[k:], idx, prefer_exec=prefer_exec):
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
    caller: CodeNode | None = None,
    _seen: frozenset[tuple[str, tuple[str, ...]]] = frozenset(),
) -> str | None:
    methods = _lookup_class_methods(var_expr, fid, finfo, idx, eff_imports, eff_mod_imports)
    if method in methods:
        return methods[method]
    parts = tuple(var_expr.split("."))
    fn_id = _resolve_value_chain(parts, finfo, idx, caller=caller, _seen=_seen)
    if fn_id is None and "." in var_expr:
        fn_id = _lookup_dotted_target(var_expr, finfo, idx)
    fn_node = idx.node_by_id.get(fn_id) if fn_id else None
    if fn_node is None or not fn_node.return_type:
        return None
    ret_type = _primary_return_type(fn_node.return_type)
    if not ret_type:
        return None
    fn_finfo = idx.file_by_id[fn_node.file_id]
    fn_imp, fn_mod = _effective_imports(fn_finfo, fn_node)
    return _lookup_class_methods(ret_type, fn_node.file_id, fn_finfo, idx, fn_imp, fn_mod).get(method)


def _resolve_self_attr_method(
    fid: str, cls_name: str, attr: str, method: str, idx: _SymbolIndex
) -> str | None:
    attr_info = _lookup_attr_class_in_bases(fid, cls_name, attr, idx)
    if attr_info is None:
        return None
    def_fid, attr_cls = attr_info
    def_finfo = idx.file_by_id[def_fid]
    methods = _lookup_class_methods(
        attr_cls, def_fid, def_finfo, idx, def_finfo.imports, def_finfo.module_imports
    )
    return methods.get(method)


def _resolve_chain(
    chain: tuple[str, ...],
    caller: CodeNode,
    finfo: FileInfo,
    idx: _SymbolIndex,
    eff_imports: dict[str, str],
    eff_mod_imports: set[str],
    prefer_exec: bool = False,
    _seen: frozenset[tuple[str, tuple[str, ...]]] = frozenset(),
) -> tuple[str | None, str]:
    key = (caller.id, chain)
    if key in _seen:
        return None, ""
    next_seen = _seen | {key}
    fid = caller.file_id
    head, tail = chain[0], chain[1:]

    if len(chain) == 2 and head in {"self", "cls"} and caller.class_name:
        return _class_methods_by_location(fid, caller.class_name, idx).get(tail[0]), ""

    if (
        len(chain) == 3
        and head == "self"
        and caller.class_name
        and (target := _resolve_self_attr_method(fid, caller.class_name, chain[1], chain[2], idx))
    ):
        return target, ""

    if len(chain) == 2 and head in caller.var_classes:
        target = _resolve_var_method(
            caller.var_classes[head],
            tail[0],
            fid,
            finfo,
            idx,
            eff_imports,
            eff_mod_imports,
            caller=caller,
            _seen=next_seen,
        )
        if target is not None:
            return target, ""

    cls_methods = _lookup_class_methods(".".join(chain[:-1]), fid, finfo, idx, eff_imports, eff_mod_imports)
    if chain[-1] in cls_methods:
        return cls_methods[chain[-1]], ""

    if imported_target := _resolve_imported_chain(
        chain, finfo, idx, eff_imports, eff_mod_imports, prefer_exec=prefer_exec
    ):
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
    if len(rem) == 2 and (cls_loc := _resolve_class_in_mod(mod, rem[0], idx)) is not None:
        return _class_methods_by_location(cls_loc[0], cls_loc[1], idx).get(rem[1])
    return None


def _pick_file_target_node(dst_fid: str, subcommand: str, idx: _SymbolIndex) -> str | None:
    nodes = idx.nodes_by_file.get(dst_fid, [])
    if subcommand:
        for n in nodes:
            if n.trigger == "cli" and (n.name == subcommand or n.route_label == f"CLI {subcommand}"):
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
    return top_fns[0].id if len(top_fns) == 1 else None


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
        if dst_fid := idx.unique_path_suffix.get("/".join(parts[start:])):
            return dst_fid
    return None


def _resolve_script_or_module_ref(
    call: CallSite, caller: CodeNode, finfo: FileInfo, idx: _SymbolIndex
) -> str | None:
    dst_fid = (
        _resolve_script_file_id(call.script_ref, idx)
        if call.script_ref
        else (_resolve_import_file_id(call.module_ref, finfo, idx) if call.module_ref else None)
    )
    if not dst_fid or dst_fid == caller.file_id:
        return None
    return _pick_file_target_node(dst_fid, call.subcommand, idx)


def _resolve_attr_call(
    call: CallSite, caller: CodeNode, finfo: FileInfo, idx: _SymbolIndex
) -> tuple[str | None, str]:
    eff_imports, eff_mod_imports = _effective_imports(finfo, caller)
    if len(call.attr_chain) == 1:
        return _resolve_single_name(
            call.attr_chain[0], caller, finfo, idx, eff_imports, prefer_exec=call.is_operator_call
        )
    if len(call.attr_chain) >= 2:
        return _resolve_chain(
            call.attr_chain, caller, finfo, idx, eff_imports, eff_mod_imports, prefer_exec=call.is_operator_call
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
    return Path(path_str).name or path_str


def _resolve_import_file_id(
    target_mod: str, finfo: FileInfo, idx: _SymbolIndex, *, allow_leaf: bool = True
) -> str | None:
    for cand in _candidate_modules(target_mod, finfo, idx, allow_leaf=allow_leaf):
        if fid := idx.file_id_by_mod.get(cand):
            return fid
    return None


def _mod_defines_symbol(mod: str, sym: str, idx: _SymbolIndex) -> bool:
    if _resolve_sym_in_mod(mod, sym, idx) is not None or _resolve_class_in_mod(mod, sym, idx) is not None:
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
    ensure: Callable[[str, str], dict],
    resolved_leaf_imports: dict[str, set[str]],
) -> None:
    mod_part = target.rsplit(".", 1)[0] if "." in target else target
    dst_fid = _resolve_import_file_id(target, finfo, idx, allow_leaf=False)
    if dst_fid and dst_fid != src_fid:
        ensure(src_fid, dst_fid)
        return
    mod_fid = _resolve_import_file_id(mod_part, finfo, idx, allow_leaf=False)
    if mod_fid and mod_fid != src_fid:
        item = ensure(src_fid, mod_fid)
        if "." in target:
            item["symbols"].add(target.rsplit(".", 1)[1])
        return
    if "." not in target:
        return
    sym = target.rsplit(".", 1)[1]
    leaf_mod = _resolve_leaf_mod(mod_part, finfo, idx)
    leaf_fid = idx.file_id_by_mod.get(leaf_mod) if leaf_mod and _mod_defines_symbol(leaf_mod, sym, idx) else None
    if leaf_fid and leaf_fid != src_fid:
        item = ensure(src_fid, leaf_fid)
        item["symbols"].add(sym)
        resolved_leaf_imports.setdefault(src_fid, set()).add(mod_part)


def _add_import_file_edges(
    finfo: FileInfo,
    src_fid: str,
    file_nodes: list[CodeNode],
    idx: _SymbolIndex,
    ensure: Callable[[str, str], dict],
    resolved_leaf_imports: dict[str, set[str]],
) -> None:
    all_mods = set(finfo.module_imports)
    all_targets = set(finfo.imports.values())
    for node in file_nodes:
        all_mods.update(node.local_module_imports)
        all_targets.update(node.local_imports.values())
    for mod in sorted(all_mods):
        dst_fid = _resolve_import_file_id(mod, finfo, idx, allow_leaf=False)
        if dst_fid and dst_fid != src_fid:
            ensure(src_fid, dst_fid)
    for target in sorted(all_targets):
        _add_single_import_edge(target, finfo, src_fid, idx, ensure, resolved_leaf_imports)


def _collect_file_edges(
    sorted_files: list[FileInfo],
    file_ids: dict[str, str],
    nodes: list[CodeNode],
    call_edges: dict[tuple[str, str], dict],
    idx: _SymbolIndex,
    resolved_leaf_imports: dict[str, set[str]],
) -> list[dict]:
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
        src_fid = idx.node_by_id[src_nid].file_id
        dst_fid = idx.node_by_id[dst_nid].file_id
        if src_fid == dst_fid:
            continue
        item = ensure(src_fid, dst_fid)
        item["callCount"] += len(entry["calls"])
        item["symbols"].add(idx.node_by_id[dst_nid].qualname)
        item["parallel"] = item["parallel"] or entry["parallel"]

    for finfo in sorted_files:
        src_fid = file_ids[finfo.rel_path]
        _add_import_file_edges(
            finfo, src_fid, idx.nodes_by_file.get(src_fid, []), idx, ensure, resolved_leaf_imports
        )

    return [
        {
            "source": item["source"],
            "target": item["target"],
            "callCount": item["callCount"],
            "importedSymbols": sorted(item["symbols"]),
            "parallel": item["parallel"],
        }
        for _, item in sorted(agg.items(), key=lambda it: (id_sort_key(it[0][0]), id_sort_key(it[0][1])))
    ]


def _collect_raw_nodes(
    sorted_files: list[FileInfo],
    file_ids: dict[str, str],
    promoted_scripts: set[str] | None = None,
) -> tuple[list[CodeNode], dict[str, int], list[dict]]:
    """Assign deterministic `N<k>` IDs to entrypoints and functions across files."""
    raw_nodes: list[CodeNode] = []
    nodes_per_file: dict[str, int] = {file_ids[f.rel_path]: 0 for f in sorted_files}
    parse_errors: list[dict] = []
    promoted = promoted_scripts or set()

    for finfo in sorted_files:
        fid = file_ids[finfo.rel_path]
        if finfo.parse_error:
            parse_errors.append({"file": finfo.rel_path, "error": finfo.parse_error})
            continue
        eps = list(finfo.entrypoints)
        if finfo.rel_path in promoted and finfo.script_candidate is not None and finfo.script_candidate not in eps:
            eps.append(finfo.script_candidate)
        items: list[tuple[int, str, CodeNode]] = [
            *[(ep.line, ep.name, _ep_to_node("", fid, finfo, ep)) for ep in eps],
            *[(fn.line, fn.qualname, _func_to_node("", fid, finfo, fn)) for fn in finfo.functions],
        ]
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
    return node.trigger in {"main", "script", "cli"} or has_file_entrypoint(idx.nodes_by_file.get(node.file_id, ()))


def _file_imports_file(src_fid: str, dst_fid: str, idx: _SymbolIndex) -> bool:
    if src_fid == dst_fid:
        return False
    finfo = idx.file_by_id.get(src_fid)
    if finfo is None:
        return False
    mods = set(finfo.module_imports)
    targets = set(finfo.imports.values())
    for node in idx.nodes_by_file.get(src_fid, ()):
        mods.update(node.local_module_imports)
        targets.update(node.local_imports.values())
    if any(_resolve_import_file_id(mod, finfo, idx, allow_leaf=True) == dst_fid for mod in mods):
        return True
    for target in targets:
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
    hits: list[tuple[CallSite, str]], keep_fn: Callable[[tuple[CallSite, str]], bool]
) -> list[tuple[CallSite, str]]:
    subset = [h for h in hits if keep_fn(h)]
    return subset or hits


def _filter_cmd_group_hits(hits: list[tuple[CallSite, str]], idx: _SymbolIndex) -> list[tuple[CallSite, str]]:
    filtered = _dedup_hits_by_target(
        [(c, tid) for c, tid in hits if not (c.seq_kind == "multi" and not _has_file_ep(tid, idx))]
    )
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
    for seq_kind in ("multi", "single_seq"):
        if len(filtered) <= 1:
            return filtered
        filtered = _narrow_if_any(filtered, lambda h, sk=seq_kind: h[0].seq_kind != sk)
    return filtered


def _record_resolved_call(
    caller: CodeNode, call: CallSite, target_id: str, finfo: FileInfo, ctx: _CallResolveCtx
) -> None:
    ctx.call_target_map[(caller.id, call.line, call.callee_expr)] = target_id
    sig = (caller.id, target_id, call.line, call.args_text, call.scope)
    bucket = ctx.call_edges.setdefault(
        (caller.id, target_id), {"calls": [], "parallel": False, "parallel_kinds": set()}
    )
    if sig not in ctx.seen_calls:
        ctx.seen_calls.add(sig)
        bucket["calls"].append(
            {"line": call.line, "args": call.args_text, "section": call.section, "scope": call.scope}
        )
    if call.parallel:
        bucket["parallel"] = True
        if call.parallel_kind:
            bucket["parallel_kinds"].add(call.parallel_kind)
    if not (call.script_ref or call.module_ref):
        target_node = ctx.sym_idx.node_by_id.get(target_id)
        if target_node is not None and target_node.file_id != caller.file_id:
            dst_mod = ctx.sym_idx.file_by_id[target_node.file_id].module
            leaf = dst_mod.rsplit(".", 1)[-1] if dst_mod else ""
            eff_imp, eff_mods = _effective_imports(finfo, caller)
            imported_leaf = leaf in eff_mods or any(
                v == leaf or v.startswith(leaf + ".") for v in eff_imp.values()
            )
            if leaf and imported_leaf and leaf not in ctx.sym_idx.file_id_by_mod:
                ctx.resolved_leaf_imports.setdefault(caller.file_id, set()).add(leaf)


def _resolve_value_chain(
    chain: tuple[str, ...],
    finfo: FileInfo,
    idx: _SymbolIndex,
    caller: CodeNode | None = None,
    _seen: frozenset[tuple[str, tuple[str, ...]]] = frozenset(),
) -> str | None:
    if not chain:
        return None
    eff_imports, eff_mods = _effective_imports(finfo, caller)
    if caller is not None:
        if len(chain) == 1:
            return _resolve_single_name(chain[0], caller, finfo, idx, eff_imports, _seen=_seen)[0]
        return _resolve_chain(chain, caller, finfo, idx, eff_imports, eff_mods, _seen=_seen)[0]
    fid = _file_id_for_finfo(finfo, idx)
    if len(chain) == 1:
        name = chain[0]
        if fid and name in idx.local_symbols.get(fid, {}):
            return idx.local_symbols[fid][name]
        if fid and _has_class(fid, name, idx):
            return _pick_class_entry(fid, name, idx)
        return _lookup_dotted_target(finfo.imports[name], finfo, idx) if name in finfo.imports else None
    if fid:
        cls_methods = _lookup_class_methods(".".join(chain[:-1]), fid, finfo, idx, finfo.imports, finfo.module_imports)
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
            if tid := _resolve_value_chain(ref.chain, finfo, sym_idx, caller=None):
                referenced.add(tid)
    return referenced


def _bind_cb_param(param_name: str, target_node: CodeNode, call: CallSite) -> tuple[str, object]:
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
        if dflt := p.get("default", ""):
            return ("default", dflt)
        return ("none", None)
    return ("none", None)


def _is_known_external_cb(
    chain: tuple[str, ...], finfo: FileInfo, idx: _SymbolIndex, caller: CodeNode | None = None
) -> bool:
    if not chain:
        return False
    head = chain[0]
    if head in _BUILTIN_NAMES or head in STDLIB_NAMES:
        return True
    eff_imp, eff_mods = _effective_imports(finfo, caller)
    eff_roots = {m.split(".", 1)[0] for m in eff_mods if m}
    if (head in finfo.all_imports or head in eff_roots) and head not in idx.internal_roots:
        return True
    imp = eff_imp.get(head, "")
    imp_root = imp.split(".", 1)[0] if imp else ""
    return bool(imp_root and imp_root not in idx.internal_roots and (imp_root in finfo.all_imports or imp_root in eff_roots))


def _emit_cb_edge(
    wrapper: CodeNode,
    target_id: str,
    line: int,
    args_text: str,
    scope: str,
    is_par: bool,
    p_kind: str,
    ctx: _CallResolveCtx,
) -> None:
    target_node = ctx.sym_idx.node_by_id.get(target_id)
    if target_node is None or target_node.id == wrapper.id:
        return
    w_finfo = ctx.sym_idx.file_by_id[wrapper.file_id]
    synth = CallSite(
        callee_expr=target_node.qualname,
        attr_chain=(target_node.name,),
        args_text=args_text,
        arg_names=(),
        line=line,
        parallel=is_par,
        parallel_kind=p_kind,
        scope=scope,
    )
    _record_resolved_call(wrapper, synth, target_id, w_finfo, ctx)


def _mark_scoped_edge_parallel(
    caller_id: str, target_id: str, p_kind: str, call_edges: dict[tuple[str, str], dict]
) -> None:
    bucket = call_edges.get((caller_id, target_id))
    if bucket is None:
        return
    bucket["parallel"] = True
    if p_kind:
        bucket["parallel_kinds"].add(p_kind)


def _resolve_default_cb_targets(
    dflt_expr: str, wrapper: CodeNode, finfo: FileInfo, idx: _SymbolIndex
) -> tuple[bool, list[str]]:
    if dflt_expr == "None":
        return True, []
    try:
        expr = ast.parse(dflt_expr, mode="eval").body
    except SyntaxError:
        return False, []
    chain = attr_chain(expr)
    if not chain:
        return False, []
    if tid := _resolve_value_chain(chain, finfo, idx, caller=wrapper):
        return True, [tid]
    return (True, []) if _is_known_external_cb(chain, finfo, idx, caller=wrapper) else (False, [])


def _resolve_lambda_cb_arg(
    cb_arg: CallbackArg,
    wrapper: CodeNode,
    caller: CodeNode,
    cb_line: int,
    is_par: bool,
    p_kind: str,
    ctx: _CallResolveCtx,
) -> None:
    caller_finfo = ctx.sym_idx.file_by_id[caller.file_id]
    for lcall in cb_arg.lambda_calls:
        if len(lcall.attr_chain) == 1 and lcall.attr_chain[0] in caller.nested_closure_names:
            targets = list(ctx.closure_targets.get((caller.id, lcall.attr_chain[0]), ()))
        else:
            tid, _ = _resolve_call(lcall, caller, caller_finfo, ctx.sym_idx)
            targets = [tid] if tid else []
        for tid in targets:
            _emit_cb_edge(wrapper, tid, cb_line, lcall.args_text, "<lambda>", is_par, p_kind, ctx)
            if is_par:
                _mark_scoped_edge_parallel(caller.id, tid, p_kind, ctx.call_edges)


def _resolve_non_forwarded_cb_arg(
    cb_arg: CallbackArg,
    wrapper: CodeNode,
    caller: CodeNode,
    call: CallSite,
    meta: tuple[int, str, bool, str],
    ctx: _CallResolveCtx,
) -> bool:
    """Resolve non-forwarded `CallbackArg` (`meta = (cb_line, cb_args, is_par, p_kind)`); return True if dynamic."""
    cb_line, cb_args, is_par, p_kind = meta
    if cb_arg.kind == "none":
        return False
    if cb_arg.kind == "dynamic":
        return True
    if cb_arg.kind == "lambda":
        _resolve_lambda_cb_arg(cb_arg, wrapper, caller, cb_line, is_par, p_kind, ctx)
        return False
    caller_finfo = ctx.sym_idx.file_by_id[caller.file_id]
    args_lbl = cb_args or call.args_text
    chain = cb_arg.chain
    if len(chain) == 1 and chain[0] in caller.nested_closure_names:
        for tid in ctx.closure_targets.get((caller.id, chain[0]), ()):
            _emit_cb_edge(wrapper, tid, cb_line, args_lbl, chain[0], is_par, p_kind, ctx)
            if is_par:
                _mark_scoped_edge_parallel(caller.id, tid, p_kind, ctx.call_edges)
        return False
    if tid := _resolve_value_chain(chain, caller_finfo, ctx.sym_idx, caller=caller):
        _emit_cb_edge(wrapper, tid, cb_line, args_lbl, "", is_par, p_kind, ctx)
        return False
    return not _is_known_external_cb(chain, caller_finfo, ctx.sym_idx, caller=caller)


def _resolve_param_transitive(
    wrapper: CodeNode,
    param_name: str,
    calls_to_param: list[CallSite],
    callsites_by_target: dict[str, list[tuple[CodeNode, CallSite]]],
    ctx: _CallResolveCtx,
    forwarded_edges: list[tuple[str, str, str, str, bool]],
) -> bool:
    """Resolve `(wrapper, param_name)` across up to 4 forwarding hops; return True if dynamic."""
    is_par = any(c.parallel for c in calls_to_param)
    p_kind = next((c.parallel_kind for c in calls_to_param if c.parallel and c.parallel_kind), "")
    cb_line = calls_to_param[0].line if calls_to_param else wrapper.line
    cb_args = calls_to_param[0].args_text if calls_to_param else "()"
    meta = (cb_line, cb_args, is_par, p_kind)

    has_dyn = False
    queue: deque[tuple[str, str, int]] = deque([(wrapper.id, param_name, 0)])
    visited: set[tuple[str, str]] = {(wrapper.id, param_name)}

    while queue:
        cur_id, cur_param, hop = queue.popleft()
        cur_node = ctx.sym_idx.node_by_id[cur_id]
        cur_finfo = ctx.sym_idx.file_by_id[cur_node.file_id]
        cs_list = callsites_by_target.get(cur_id, [])
        if not cs_list:
            dflt = next((p.get("default", "") for p in cur_node.params if p["name"] == cur_param), "")
            ok, tids = _resolve_default_cb_targets(dflt, cur_node, cur_finfo, ctx.sym_idx) if dflt else (False, [])
            for tid in tids:
                _emit_cb_edge(wrapper, tid, cb_line, cb_args, "", is_par, p_kind, ctx)
            has_dyn = has_dyn or not ok
            continue
        for caller, call in cs_list:
            status, payload = _bind_cb_param(cur_param, cur_node, call)
            if status == "dynamic":
                has_dyn = True
            elif status == "default":
                ok, tids = _resolve_default_cb_targets(str(payload), cur_node, cur_finfo, ctx.sym_idx)
                for tid in tids:
                    _emit_cb_edge(wrapper, tid, cb_line, cb_args or call.args_text, "", is_par, p_kind, ctx)
                has_dyn = has_dyn or not ok
            elif status == "arg":
                assert isinstance(payload, CallbackArg)
                if payload.kind == "ref" and len(payload.chain) == 1 and payload.chain[0] in caller.param_names:
                    nxt = (caller.id, payload.chain[0])
                    forwarded_edges.append((caller.id, payload.chain[0], cur_id, cur_param, is_par))
                    if hop + 1 < 4 and nxt not in visited:
                        visited.add(nxt)
                        queue.append((nxt[0], nxt[1], hop + 1))
                elif _resolve_non_forwarded_cb_arg(payload, wrapper, caller, call, meta, ctx):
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
            if (is_par or w_id in par_wrappers) and caller_id not in par_wrappers:
                par_wrappers.add(caller_id)
                changed = True
        if not changed:
            break
    return par_wrappers


def _resolve_callback_callsites(
    cb_param_calls: dict[str, dict[str, list[CallSite]]],
    callsites_by_target: dict[str, list[tuple[CodeNode, CallSite]]],
    ctx: _CallResolveCtx,
) -> set[str]:
    """Resolve wrapper callback parameters at call sites; return parallel-forwarding wrapper IDs."""
    dynamic_params: set[tuple[str, str]] = set()
    forwarded_edges: list[tuple[str, str, str, str, bool]] = []

    for w_id, param_map in cb_param_calls.items():
        wrapper = ctx.sym_idx.node_by_id[w_id]
        for param_name, calls_to_param in param_map.items():
            if _resolve_param_transitive(
                wrapper, param_name, calls_to_param, callsites_by_target, ctx, forwarded_edges
            ):
                dynamic_params.add((w_id, param_name))

    par_wrappers = _propagate_cb_forwarding(forwarded_edges, dynamic_params)
    for w_id, param_map in cb_param_calls.items():
        wrapper = ctx.sym_idx.node_by_id[w_id]
        for param_name, calls_to_param in param_map.items():
            if (w_id, param_name) in dynamic_params:
                for call in calls_to_param:
                    ctx.unresolved.append(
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
    """Mark parallel helpers and propagate ⚡ + concrete kinds in two order-independent passes."""
    helpers: dict[str, set[str]] = {}
    for node in nodes:
        kinds = set(node.parallel_kinds)
        kinds.update(c.parallel_kind for c in node.source_calls if c.parallel and c.parallel_kind)
        if node.parallel_calls > 0 or kinds or node.id in par_wrappers:
            helpers[node.id] = kinds or {"parallel"}

    # Pass 1: collect concrete parallel kinds produced by parallel-forwarding wrappers.
    for (src, _dst), entry in call_edges.items():
        if src in par_wrappers and entry["parallel"] and entry["parallel_kinds"]:
            bucket = helpers.setdefault(src, set())
            if bucket == {"parallel"}:
                bucket.clear()
            bucket.update(entry["parallel_kinds"])

    # Pass 2: propagate helper status and kinds to all incoming call edges.
    for (_src, dst), entry in call_edges.items():
        if dst in helpers:
            entry["parallel"] = True
            entry["parallel_kinds"].update(helpers[dst])

    return {nid: sorted(kinds) for nid, kinds in helpers.items()}


def _resolve_all_calls(nodes: list[CodeNode], sym_idx: _SymbolIndex) -> tuple[_CallResolveCtx, dict[str, list[str]]]:
    """Resolve all project call sites, callbacks, parallelism, and high-signal unresolved calls."""
    ctx = _CallResolveCtx(sym_idx=sym_idx)
    cb_param_calls: dict[str, dict[str, list[CallSite]]] = {}
    callsites_by_target: dict[str, list[tuple[CodeNode, CallSite]]] = {}

    for caller in nodes:
        finfo = sym_idx.file_by_id[caller.file_id]
        cmd_groups: dict[tuple[int, int], list[CallSite]] = {}
        for call in caller.source_calls:
            if call.script_ref or call.module_ref:
                cmd_groups.setdefault((call.line, call.col), []).append(call)
                continue
            target_id, reason = _resolve_call(call, caller, finfo, sym_idx)
            if target_id is not None:
                _record_resolved_call(caller, call, target_id, finfo, ctx)
                callsites_by_target.setdefault(target_id, []).append((caller, call))
                if call.scope and not call.scope.startswith("<"):
                    ctx.closure_targets.setdefault((caller.id, call.scope.split(".", 1)[0]), []).append(target_id)
            elif reason.startswith("callback parameter '") and reason.endswith("'"):
                cb_param_calls.setdefault(caller.id, {}).setdefault(
                    reason[len("callback parameter '") : -1], []
                ).append(call)
            elif reason:
                ctx.unresolved.append(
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
            hits = [(c, tid) for c in group if (tid := _resolve_call(c, caller, finfo, sym_idx)[0]) is not None]
            for call, target_id in _filter_cmd_group_hits(hits, sym_idx):
                _record_resolved_call(caller, call, target_id, finfo, ctx)
                ctx.cmd_targets.setdefault((caller.id, line, col), []).append((call.callee_expr, target_id))

    par_wrappers = _resolve_callback_callsites(cb_param_calls, callsites_by_target, ctx)
    parallel_helpers = _propagate_parallelism(nodes, ctx.call_edges, par_wrappers)
    return ctx, parallel_helpers


def _lookup_class_const(
    cls_loc: tuple[str, str], attr_name: str, idx: _SymbolIndex
) -> tuple[str, str, str | list[str] | None, ast.expr | None]:
    for fid, cname, finfo in _iter_class_mro(cls_loc[0], cls_loc[1], idx):
        vals = finfo.class_constants.get(cname, {})
        exprs = finfo.class_const_exprs.get(cname, {})
        if attr_name in vals or attr_name in exprs:
            return fid, cname, vals.get(attr_name), exprs.get(attr_name)
    return "", "", None, None


def _resolve_imported_const_sym(
    imp: str, caller: CodeNode, finfo: FileInfo, idx: _SymbolIndex, depth: int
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
        hit_fid, hit_cls, val, expr = _lookup_class_const(cls_loc, name, idx)
        if val is not None:
            return val
        if expr is not None and hit_fid in idx.file_by_id:
            return _resolve_const_expr(
                expr, caller, idx.file_by_id[hit_fid], idx, depth + 1,
                cls_loc=(hit_fid, hit_cls), use_caller_locals=False,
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
            finfo.const_exprs[name], caller, finfo, idx, depth + 1, use_caller_locals=False
        )
    eff_imports, _ = _effective_imports(finfo, caller, use_caller_locals=use_caller_locals)
    return _resolve_imported_const_sym(eff_imports.get(name, ""), caller, finfo, idx, depth)


def _resolve_const_attr(
    chain: tuple[str, ...],
    caller: CodeNode,
    finfo: FileInfo,
    idx: _SymbolIndex,
    depth: int,
    use_caller_locals: bool = True,
) -> str | list[str] | None:
    cur_fid = _file_id_for_finfo(finfo, idx)
    eff_imports, eff_mods = _effective_imports(finfo, caller, use_caller_locals=use_caller_locals)
    cls_loc = _resolve_class_location(".".join(chain[:-1]), cur_fid, finfo, idx, eff_imports, eff_mods)
    if cls_loc is not None:
        hit_fid, hit_cls, val, expr = _lookup_class_const(cls_loc, chain[-1], idx)
        if val is not None:
            return val
        if expr is not None and hit_fid in idx.file_by_id:
            return _resolve_const_expr(
                expr, caller, idx.file_by_id[hit_fid], idx, depth + 1,
                cls_loc=(hit_fid, hit_cls), use_caller_locals=False,
            )
    cands: list[str] = []
    if chain[0] in eff_imports:
        imp_mod = eff_imports[chain[0]]
        cands.append(imp_mod if len(chain) == 2 else f"{imp_mod}.{'.'.join(chain[1:-1])}")
    raw_mod = ".".join(chain[:-1])
    if raw_mod in eff_mods and raw_mod not in cands:
        cands.append(raw_mod)
    attr = chain[-1]
    for mod_cand in cands:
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


def _resolve_path_call_expr(
    expr: ast.Call,
    caller: CodeNode,
    finfo: FileInfo,
    idx: _SymbolIndex,
    depth: int,
    cls_loc: tuple[str, str] | None = None,
    use_caller_locals: bool = True,
) -> str | None:
    chain = attr_chain(expr.func)
    if chain in {("Path",), ("pathlib", "Path"), ("os", "path", "join"), ("os", "fspath")} and expr.args:
        segs: list[str] = []
        for a in expr.args:
            val = _resolve_const_expr(
                a, caller, finfo, idx, depth + 1, cls_loc=cls_loc, use_caller_locals=use_caller_locals
            )
            if not isinstance(val, str):
                return None
            segs.append(val)
        out = segs[0]
        for s in segs[1:]:
            out = s if not out else f"{out.rstrip('/')}/{s.lstrip('/')}"
        return out
    consts = {**finfo.constants, **caller.local_constants} if use_caller_locals else finfo.constants
    return eval_path_expr(expr, consts)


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
    if isinstance(expr, ast.Attribute) and (chain := attr_chain(expr)):
        return _resolve_const_attr(chain, caller, finfo, idx, depth, use_caller_locals=use_caller_locals)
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
        return _resolve_path_call_expr(
            expr, caller, finfo, idx, depth, cls_loc=cls_loc, use_caller_locals=use_caller_locals
        )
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
    kw_map: dict[str, ast.expr] = dict(io_call.kw_exprs)
    tid = call_target_map.get((caller.id, io_call.line, io_call.via))
    callee = idx.node_by_id.get(tid) if tid else None
    if callee is not None and callee.params:
        params = callee.params[1:] if (callee.class_name and callee.params[0]["name"] in {"self", "cls"}) else callee.params
        for p_idx, p in enumerate(params):
            if p_idx < len(io_call.pos_exprs) and p["name"] not in kw_map:
                kw_map[p["name"]] = io_call.pos_exprs[p_idx]
    return kw_map


def _pick_first_kw(bound: dict[str, ast.expr], keys: tuple[str, ...]) -> ast.expr | None:
    return next((bound[k] for k in keys if k in bound), None)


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


def _is_io_passthrough(exprs: tuple[ast.expr | None, ...], caller: CodeNode) -> bool:
    if not caller.name.rsplit(".", 1)[-1].startswith(("read_", "write_", "load_", "save_")):
        return False
    return any(isinstance(e, ast.Name) and e.id in caller.param_names for e in exprs if e is not None)


def _should_flag_nonliteral_io(
    io_call: DataIoCall,
    bound: dict[str, ast.expr],
    has_explicit_kw: bool,
    exprs: tuple[ast.expr | None, ...],
    caller: CodeNode,
) -> bool:
    if _is_io_passthrough(exprs, caller):
        return False
    method = io_call.callee_chain[-1] if io_call.callee_chain else ""
    if method == "read_sql" and not any(
        k in bound for k in ("table", "table_name", "dataset", "path", "filepath", "uri")
    ):
        return False
    if has_explicit_kw:
        return True
    return method in (READ_METHODS | WRITE_METHODS) or method.endswith(_DATA_IO_SUFFIXES)


def _is_inline_sql_or_blank(text: str, via: str) -> bool:
    stripped = text.lstrip()
    if not stripped:
        return True
    first_tok = stripped.split(None, 1)[0].upper()
    if first_tok in SQL_KEYWORDS and len(stripped) > len(first_tok) and stripped[len(first_tok)].isspace():
        return True
    return via.rsplit(".", 1)[-1] == "read_sql" and not stripped.lower().endswith(".sql")


def _resolve_single_io_call(
    io_call: DataIoCall,
    caller: CodeNode,
    finfo: FileInfo,
    sym_idx: _SymbolIndex,
    call_target_map: dict[tuple[str, int, str], str],
) -> tuple[_ResolvedArtifactUse | None, dict | None]:
    bound = _bind_io_args(io_call, caller, call_target_map, sym_idx)
    z_expr = _pick_first_kw(bound, ZONE_KEYS)
    ns_expr = _pick_first_kw(bound, NS_KEYS)
    ds_expr = _pick_first_kw(bound, DS_KEYS)
    has_explicit_kw = any(k in bound for k in (*ZONE_KEYS, *NS_KEYS, *DS_KEYS))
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
        if _should_flag_nonliteral_io(io_call, bound, has_explicit_kw, (ds_expr, z_expr, ns_expr), caller):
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

    if _is_inline_sql_or_blank(ds_val, io_call.via):
        return None, None

    zone = str(z_val).strip("/") if z_val else ""
    ns = str(ns_val).strip("/") if ns_val else ""
    ds_clean = ds_val.replace("\\", "/").strip()
    method = io_call.callee_chain[-1] if io_call.callee_chain else ""
    if (
        not zone
        and not ns
        and "/" not in ds_clean
        and "." not in ds_clean
        and not (has_explicit_kw or method in (READ_METHODS | WRITE_METHODS) or method.endswith(_DATA_IO_SUFFIXES))
    ):
        return None, None

    if zone or ns:
        key = "/".join(p for p in (zone, ns, ds_clean.strip("/")) if p)
        art_kind, name = "dataset", ds_clean
    else:
        key = ds_clean
        art_kind = "dataset" if ("/" not in key and "." not in key) else "file"
        name = _artifact_display_name(key)

    mode_expr = bound.get("mode")
    w_mode_val = _resolve_const_expr(mode_expr, caller, finfo, sym_idx) if mode_expr is not None else ""
    write_mode = w_mode_val if (io_call.mode == "write" and isinstance(w_mode_val, str)) else ""

    part_expr = _pick_first_kw(bound, PART_KEYS)
    part_val = _resolve_const_expr(part_expr, caller, finfo, sym_idx) if part_expr is not None else None
    part_by: tuple[str, ...] = (
        tuple(part_val) if isinstance(part_val, list) else ((part_val,) if isinstance(part_val, str) and part_val else ())
    )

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
) -> tuple[dict[str, list[_ResolvedArtifactUse]], dict[tuple[str, int], list[tuple[str, str]]]]:
    uses_by_node: dict[str, list[_ResolvedArtifactUse]] = {}
    by_line: dict[tuple[str, int], list[tuple[str, str]]] = {}

    for node in nodes:
        finfo = sym_idx.file_by_id[node.file_id]
        items: list[_ResolvedArtifactUse] = []
        seen_keys: set[tuple[str, str, int]] = set()

        for io_call in node.data_io_calls:
            resolved_use, diag = _resolve_single_io_call(io_call, node, finfo, sym_idx, call_target_map)
            if diag is not None:
                unresolved.append(diag)
            if resolved_use is not None and (sig := (resolved_use.key, resolved_use.mode, resolved_use.line)) not in seen_keys:
                seen_keys.add(sig)
                items.append(resolved_use)
                by_line.setdefault((node.id, resolved_use.line), []).append((resolved_use.mode, resolved_use.key))

        for ref in node.source_artifacts:
            if (sig := (ref.path, ref.mode, ref.line)) not in seen_keys:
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

    unresolved.sort(key=lambda u: (u["file"], u["line"], u["expr"], u["caller"], u["reason"]))
    return uses_by_node, by_line


def _compute_node_all_artifacts(
    nodes: list[CodeNode],
    uses_by_node: dict[str, list[_ResolvedArtifactUse]],
    call_edges: dict[tuple[str, str], dict],
) -> dict[str, tuple[set[str], set[str]]]:
    """Compute transitive `(reads, writes)` per node via cycle-safe BFS."""
    children: dict[str, list[str]] = {}
    for src, dst in call_edges:
        if src != dst:
            children.setdefault(src, []).append(dst)

    direct_rw = {
        nid: ({u.key for u in uses if u.mode == "read"}, {u.key for u in uses if u.mode == "write"})
        for nid, uses in uses_by_node.items()
    }

    out: dict[str, tuple[set[str], set[str]]] = {}
    for n in nodes:
        reads: set[str] = set()
        writes: set[str] = set()
        queue = deque([n.id])
        seen = {n.id}
        while queue:
            cur = queue.popleft()
            r_set, w_set = direct_rw.get(cur, (set(), set()))
            reads.update(r_set)
            writes.update(w_set)
            for ch in children.get(cur, ()):
                if ch not in seen:
                    seen.add(ch)
                    queue.append(ch)
        out[n.id] = (reads, writes)
    return out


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
        p: ArtifactNode(
            id=f"A{idx}",
            name=meta_by_key[p].name,
            path=p,
            artifact_kind=meta_by_key[p].artifact_kind,
            zone=meta_by_key[p].zone,
            namespace=meta_by_key[p].namespace,
            dataset=meta_by_key[p].dataset,
        )
        for idx, p in enumerate(sorted_paths, 1)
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
    edges_out: list[dict] = [
        {
            "f": src,
            "t": dst,
            "kind": "call",
            "calls": sorted(info["calls"], key=lambda c: (c["line"], c["args"], c.get("scope", ""))),
            "parallel": info["parallel"],
            "parallelKinds": sorted(info["parallel_kinds"]),
        }
        for (src, dst), info in sorted(
            call_edges.items(), key=lambda item: (id_sort_key(item[0][0]), id_sort_key(item[0][1]))
        )
    ]
    edges_out.extend(
        {
            "f": src,
            "t": dst,
            "kind": kind,
            "calls": sorted(calls, key=lambda c: (c["line"], c["args"])),
            "parallel": False,
            "parallelKinds": [],
        }
        for (src, dst, kind), calls in sorted(
            art_edges.items(),
            key=lambda item: (id_sort_key(item[0][0]), id_sort_key(item[0][1]), item[0][2]),
        )
    )
    return edges_out


def _find_promoted_scripts(
    sorted_files: list[FileInfo], file_ids: dict[str, str], sym_idx: _SymbolIndex
) -> set[str]:
    """Return rel_paths of bare script top-level blocks that touch project calls or resolved artifacts."""
    promoted: set[str] = set()
    for finfo in sorted_files:
        cand = finfo.script_candidate
        if cand is None or cand in finfo.entrypoints:
            continue
        fid = file_ids[finfo.rel_path]
        temp = _ep_to_node("_cand", fid, finfo, cand)
        has_resolved_io = any(
            _resolve_single_io_call(io_call, temp, finfo, sym_idx, {})[0] is not None
            for io_call in cand.data_io_calls
        )
        has_resolved_call = any(_resolve_call(c, temp, finfo, sym_idx)[0] is not None for c in cand.calls)
        if cand.artifacts or has_resolved_io or has_resolved_call:
            promoted.add(finfo.rel_path)
    return promoted


def resolve_project(
    file_infos: list[FileInfo], scan_prefixes: list[str] | None = None
) -> ResolvedProject:
    """Resolve symbols, calls, artifacts, and file imports across parsed files."""
    sorted_files = sorted(file_infos, key=lambda f: f.rel_path)
    file_ids = {f.rel_path: f"M{i}" for i, f in enumerate(sorted_files, 1)}

    raw_nodes, nodes_per_file, parse_errors = _collect_raw_nodes(sorted_files, file_ids)
    sym_idx = _build_index(sorted_files, file_ids, raw_nodes, scan_prefixes=scan_prefixes)
    if promoted := _find_promoted_scripts(sorted_files, file_ids, sym_idx):
        raw_nodes, nodes_per_file, parse_errors = _collect_raw_nodes(
            sorted_files, file_ids, promoted_scripts=promoted
        )
        sym_idx = _build_index(sorted_files, file_ids, raw_nodes, scan_prefixes=scan_prefixes)

    ctx, parallel_helpers = _resolve_all_calls(raw_nodes, sym_idx)
    referenced_nodes = _resolve_all_value_refs(sorted_files, raw_nodes, sym_idx)
    uses_by_node, node_artifacts_by_line = _collect_all_artifact_uses(
        raw_nodes, sym_idx, ctx.call_target_map, ctx.unresolved
    )
    node_all_artifacts = _compute_node_all_artifacts(raw_nodes, uses_by_node, ctx.call_edges)
    artifacts, art_edges = _collect_artifacts(raw_nodes, uses_by_node)
    edges_out = _serialize_edges(ctx.call_edges, art_edges)
    file_edges = _collect_file_edges(
        sorted_files, file_ids, raw_nodes, ctx.call_edges, sym_idx, ctx.resolved_leaf_imports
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
        unresolved=ctx.unresolved,
        parse_errors=parse_errors,
        call_target_map=ctx.call_target_map,
        internal_roots=sym_idx.internal_roots,
        cmd_targets=ctx.cmd_targets,
        resolved_leaf_imports=ctx.resolved_leaf_imports,
        referenced_nodes=referenced_nodes,
        parallel_helpers=parallel_helpers,
        node_artifacts_by_line=node_artifacts_by_line,
        node_all_artifacts=node_all_artifacts,
    )
