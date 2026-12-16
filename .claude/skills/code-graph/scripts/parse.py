"""Pure AST extraction for Python files and notebooks."""

from __future__ import annotations

import ast
import re
import tokenize

from model import DiscoveredFile, ImportRef, Param, ParsedFile, Symbol
from parse_calls import CallCollector, unparse_node
from parse_nb import extract_percent_cells, parse_ipynb_source

_PARSE_ERRORS = (SyntaxError, UnicodeDecodeError, ValueError, OSError, RecursionError, TypeError)


def canonical_module_name(rel_posix: str) -> str:
    """Convert root-relative POSIX path to canonical Python module path."""
    p = (
        rel_posix[:-3]
        if rel_posix.endswith(".py")
        else (rel_posix[:-6] if rel_posix.endswith(".ipynb") else rel_posix)
    )
    parts = [s for s in p.split("/") if s and s not in {".", ".."}]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else "module"


def first_paragraph(doc: str | None) -> str:
    """Return the collapsed first paragraph of an AST docstring."""
    if not doc:
        return ""
    for block in re.split(r"\n\s*\n", doc.strip()):
        if cleaned := " ".join(block.split()):
            return cleaned
    return ""


def _extract_params(args: ast.arguments) -> tuple[list[Param], str]:
    pos = [*args.posonlyargs, *args.args]
    defs: list[ast.expr | None] = [None] * (len(pos) - len(args.defaults)) + list(args.defaults)
    n_po = len(args.posonlyargs)
    params = [
        Param(
            a.arg,
            unparse_node(a.annotation),
            unparse_node(d),
            "posonly" if i < n_po else "positional",
        )
        for i, (a, d) in enumerate(zip(pos, defs, strict=True))
    ]
    if args.vararg:
        params.append(Param(args.vararg.arg, unparse_node(args.vararg.annotation), "", "vararg"))
    params.extend(
        Param(a.arg, unparse_node(a.annotation), unparse_node(d), "kwonly")
        for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True)
    )
    if args.kwarg:
        params.append(Param(args.kwarg.arg, unparse_node(args.kwarg.annotation), "", "kwarg"))
    return params, (pos[0].arg if pos else "")


def _extract_imports(tree: ast.Module) -> list[ImportRef]:
    out: list[ImportRef] = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                out.append(
                    ImportRef(
                        a.name, "", a.asname or a.name.split(".")[0], 0, False, bool(a.asname)
                    )
                )
        elif isinstance(n, ast.ImportFrom):
            mod = n.module or ""
            for a in n.names:
                star = a.name == "*"
                alias = "*" if star else (a.asname or a.name)
                out.append(ImportRef(mod, a.name, alias, n.level, star, bool(a.asname)))
    return out


_FnDef = ast.FunctionDef | ast.AsyncFunctionDef


def _checks_returns_self(fn: _FnDef, cls_leaf: str, self_p: str) -> bool:
    ret_txt = unparse_node(fn.returns).strip("'\"")
    if ret_txt in {"Self", cls_leaf} or ret_txt.endswith(".Self"):
        return True
    if self_p != "self":
        return False
    stack: list[ast.AST] = list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if (
            isinstance(node, ast.Return)
            and isinstance(node.value, ast.Name)
            and node.value.id == self_p
        ):
            return True
        stack.extend(ast.iter_child_nodes(node))
    return False


def _child_stmts(stmt: ast.stmt) -> list[ast.stmt]:
    out: list[ast.stmt] = []
    for ch in ast.iter_child_nodes(stmt):
        if isinstance(ch, ast.stmt):
            out.append(ch)
        elif isinstance(ch, (ast.excepthandler, ast.match_case)):
            out.extend(ch.body)
    return out


class _SymbolCollector:
    """Collect top-level, class-method, and parent-scoped nested symbols."""

    def __init__(self, file_path: str, module: str) -> None:
        self.file_path, self.module = file_path, module
        self.symbols: list[Symbol] = []
        self.dec_map: dict[str, list[ast.expr]] = {}
        self.defined_classes: dict[str, str] = {}

    def walk(
        self, stmts: list[ast.stmt], cls_ch: list[str], scp: list[str], pid: str | None
    ) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.ClassDef):
                c_ch, s_ch = [*cls_ch, stmt.name], [*scp, stmt.name]
                if pid is None:
                    self.defined_classes[".".join(c_ch)] = ".".join([self.module, *s_ch])
                self.walk(stmt.body, c_ch, s_ch, pid)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._add_func(stmt, cls_ch, scp, pid)
            elif nested := _child_stmts(stmt):
                self.walk(nested, cls_ch, scp, pid)

    def _add_func(self, stmt: _FnDef, cls_ch: list[str], scp: list[str], pid: str | None) -> None:
        is_method = bool(cls_ch) and pid is None
        cls_name = ".".join(cls_ch) if is_method else ""
        qual = ".".join([self.module, *scp, stmt.name])
        sym_id = f"{self.file_path}:{stmt.lineno}:{qual}"
        params, first_p = _extract_params(stmt.args)
        self_p = first_p if is_method and first_p in {"self", "cls"} else ""
        col = CallCollector(sym_id, self.file_path)
        col.visit_block(stmt.body)
        sym = Symbol(
            sym_id,
            stmt.name,
            qual,
            self.file_path,
            stmt.lineno,
            stmt.end_lineno or stmt.lineno,
            is_method,
            cls_name,
            params,
            unparse_node(stmt.returns),
            first_paragraph(ast.get_docstring(stmt)),
            col.sorted_calls(),
        )
        sym.self_param, sym.parent_symbol_id = self_p, pid
        sym.decorators = [unparse_node(d) for d in stmt.decorator_list]
        sym.returns_self = is_method and _checks_returns_self(stmt, cls_ch[-1], self_p)
        sym.local_var_classes = col.var_classes
        self.symbols.append(sym)
        self.dec_map[sym_id] = list(stmt.decorator_list)
        self.walk(stmt.body, [], [*scp, stmt.name], sym_id)


def parse_file(discovered: DiscoveredFile) -> ParsedFile | None:
    """Parse one `.py` or `.ipynb` file safely; return None if unreadable or invalid."""
    try:
        if discovered.ext == ".ipynb":
            extracted = parse_ipynb_source(discovered.abs_path)
            if extracted is None:
                return None
            source, cells, kind = extracted[0], extracted[1], "ipynb"
        else:
            with tokenize.open(discovered.abs_path) as fh:
                source = fh.read()
            cells = extract_percent_cells(source)
            kind = "percent" if cells else "python"
        tree = ast.parse(source, filename=discovered.rel_path)
    except _PARSE_ERRORS:
        return None

    module = canonical_module_name(discovered.rel_path)
    sc = _SymbolCollector(discovered.rel_path, module)
    sc.walk(tree.body, [], [], None)
    mod_col = CallCollector(f"module:{discovered.rel_path}", discovered.rel_path)
    mod_col.visit_block(tree.body)
    module_calls = mod_col.sorted_calls()

    for cell in cells:
        cell.calls = [c for c in module_calls if cell.start_line <= c.line <= cell.end_line]
        cell.defined_symbol_ids = [
            s.id
            for s in sc.symbols
            if s.parent_symbol_id is None and cell.start_line <= s.line <= cell.end_line
        ]

    return ParsedFile(
        discovered.rel_path,
        discovered.abs_path,
        module,
        kind,
        first_paragraph(ast.get_docstring(tree)),
        discovered.explicit,
        _extract_imports(tree),
        sc.symbols,
        module_calls,
        cells,
        tree,
        sc.dec_map,
        sc.defined_classes,
        mod_col.var_classes,
    )
