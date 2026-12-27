"""Cross-file symbol resolution, reverse caller index, and bounded call-tree expansion.

Resolution is deterministic and never guesses: a call links to a project symbol only
when exactly one target is justified by scope, imports, or a unique project-wide name.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from dataclasses import dataclass, field

from core.ast_utils import unparse, unwrap_annotation_name
from core.model import CallerRef, CallRef, ImportRef, ParsedFile, StepItem, Symbol

ClassRef = tuple[str, str]  # (file path, dotted class name within the file)


@dataclass
class ProjectContext:
    """Project-wide lookup tables shared by resolution and adapters."""

    max_depth: int
    files_by_path: dict[str, ParsedFile] = field(default_factory=dict)
    files_by_module: dict[str, ParsedFile] = field(default_factory=dict)
    symbols: dict[str, Symbol] = field(default_factory=dict)
    symbols_by_qualname: dict[str, str] = field(default_factory=dict)
    file_local_symbols: dict[str, dict[str, str]] = field(default_factory=dict)
    nested_children: dict[str, dict[str, str]] = field(default_factory=dict)
    class_methods: dict[ClassRef, dict[str, str]] = field(default_factory=dict)
    unique_leaf: dict[str, str] = field(default_factory=dict)
    file_import_aliases: dict[str, dict[str, tuple[str, ...]]] = field(default_factory=dict)
    init_reexports: dict[str, dict[str, tuple[str, ...]]] = field(default_factory=dict)
    class_by_qualname: dict[str, ClassRef] = field(default_factory=dict)
    file_local_classes: dict[str, dict[str, ClassRef]] = field(default_factory=dict)
    unique_class_leaf: dict[str, ClassRef] = field(default_factory=dict)
    class_attr_classes: dict[ClassRef, dict[str, ClassRef]] = field(default_factory=dict)
    module_suffixes: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # Filled by the Airflow adapter; read by the script adapter.
    referenced_script_files: set[str] = field(default_factory=set)


def is_init_file(path: str) -> bool:
    return path == "__init__.py" or path.endswith("/__init__.py")


def _absolute_module(pf: ParsedFile, imp: ImportRef) -> str:
    if imp.level == 0:
        return imp.module
    is_pkg = is_init_file(pf.path)
    drop = max(0, imp.level - 1) if is_pkg else imp.level
    parts = [] if (is_pkg and pf.module == "module") else pf.module.split(".")
    if drop > len(parts):
        return ""
    base = parts[: len(parts) - drop]
    return ".".join([*base, *imp.module.split(".")] if imp.module else base)


def _resolve_mod_candidates(mod: str, ctx: ProjectContext) -> tuple[str, ...]:
    if not mod:
        return ()
    return ctx.module_suffixes.get(mod, (mod,))


def _from_import_targets(
    imp: ImportRef, mod: str, mods: tuple[str, ...], ctx: ProjectContext
) -> tuple[str, ...]:
    targets = tuple(f"{m}.{imp.name}" for m in mods) if mods else (imp.name,)
    if imp.level == 0:
        raw = f"{mod}.{imp.name}" if mod else imp.name
        if (
            raw not in ctx.files_by_module
            and not any(t in ctx.files_by_module for t in targets)
            and (extra := ctx.module_suffixes.get(raw))
        ):
            return tuple(dict.fromkeys([*targets, *extra]))
    return targets


def _bare_import_targets(imp: ImportRef, mod: str, mods: tuple[str, ...]) -> tuple[str, ...]:
    if imp.has_asname or "." not in mod:
        return mods or (imp.alias,)
    suffix = "." + mod
    mapped = [
        f"{m.removesuffix(suffix)}.{imp.alias}" if m != mod and m.endswith(suffix) else imp.alias
        for m in mods
    ]
    return tuple(dict.fromkeys(mapped)) or (imp.alias,)


def _import_aliases(pf: ParsedFile, ctx: ProjectContext) -> dict[str, tuple[str, ...]]:
    """Map each local import alias to the candidate dotted names it may refer to."""
    aliases: dict[str, tuple[str, ...]] = {}
    for imp in pf.imports:
        if imp.is_star:
            continue
        mod = _absolute_module(pf, imp)
        mods = _resolve_mod_candidates(mod, ctx) if imp.level == 0 else ((mod,) if mod else ())
        if imp.name:
            aliases[imp.alias] = _from_import_targets(imp, mod, mods, ctx)
        elif imp.alias:
            aliases[imp.alias] = _bare_import_targets(imp, mod, mods)
    return aliases


def _same_name_chain(suffix: str, mods: list[str], ctx: ProjectContext) -> tuple[str, ...] | None:
    if "." in suffix or not mods:
        return None
    ordered = sorted(set(mods), key=lambda m: (len(m), m))
    for a, b in zip(ordered, ordered[1:], strict=False):
        pf = ctx.files_by_module.get(a)
        if (
            b != f"{a}.{suffix}"
            or pf is None
            or not is_init_file(pf.path)
            or pf.path == "__init__.py"
        ):
            return None
    while ordered[0] == f"{suffix}.{suffix}" or ordered[0].endswith(f".{suffix}.{suffix}"):
        parent = ordered[0].removesuffix(f".{suffix}")
        if parent in ctx.files_by_module:
            break
        ordered.insert(0, parent)
    return tuple(ordered)


def _build_module_suffixes(
    files: list[ParsedFile], ctx: ProjectContext
) -> dict[str, tuple[str, ...]]:
    suffix_buckets: dict[str, list[str]] = {}
    for pf in files:
        parts = pf.module.split(".")
        for idx in range(len(parts)):
            suffix_buckets.setdefault(".".join(parts[idx:]), []).append(pf.module)
    resolved: dict[str, tuple[str, ...]] = {}
    for suffix, mods in suffix_buckets.items():
        uniq = sorted(set(mods), key=lambda m: (len(m), m))
        if chain := _same_name_chain(suffix, uniq, ctx):
            if len(chain) > 1 or suffix not in ctx.files_by_module:
                resolved[suffix] = chain
        elif len(uniq) == 1 and suffix not in ctx.files_by_module:
            resolved[suffix] = (uniq[0],)
    return resolved


def build_context(files: list[ParsedFile], max_depth: int) -> ProjectContext:
    """Build symbol tables, resolve every call site, and populate `called_by`."""
    ctx = ProjectContext(max_depth, {f.path: f for f in files}, {f.module: f for f in files})
    ctx.module_suffixes = _build_module_suffixes(files, ctx)
    leaf_buckets: dict[str, list[str]] = {}
    class_buckets: dict[str, list[ClassRef]] = {}

    for pf in files:
        ctx.file_import_aliases[pf.path] = _import_aliases(pf, ctx)
        if is_init_file(pf.path):
            ctx.init_reexports[pf.module] = ctx.file_import_aliases[pf.path]
        local_classes = ctx.file_local_classes.setdefault(pf.path, {})
        for cname, cqual in pf.defined_classes.items():
            ref = (pf.path, cname)
            ctx.class_by_qualname[cqual] = local_classes[cname] = ref
            if "." not in cname:
                class_buckets.setdefault(cname, []).append(ref)
        local_syms = ctx.file_local_symbols.setdefault(pf.path, {})
        for sym in pf.symbols:
            ctx.symbols[sym.id] = sym
            ctx.symbols_by_qualname.setdefault(sym.qualname, sym.id)
            if sym.parent_symbol_id:
                ctx.nested_children.setdefault(sym.parent_symbol_id, {})[sym.name] = sym.id
                continue
            if sym.is_method:
                ctx.class_methods.setdefault((pf.path, sym.class_name), {})[sym.name] = sym.id
            else:
                local_syms[sym.name] = sym.id
            leaf_buckets.setdefault(sym.name, []).append(sym.id)

    ctx.unique_leaf = {k: v[0] for k, v in leaf_buckets.items() if len(v) == 1}
    ctx.unique_class_leaf = {k: v[0] for k, v in class_buckets.items() if len(v) == 1}
    _build_class_attrs(files, ctx)
    _resolve_all_calls(files, ctx)
    return ctx


def _lookup_one[T](qual: str, table: dict[str, T], ctx: ProjectContext) -> list[T]:
    """Look up a dotted name, following one hop of package `__init__.py` re-exports."""
    if qual in table:
        return [table[qual]]
    hits: list[T] = []
    parts = qual.split(".")
    for idx in range(1, len(parts)):
        reexports = ctx.init_reexports.get(".".join(parts[:idx]), {})
        for target in reexports.get(parts[idx], ()):
            cand = ".".join([target, *parts[idx + 1 :]])
            if cand in table:
                hits.append(table[cand])
    return hits


def _lookup[T](cands: tuple[str, ...], table: dict[str, T], ctx: ProjectContext) -> T | None:
    """Resolve candidate dotted names only when every matching lookup agrees on one target."""
    found: T | None = None
    for qual in cands:
        for hit in _lookup_one(qual, table, ctx):
            if found is not None and hit != found:
                return None
            found = hit
    return found


def _expand_alias(dotted: str, aliases: dict[str, tuple[str, ...]]) -> tuple[str, ...]:
    head, _, rest = dotted.partition(".")
    targets = aliases.get(head)
    if not targets:
        return ()
    return tuple(f"{t}.{rest}" for t in targets) if rest else targets


def _resolve_class(name: str, file_path: str, ctx: ProjectContext) -> ClassRef | None:
    aliases = ctx.file_import_aliases.get(file_path, {})
    if ref := ctx.file_local_classes.get(file_path, {}).get(name):
        return ref
    if expanded := _expand_alias(name, aliases):
        return _lookup(expanded, ctx.class_by_qualname, ctx)
    return None if "." in name else ctx.unique_class_leaf.get(name)


def _annotation_class(
    expr: ast.AST | None,
    file_path: str,
    ctx: ProjectContext,
    enclosing_class: str = "",
    *,
    unwrap_cm: bool = False,
) -> ClassRef | None:
    name = unwrap_annotation_name(expr, unwrap_cm=unwrap_cm)
    if not name:
        return None
    if enclosing_class and (name == "Self" or name.endswith(".Self")):
        return (file_path, enclosing_class)
    return _resolve_class(name, file_path, ctx)


def _sym_return_class(
    sym: Symbol, ctx: ProjectContext, *, unwrap_cm: bool = False
) -> ClassRef | None:
    if sym.returns_self and sym.class_name and not unwrap_cm:
        return (sym.file, sym.class_name)
    return _annotation_class(
        sym.return_annotation, sym.file, ctx, sym.class_name, unwrap_cm=unwrap_cm
    )


def _build_class_attrs(files: list[ParsedFile], ctx: ProjectContext) -> None:
    for pf in files:
        for cname, attrs in pf.class_attr_types.items():
            table = ctx.class_attr_classes.setdefault((pf.path, cname), {})
            for attr, ann in attrs.items():
                if ref := _annotation_class(ann, pf.path, ctx, cname):
                    table[attr] = ref
    for pf in files:
        methods = [s for s in pf.symbols if s.is_method and s.class_name]
        methods.sort(key=lambda s: (s.name != "__init__", s.line))
        for sym in methods:
            table = ctx.class_attr_classes.setdefault((pf.path, sym.class_name), {})
            for attr, ann in sym.attr_types.items():
                if attr not in table and (
                    ref := _annotation_class(ann, pf.path, ctx, sym.class_name)
                ):
                    table[attr] = ref
            for attr, val in sym.attr_values.items():
                if attr not in table and (ref := _receiver_class(val, pf.path, ctx, owner=sym)):
                    table[attr] = ref


def _scope_var_class(
    name: str,
    file_path: str,
    ctx: ProjectContext,
    scope: Symbol | ParsedFile,
    key: tuple[str, str],
    seen: frozenset[tuple[str, str]],
) -> ClassRef | None:
    owner = scope if isinstance(scope, Symbol) else None
    enclosing = owner.class_name if owner else ""
    if ref := _annotation_class(scope.var_types.get(name), file_path, ctx, enclosing):
        return ref
    if name in scope.var_classes:
        return _receiver_class(
            scope.var_classes[name],
            file_path,
            ctx,
            owner,
            seen | {key},
            unwrap_cm=name in scope.cm_vars,
        )
    return None


def _var_class(
    name: str,
    file_path: str,
    ctx: ProjectContext,
    owner: Symbol | None,
    seen: frozenset[tuple[str, str]],
) -> ClassRef | None:
    if owner and owner.class_name and owner.self_param and name == owner.self_param:
        return (file_path, owner.class_name)
    cur = owner
    while cur is not None:
        key = (cur.id, name)
        if key in seen:
            return None
        if ref := _scope_var_class(name, file_path, ctx, cur, key, seen):
            return ref
        if any(p.name == name for p in cur.params):
            return None
        cur = ctx.symbols.get(cur.parent_symbol_id) if cur.parent_symbol_id else None
    pf = ctx.files_by_path.get(file_path)
    key = ("module", name)
    if pf is None or key in seen:
        return None
    return _scope_var_class(name, file_path, ctx, pf, key, seen)


def _call_receiver_class(
    call: ast.Call,
    file_path: str,
    ctx: ProjectContext,
    owner: Symbol | None,
    seen: frozenset[tuple[str, str]],
    *,
    unwrap_cm: bool = False,
) -> ClassRef | None:
    func = call.func
    func_str = unparse(func)
    if isinstance(func, (ast.Name, ast.Attribute)) and (
        ref := _resolve_class(func_str, file_path, ctx)
    ):
        return ref
    if isinstance(func, ast.Name):
        sid = _resolve_bare(func.id, file_path, ctx, owner.id if owner else "")
        sym = ctx.symbols.get(sid) if sid else None
        return _sym_return_class(sym, ctx, unwrap_cm=unwrap_cm) if sym else None
    if isinstance(func, ast.Attribute):
        recv = _receiver_class(func.value, file_path, ctx, owner, seen)
        if recv and (mid := ctx.class_methods.get(recv, {}).get(func.attr)):
            return _sym_return_class(ctx.symbols[mid], ctx, unwrap_cm=unwrap_cm)
        if (cls_ref := _resolve_class(unparse(func.value), file_path, ctx)) and (
            mid := ctx.class_methods.get(cls_ref, {}).get(func.attr)
        ):
            return _sym_return_class(ctx.symbols[mid], ctx, unwrap_cm=unwrap_cm)
        expanded = _expand_alias(func_str, ctx.file_import_aliases.get(file_path, {}))
        sid = _lookup(expanded, ctx.symbols_by_qualname, ctx) if expanded else None
        if sid and sid in ctx.symbols:
            return _sym_return_class(ctx.symbols[sid], ctx, unwrap_cm=unwrap_cm)
    return None


def _receiver_class(
    expr: ast.AST,
    file_path: str,
    ctx: ProjectContext,
    owner: Symbol | None = None,
    seen: frozenset[tuple[str, str]] = frozenset(),
    *,
    unwrap_cm: bool = False,
) -> ClassRef | None:
    """Infer the class of a receiver expression from constructors, annotations, or returns."""
    if isinstance(expr, ast.Await):
        return _receiver_class(expr.value, file_path, ctx, owner, seen, unwrap_cm=unwrap_cm)
    if isinstance(expr, ast.Call):
        return _call_receiver_class(expr, file_path, ctx, owner, seen, unwrap_cm=unwrap_cm)
    if isinstance(expr, ast.Name):
        return _var_class(expr.id, file_path, ctx, owner, seen)
    if isinstance(expr, ast.Attribute):
        base = _receiver_class(expr.value, file_path, ctx, owner, seen)
        return ctx.class_attr_classes.get(base, {}).get(expr.attr) if base else None
    return None


def _resolve_bare(
    name: str, file_path: str, ctx: ProjectContext, owner_id: str, strict: bool = False
) -> str | None:
    cur: str | None = owner_id
    while cur:  # enclosing nested-function scopes, innermost first
        if nid := ctx.nested_children.get(cur, {}).get(name):
            return nid
        cur = ctx.symbols[cur].parent_symbol_id if cur in ctx.symbols else None
    if lid := ctx.file_local_symbols.get(file_path, {}).get(name):
        return lid
    if aliased := ctx.file_import_aliases.get(file_path, {}).get(name):
        return _lookup(aliased, ctx.symbols_by_qualname, ctx)
    return None if strict else ctx.unique_leaf.get(name)


def resolve_callee(
    callee: str,
    file_path: str,
    ctx: ProjectContext,
    owner: Symbol | None = None,
    strict: bool = False,
) -> str | None:
    """Resolve a callee expression to a symbol id.

    `strict` (callbacks passed as arguments) skips the unique-leaf-name guess.

    Precedence: enclosing nested scopes -> file-local -> imports (with `__init__`
    re-exports) -> unique project-wide leaf name; `self.m()` / `cls.m()` within a class;
    methods on receivers whose class is statically known.
    """
    if not callee:
        return None
    if "(" in callee or "[" in callee:  # chained receiver such as `Factory(["a"]).run`
        try:
            expr = ast.parse(callee, mode="eval").body
        except SyntaxError:
            return None
        if not isinstance(expr, ast.Attribute):
            return None
        cls_ref = _receiver_class(expr.value, file_path, ctx, owner)
        return ctx.class_methods.get(cls_ref, {}).get(expr.attr) if cls_ref else None

    if "." not in callee:
        return _resolve_bare(callee, file_path, ctx, owner.id if owner else "", strict)

    parts = callee.split(".")
    cls_ref = _var_class(parts[0], file_path, ctx, owner, frozenset())
    for attr in parts[1:-1]:
        cls_ref = ctx.class_attr_classes.get(cls_ref, {}).get(attr) if cls_ref else None
    if cls_ref and (mid := ctx.class_methods.get(cls_ref, {}).get(parts[-1])):
        return mid
    expanded = _expand_alias(callee, ctx.file_import_aliases.get(file_path, {}))
    if expanded and (sid := _lookup(expanded, ctx.symbols_by_qualname, ctx)):
        return sid
    if not strict and len(parts) >= 2:
        local_cls = ctx.file_local_classes.get(file_path, {}).get(".".join(parts[:-1]))
        if local_cls:
            return ctx.class_methods.get(local_cls, {}).get(parts[-1])
    return None


def _resolve_all_calls(files: list[ParsedFile], ctx: ProjectContext) -> None:
    callers: dict[str, dict[tuple[str, str, int], CallerRef]] = {}

    def link(call: CallRef, tid: str | None, ref: CallerRef) -> None:
        call.target_symbol_id, call.is_internal = tid, tid is not None
        if tid:
            callers.setdefault(tid, {})[(ref.caller_id, ref.file, ref.line)] = ref

    for pf in files:
        cell_by_line = {c.line: cell for cell in pf.cells for c in cell.calls}
        for sym in pf.symbols:
            params = {p.name for p in sym.params}
            for c in sym.calls:
                tid = None
                if not (c.via and c.callee in params):
                    tid = resolve_callee(c.callee, pf.path, ctx, owner=sym, strict=bool(c.via))
                link(c, tid, CallerRef(sym.id, sym.qualname, pf.path, c.line, "function"))
            sym.calls = [c for c in sym.calls if c.is_internal or not c.via]
        for c in pf.module_calls:
            tid = resolve_callee(c.callee, pf.path, ctx, strict=bool(c.via))
            cell = cell_by_line.get(c.line)
            label = f"{pf.path} ({cell.title})" if cell else pf.path
            link(
                c, tid, CallerRef(c.owner_id, label, pf.path, c.line, "cell" if cell else "module")
            )

        keep = [c for c in pf.module_calls if c.is_internal or not c.via]
        pf.module_calls = keep
        for cell in pf.cells:
            cell.calls = [c for c in cell.calls if c.is_internal or not c.via]

    for sid, sym in ctx.symbols.items():
        sym.called_by = sort_callers(callers.get(sid, {}).values())


def sort_callers(refs: Iterable[CallerRef]) -> list[CallerRef]:
    return sorted(refs, key=lambda r: (r.file, r.line, r.caller_id))


def build_call_steps(
    calls: list[CallRef],
    ctx: ProjectContext,
    active: frozenset[str] = frozenset(),
    depth: int = 1,
) -> list[StepItem]:
    """Expand internal calls recursively up to `ctx.max_depth`, marking cycles."""
    steps: list[StepItem] = []
    for c in calls:
        tid = c.target_symbol_id if c.target_symbol_id in ctx.symbols else None
        cycle = tid is not None and tid in active
        children = (
            build_call_steps(ctx.symbols[tid].calls, ctx, active | {tid}, depth + 1)
            if tid and not cycle and depth < ctx.max_depth
            else []
        )
        steps.append(
            StepItem(
                label=f"await {c.callee}" if c.is_await else c.callee,
                callee=c.callee,
                args_text=c.args_text,
                file=c.file,
                line=c.line,
                assigned_to=c.assigned_to,
                condition=c.condition,
                is_internal=tid is not None,
                is_cycle=cycle,
                via=c.via,
                target_symbol_id=tid,
                children=children,
            )
        )
    return steps


def symbol_steps(sym: Symbol, ctx: ProjectContext) -> list[StepItem]:
    """Call tree rooted at `sym` (the symbol itself counts as active for cycle checks)."""
    return build_call_steps(sym.calls, ctx, frozenset({sym.id}))


def class_method(cls_name: str, file_path: str, ctx: ProjectContext, *methods: str) -> str | None:
    """Symbol id of the first of `methods` defined on project class `cls_name`."""
    ref = _resolve_class(cls_name, file_path, ctx)
    found = ctx.class_methods.get(ref, {}) if ref else {}
    return next((found[m] for m in methods if m in found), None)
