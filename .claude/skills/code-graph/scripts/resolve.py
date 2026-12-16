"""Symbol resolution, reverse caller indexing, and bounded internal call-tree builder."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from model import CallerRef, CallRef, ImportRef, ParsedFile, StepItem, Symbol


@dataclass
class ProjectContext:
    """Project-wide lookup tables shared across resolution and adapters."""

    files_by_path: dict[str, ParsedFile]
    files_by_module: dict[str, ParsedFile]
    symbols: dict[str, Symbol]
    symbols_by_qualname: dict[str, str]
    file_local_symbols: dict[str, dict[str, str]]
    class_methods: dict[tuple[str, str], dict[str, str]]
    unique_leaf: dict[str, str]
    file_import_aliases: dict[str, dict[str, str]]
    max_depth: int
    nested_children: dict[str, dict[str, str]] = field(default_factory=dict)
    class_by_qualname: dict[str, tuple[str, str]] = field(default_factory=dict)
    file_local_classes: dict[str, dict[str, tuple[str, str]]] = field(default_factory=dict)
    unique_class_leaf: dict[str, tuple[str, str]] = field(default_factory=dict)
    init_reexports: dict[str, dict[str, str]] = field(default_factory=dict)
    referenced_script_files: set[str] = field(default_factory=set)


def _resolve_relative_module(file_module: str, file_path: str, imp: ImportRef) -> str:
    if imp.level == 0:
        return imp.module
    is_pkg_init = file_path == "__init__.py" or file_path.endswith("/__init__.py")
    effective_drop = max(0, imp.level - 1) if is_pkg_init else imp.level
    parts = [] if (is_pkg_init and file_module == "module") else file_module.split(".")
    drop = min(effective_drop, len(parts))
    base = parts[:-drop] if drop else list(parts)
    if imp.module:
        base.extend(imp.module.split("."))
    return ".".join(base)


def _build_import_aliases(pf: ParsedFile) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for imp in pf.imports:
        if imp.is_star:
            continue
        mod_path = _resolve_relative_module(pf.module, pf.path, imp)
        if imp.name:
            aliases[imp.alias] = f"{mod_path}.{imp.name}" if mod_path else imp.name
        elif imp.alias:
            aliases[imp.alias] = mod_path if imp.has_asname else imp.alias
    return aliases


def build_context(files: list[ParsedFile], max_depth: int) -> ProjectContext:
    """Build project symbol tables, resolve calls, and populate reverse `called_by`."""
    ctx = ProjectContext(
        {f.path: f for f in files}, {f.module: f for f in files}, {}, {}, {}, {}, {}, {}, max_depth
    )
    buckets: dict[str, list[str]] = {}
    cls_buckets: dict[str, list[tuple[str, str]]] = {}

    for pf in files:
        ctx.file_import_aliases[pf.path] = _build_import_aliases(pf)
        if pf.path == "__init__.py" or pf.path.endswith("/__init__.py"):
            ctx.init_reexports[pf.module] = ctx.file_import_aliases[pf.path]
        lcls = ctx.file_local_classes.setdefault(pf.path, {})
        for cname, cqual in pf.defined_classes.items():
            ref = (pf.path, cname)
            ctx.class_by_qualname[cqual] = lcls[cname] = ref
            if "." not in cname:
                cls_buckets.setdefault(cname, []).append(ref)
        lmap = ctx.file_local_symbols.setdefault(pf.path, {})
        for sym in pf.symbols:
            ctx.symbols[sym.id] = sym
            ctx.symbols_by_qualname.setdefault(sym.qualname, sym.id)
            if sym.parent_symbol_id:
                ctx.nested_children.setdefault(sym.parent_symbol_id, {})[sym.name] = sym.id
            elif sym.is_method:
                ctx.class_methods.setdefault((pf.path, sym.class_name), {})[sym.name] = sym.id
            else:
                lmap[sym.name] = sym.id
            if sym.parent_symbol_id is None:
                buckets.setdefault(sym.name, []).append(sym.id)

    ctx.unique_leaf = {k: v[0] for k, v in buckets.items() if len(v) == 1}
    ctx.unique_class_leaf = {k: v[0] for k, v in cls_buckets.items() if len(v) == 1}
    _resolve_all_calls(files, ctx)
    return ctx


def _lookup_with_reexport(
    qual: str, table: dict[str, str] | dict[str, tuple[str, str]], ctx: ProjectContext
):
    if qual in table:
        return table[qual]
    parts = qual.split(".")
    for idx in range(1, len(parts)):
        pkg = ".".join(parts[:idx])
        if pkg not in ctx.init_reexports:
            continue
        attr = parts[idx]
        if target := ctx.init_reexports[pkg].get(attr):
            cand = ".".join([target, *parts[idx + 1 :]])
            if cand in table:
                return table[cand]
    return None


def _resolve_class_name(
    raw_name: str, file_path: str, ctx: ProjectContext
) -> tuple[str, str] | None:
    aliases = ctx.file_import_aliases.get(file_path, {})
    if "." not in raw_name:
        if ref := ctx.file_local_classes.get(file_path, {}).get(raw_name):
            return ref
        if aliased := aliases.get(raw_name):
            return _lookup_with_reexport(aliased, ctx.class_by_qualname, ctx)
        return ctx.unique_class_leaf.get(raw_name)
    parts = raw_name.split(".")
    if parts[0] in aliases:
        expanded = ".".join([aliases[parts[0]], *parts[1:]])
        return _lookup_with_reexport(expanded, ctx.class_by_qualname, ctx)
    return None


def _resolve_receiver_class(
    expr: ast.AST,
    file_path: str,
    ctx: ProjectContext,
    var_classes: dict[str, str],
    seen: frozenset[str],
) -> tuple[str, str] | None:
    if isinstance(expr, ast.Call):
        if isinstance(expr.func, (ast.Name, ast.Attribute)) and (
            cls_ref := _resolve_class_name(ast.unparse(expr.func), file_path, ctx)
        ):
            return cls_ref
        if isinstance(expr.func, ast.Attribute):
            owner = _resolve_receiver_class(expr.func.value, file_path, ctx, var_classes, seen)
            if owner and (mid := ctx.class_methods.get(owner, {}).get(expr.func.attr)):
                return owner if ctx.symbols[mid].returns_self else None
    elif isinstance(expr, ast.Name) and expr.id in var_classes and expr.id not in seen:
        try:
            rhs = ast.parse(var_classes[expr.id], mode="eval").body
        except SyntaxError:
            return None
        return _resolve_receiver_class(rhs, file_path, ctx, var_classes, seen | {expr.id})
    return None


def _resolve_bare(
    callee_raw: str, file_path: str, ctx: ProjectContext, owner_id: str, aliases: dict[str, str]
) -> str | None:
    cur = owner_id
    while cur:
        if nid := ctx.nested_children.get(cur, {}).get(callee_raw):
            return nid
        cur = ctx.symbols[cur].parent_symbol_id if cur in ctx.symbols else ""
    if lid := ctx.file_local_symbols.get(file_path, {}).get(callee_raw):
        return lid
    if aliased := aliases.get(callee_raw):
        return _lookup_with_reexport(aliased, ctx.symbols_by_qualname, ctx)
    return ctx.unique_leaf.get(callee_raw)


def resolve_callee(
    callee_raw: str,
    file_path: str,
    ctx: ProjectContext,
    class_name: str = "",
    self_param: str = "",
    owner_symbol_id: str = "",
    var_classes: dict[str, str] | None = None,
) -> str | None:
    """Resolve callee name deterministically using spec §4 precedence; never guess."""
    if not callee_raw or "[" in callee_raw:
        return None
    vclasses = var_classes or {}
    if "(" in callee_raw:
        try:
            expr = ast.parse(callee_raw, mode="eval").body
        except SyntaxError:
            return None
        if isinstance(expr, ast.Attribute):
            owner = _resolve_receiver_class(expr.value, file_path, ctx, vclasses, frozenset())
            return ctx.class_methods.get(owner, {}).get(expr.attr) if owner else None
        return None

    aliases = ctx.file_import_aliases.get(file_path, {})
    if "." not in callee_raw:
        return _resolve_bare(callee_raw, file_path, ctx, owner_symbol_id, aliases)

    parts = callee_raw.split(".")
    if (
        class_name
        and len(parts) == 2
        and parts[0] in {self_param, "self", "cls"}
        and (mid := ctx.class_methods.get((file_path, class_name), {}).get(parts[1]))
    ):
        return mid
    if len(parts) == 2 and parts[0] in vclasses:
        owner = _resolve_receiver_class(
            ast.Name(id=parts[0]), file_path, ctx, vclasses, frozenset()
        )
        if owner:
            return ctx.class_methods.get(owner, {}).get(parts[1])
    if parts[0] in aliases and (
        hit := _lookup_with_reexport(
            ".".join([aliases[parts[0]], *parts[1:]]), ctx.symbols_by_qualname, ctx
        )
    ):
        return hit
    return None


def _resolve_all_calls(files: list[ParsedFile], ctx: ProjectContext) -> None:
    rev: dict[str, dict[tuple[str, str, int], CallerRef]] = {}
    for pf in files:
        cbl = {c.line: cell for cell in pf.cells for c in cell.calls}
        for sym in pf.symbols:
            s_ctx = (pf.path, ctx, sym.class_name, sym.self_param, sym.id, sym.local_var_classes)
            for c in sym.calls:
                c.target_symbol_id = tid = resolve_callee(c.callee, *s_ctx)
                c.is_internal = tid is not None
                if tid:
                    rev.setdefault(tid, {})[(sym.id, pf.path, c.line)] = CallerRef(
                        sym.id, sym.qualname, pf.path, c.line, "function"
                    )
        for c in pf.module_calls:
            c.target_symbol_id = tid = resolve_callee(
                c.callee, pf.path, ctx, var_classes=pf.module_var_classes
            )
            c.is_internal = tid is not None
            if tid:
                cell = cbl.get(c.line)
                lbl = f"{pf.path} ({cell.title})" if cell else pf.path
                rev.setdefault(tid, {})[(c.owner_id, pf.path, c.line)] = CallerRef(
                    c.owner_id, lbl, pf.path, c.line, "cell" if cell else "module"
                )
    for sid, sym in ctx.symbols.items():
        sym.called_by = sorted(
            rev.get(sid, {}).values(), key=lambda r: (r.file, r.line, r.caller_id)
        )


def build_call_steps(
    calls: list[CallRef],
    ctx: ProjectContext,
    max_depth: int,
    active_path: frozenset[str] = frozenset(),
    depth: int = 1,
) -> list[StepItem]:
    """Expand project-internal calls recursively up to `max_depth` with cycle guard."""
    steps: list[StepItem] = []
    for c in calls:
        tid = c.target_symbol_id if c.target_symbol_id in ctx.symbols else None
        cyc = bool(tid and tid in active_path)
        kids = (
            build_call_steps(ctx.symbols[tid].calls, ctx, max_depth, active_path | {tid}, depth + 1)
            if (tid and not cyc and depth < max_depth)
            else []
        )
        lbl = f"await {c.callee}" if c.is_await else c.callee
        steps.append(
            StepItem(
                lbl,
                c.callee,
                c.args_text,
                c.file,
                c.line,
                c.assigned_to,
                c.condition,
                c.is_await,
                tid is not None,
                cyc,
                tid,
                kids,
            )
        )
    return steps
