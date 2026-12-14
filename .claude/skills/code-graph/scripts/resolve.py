"""Cross-file symbol, call, artifact, and module-dependency resolution.

Takes parsed `FileInfo` objects from `astparse.py`, assigns deterministic IDs,
resolves project-internal calls (direct, aliased, relative, `self.method()`,
local instance variables, dotted module chains), aggregates call and artifact
edges, flags high-signal dynamic/ambiguous calls, and builds file-level edges.
"""

from __future__ import annotations

import ast
import re
import sys
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from astparse import ArtifactRef, CallSite, EntrypointBlock, FileInfo, FuncDef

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
    internal_roots: set[str] = field(default_factory=set)
    cmd_targets: dict[tuple[str, int, int], list[tuple[str, str]]] = field(default_factory=dict)
    resolved_leaf_imports: dict[str, set[str]] = field(default_factory=dict)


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
    if (mod, cls_name) in idx.module_classes:
        owner_fid = idx.file_id_by_mod.get(mod)
        if owner_fid:
            return owner_fid, cls_name
    if depth >= 5:
        return None
    owner_fid = idx.file_id_by_mod.get(mod)
    if not owner_fid:
        return None
    owner_finfo = idx.file_by_id[owner_fid]
    reexport = owner_finfo.imports.get(cls_name, "")
    if reexport and "." in reexport:
        next_mod, next_cls = reexport.rsplit(".", 1)
        for cand_mod in _candidate_modules(next_mod, owner_finfo, idx):
            hit = _resolve_class_in_mod(cand_mod, next_cls, idx, depth=depth + 1)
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
        if class_expr in idx.local_classes[file_id]:
            return file_id, class_expr
        imported = eff_imports.get(class_expr, "")
        if "." in imported:
            mod, cls_name = imported.rsplit(".", 1)
            for cand_mod in _candidate_modules(mod, finfo, idx):
                hit = _resolve_class_in_mod(cand_mod, cls_name, idx)
                if hit is not None:
                    return hit
        return None
    mod_prefix, cls_name = class_expr.rsplit(".", 1)
    if mod_prefix in eff_mod_imports:
        for cand_mod in _candidate_modules(mod_prefix, finfo, idx):
            hit = _resolve_class_in_mod(cand_mod, cls_name, idx)
            if hit is not None:
                return hit
    parts = class_expr.split(".")
    if parts[0] in eff_imports:
        base = eff_imports[parts[0]]
        mod = ".".join([base, *parts[1:-1]]) if len(parts) > 2 else base
        for cand_mod in _candidate_modules(mod, finfo, idx):
            hit = _resolve_class_in_mod(cand_mod, cls_name, idx)
            if hit is not None:
                return hit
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


def _record_resolved_call(
    caller: CodeNode,
    call: CallSite,
    target_id: str,
    finfo: FileInfo,
    sym_idx: _SymbolIndex,
    call_edges: dict[tuple[str, str], dict],
    call_target_map: dict[tuple[str, int, str], str],
    resolved_leaf_imports: dict[str, set[str]],
) -> None:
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
            "scope": call.scope,
        }
    )
    if call.parallel:
        bucket["parallel"] = True
        bucket["parallel_kinds"].add(call.parallel_kind)
    if not (call.script_ref or call.module_ref):
        target_node = sym_idx.node_by_id.get(target_id)
        if target_node is not None and target_node.file_id != caller.file_id:
            dst_mod = sym_idx.file_by_id[target_node.file_id].module
            leaf = dst_mod.rsplit(".", 1)[-1] if dst_mod else ""
            if leaf and leaf in finfo.all_imports and leaf not in sym_idx.file_id_by_mod:
                resolved_leaf_imports.setdefault(caller.file_id, set()).add(leaf)


def _resolve_all_calls(
    nodes: list[CodeNode], sym_idx: _SymbolIndex
) -> tuple[
    dict[tuple[str, str], dict],
    dict[tuple[str, int, str], str],
    list[dict],
    dict[tuple[str, int, int], list[tuple[str, str]]],
    dict[str, set[str]],
]:
    """Resolve all project call sites and record high-signal unresolved calls."""
    call_edges: dict[tuple[str, str], dict] = {}
    call_target_map: dict[tuple[str, int, str], str] = {}
    unresolved: list[dict] = []
    cmd_targets: dict[tuple[str, int, int], list[tuple[str, str]]] = {}
    resolved_leaf_imports: dict[str, set[str]] = {}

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
                    resolved_leaf_imports,
                )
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
                    resolved_leaf_imports,
                )
                cmd_targets.setdefault((caller.id, line, col), []).append(
                    (call.callee_expr, target_id)
                )

    unresolved.sort(key=lambda u: (u["file"], u["line"], u["expr"]))
    return call_edges, call_target_map, unresolved, cmd_targets, resolved_leaf_imports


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
        touches_project = bool(cand.artifacts) or any(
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
    call_edges, call_target_map, unresolved, cmd_targets, resolved_leaf_imports = _resolve_all_calls(
        raw_nodes, sym_idx
    )
    artifacts, art_edges = _collect_artifacts(raw_nodes)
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
    )
