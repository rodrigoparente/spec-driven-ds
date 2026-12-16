"""Symbol resolution, reverse caller indexing, and bounded internal call-tree builder."""

from __future__ import annotations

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
            aliases[imp.alias] = mod_path if imp.alias != imp.module.split(".")[0] else imp.alias
    return aliases


def build_context(files: list[ParsedFile], max_depth: int) -> ProjectContext:
    """Build project symbol tables, resolve calls, and populate reverse `called_by`."""
    symbols, by_qual, file_local, cls_meth, buckets, aliases = {}, {}, {}, {}, {}, {}
    for pf in files:
        aliases[pf.path] = _build_import_aliases(pf)
        lmap = file_local.setdefault(pf.path, {})
        for sym in pf.symbols:
            symbols[sym.id] = sym
            by_qual.setdefault(sym.qualname, sym.id)
            (cls_meth.setdefault((pf.path, sym.class_name), {}) if sym.is_method else lmap)[
                sym.name
            ] = sym.id
            buckets.setdefault(sym.name, []).append(sym.id)
    ctx = ProjectContext(
        {f.path: f for f in files},
        {f.module: f for f in files},
        symbols,
        by_qual,
        file_local,
        cls_meth,
        {k: v[0] for k, v in buckets.items() if len(v) == 1},
        aliases,
        max_depth,
    )
    _resolve_all_calls(files, ctx)
    return ctx


def resolve_callee(
    callee_raw: str, file_path: str, ctx: ProjectContext, class_name: str = "", self_param: str = ""
) -> str | None:
    """Resolve callee name deterministically using spec §4 precedence; never guess."""
    if not callee_raw or "(" in callee_raw or "[" in callee_raw:
        return None
    aliases = ctx.file_import_aliases.get(file_path, {})

    if "." not in callee_raw:
        local_id = ctx.file_local_symbols.get(file_path, {}).get(callee_raw)
        if local_id:
            return local_id
        aliased = aliases.get(callee_raw)
        if aliased and aliased in ctx.symbols_by_qualname:
            return ctx.symbols_by_qualname[aliased]
        return ctx.unique_leaf.get(callee_raw)

    parts = callee_raw.split(".")
    head = parts[0]
    if class_name and len(parts) == 2 and head in {self_param, "self", "cls"}:
        method_id = ctx.class_methods.get((file_path, class_name), {}).get(parts[1])
        if method_id:
            return method_id
    if head in aliases:
        expanded = ".".join([aliases[head], *parts[1:]])
        if expanded in ctx.symbols_by_qualname:
            return ctx.symbols_by_qualname[expanded]
    return None


def _resolve_all_calls(files: list[ParsedFile], ctx: ProjectContext) -> None:
    rev: dict[str, dict[tuple[str, str, int], CallerRef]] = {}
    for pf in files:
        cbl = {c.line: cell for cell in pf.cells for c in cell.calls}
        for sym in pf.symbols:
            for c in sym.calls:
                c.target_symbol_id = tid = resolve_callee(
                    c.callee, pf.path, ctx, sym.class_name, sym.self_param
                )
                c.is_internal = tid is not None
                if tid:
                    rev.setdefault(tid, {})[(sym.id, pf.path, c.line)] = CallerRef(
                        sym.id, sym.qualname, pf.path, c.line, "function"
                    )
        for c in pf.module_calls:
            c.target_symbol_id = tid = resolve_callee(c.callee, pf.path, ctx)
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
    for call in calls:
        tid = call.target_symbol_id if call.target_symbol_id in ctx.symbols else None
        cyc = bool(tid and tid in active_path)
        kids = (
            build_call_steps(ctx.symbols[tid].calls, ctx, max_depth, active_path | {tid}, depth + 1)
            if (tid and not cyc and depth < max_depth)
            else []
        )
        steps.append(
            StepItem(
                f"await {call.callee}" if call.is_await else call.callee,
                call.callee,
                call.args_text,
                call.file,
                call.line,
                call.assigned_to,
                call.condition,
                call.is_await,
                tid is not None,
                cyc,
                tid,
                kids,
            )
        )
    return steps
