"""Pure AST extraction for Python files and notebooks."""

from __future__ import annotations

import ast
import json
import re
import tokenize

from model import CallRef, DiscoveredFile, ImportRef, Param, ParsedFile, Symbol
from parse_nb import extract_percent_cells, parse_ipynb_source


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
        cleaned = " ".join(block.split())
        if cleaned:
            return cleaned
    return ""


def unparse_node(node: ast.AST | None) -> str:
    """Safely unparse an AST node to source text."""
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def _extract_params(args: ast.arguments) -> tuple[list[Param], str]:
    pos = [*args.posonlyargs, *args.args]
    defs: list[ast.expr | None] = [None] * (len(pos) - len(args.defaults)) + list(args.defaults)
    n_posonly = len(args.posonlyargs)
    params = [
        Param(
            a.arg,
            unparse_node(a.annotation),
            unparse_node(d),
            "posonly" if i < n_posonly else "positional",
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


def format_call_args(call: ast.Call) -> str:
    """Format positional and keyword arguments of an AST Call."""
    a = [unparse_node(x) for x in call.args]
    k = [
        f"**{unparse_node(kw.value)}" if kw.arg is None else f"{kw.arg}={unparse_node(kw.value)}"
        for kw in call.keywords
    ]
    return ", ".join(a + k)


class _CallCollector:
    """Collect direct calls inside one body without crossing nested function boundaries."""

    def __init__(self, owner_id: str, file_path: str) -> None:
        self.owner_id, self.file_path = owner_id, file_path
        self.records: list[tuple[int, int, int, CallRef]] = []
        self._preorder = 0
        self._seen: set[int] = set()

    def visit_block(self, stmts: list[ast.stmt], cond: str = "") -> None:
        for stmt in stmts:
            self._visit_stmt(stmt, cond)

    def _visit_if(self, stmt: ast.If, outer_cond: str) -> None:
        self._visit_expr(stmt.test, outer_cond, "")
        ct = unparse_node(stmt.test)
        self.visit_block(stmt.body, ct)
        if len(stmt.orelse) == 1 and isinstance(stmt.orelse[0], ast.If):
            self._visit_if(stmt.orelse[0], outer_cond)
        elif stmt.orelse:
            self.visit_block(stmt.orelse, f"not ({ct})" if ct else outer_cond)

    def _visit_stmt(self, stmt: ast.stmt, cond: str) -> None:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for e in [*stmt.decorator_list, *stmt.args.defaults, *stmt.args.kw_defaults]:
                if e is not None:
                    self._visit_expr(e, cond, "")
        elif isinstance(stmt, ast.ClassDef):
            for e in [*stmt.decorator_list, *stmt.bases, *(kw.value for kw in stmt.keywords)]:
                self._visit_expr(e, cond, "")
            self.visit_block(stmt.body, cond)
        elif isinstance(stmt, ast.If):
            self._visit_if(stmt, cond)
        elif isinstance(stmt, ast.Assign):
            self._visit_expr(stmt.value, cond, ", ".join(unparse_node(t) for t in stmt.targets))
            for t in stmt.targets:
                self._visit_expr(t, cond, "")
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            self._visit_expr(stmt.value, cond, unparse_node(stmt.target))
        else:
            self._visit_compound(stmt, cond)

    def _visit_compound(self, stmt: ast.stmt, cond: str) -> None:
        for ch in ast.iter_child_nodes(stmt):
            if isinstance(ch, ast.expr):
                self._visit_expr(ch, cond, "")
            elif isinstance(ch, ast.stmt):
                self._visit_stmt(ch, cond)
            elif isinstance(ch, (ast.excepthandler, ast.match_case)):
                if (g := getattr(ch, "type", getattr(ch, "guard", None))) is not None:
                    self._visit_expr(g, cond, "")
                self.visit_block(ch.body, cond)
            elif isinstance(ch, ast.withitem):
                self._visit_expr(ch.context_expr, cond, "")

    def _visit_expr(self, node: ast.AST, cond: str, assigned_to: str) -> None:
        if isinstance(node, ast.Lambda):
            for d in node.args.defaults + node.args.kw_defaults:
                if d is not None:
                    self._visit_expr(d, cond, "")
            return
        if isinstance(node, ast.Await) and isinstance(node.value, ast.Call):
            self._record_call(node.value, cond, assigned_to, is_await=True)
            return
        if isinstance(node, ast.Call):
            self._record_call(node, cond, assigned_to, is_await=False)
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.expr, ast.comprehension)):
                self._visit_expr(child, cond, "")

    def _record_call(self, call: ast.Call, cond: str, assigned_to: str, *, is_await: bool) -> None:
        if id(call) not in self._seen:
            self._seen.add(id(call))
            self._preorder += 1
            ref = CallRef(
                unparse_node(call.func),
                format_call_args(call),
                call.lineno,
                call.col_offset,
                self.owner_id,
                self.file_path,
                assigned_to,
                cond,
                is_await,
            )
            self.records.append((call.lineno, call.col_offset, self._preorder, ref))
        for expr in [call.func, *call.args, *(kw.value for kw in call.keywords)]:
            self._visit_expr(expr, cond, "")

    def sorted_calls(self) -> list[CallRef]:
        seen: set[tuple[str, str, int, int]] = set()
        out: list[CallRef] = []
        for _, _, _, ref in sorted(self.records, key=lambda x: (x[0], x[1], x[2])):
            if (key := (ref.owner_id, ref.file, ref.line, ref.col)) not in seen:
                seen.add(key)
                out.append(ref)
        return out


def _extract_imports(tree: ast.Module) -> list[ImportRef]:
    imports: list[ImportRef] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imports.append(ImportRef(a.name, "", a.asname or a.name.split(".")[0], 0))
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for a in node.names:
                star = a.name == "*"
                imports.append(
                    ImportRef(mod, a.name, "*" if star else (a.asname or a.name), node.level, star)
                )
    return imports


def _collect_symbols(
    stmts: list[ast.stmt],
    file_path: str,
    module_name: str,
    class_chain: list[str],
    symbols: list[Symbol],
    dec_map: dict[str, list[ast.expr]],
) -> None:
    for stmt in stmts:
        if isinstance(stmt, ast.ClassDef):
            _collect_symbols(
                stmt.body, file_path, module_name, [*class_chain, stmt.name], symbols, dec_map
            )
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            is_method = bool(class_chain)
            cls_name = ".".join(class_chain)
            qual = ".".join([module_name, *class_chain, stmt.name])
            sym_id = f"{file_path}:{stmt.lineno}:{qual}"
            params, first_param = _extract_params(stmt.args)
            self_p = first_param if is_method and first_param in {"self", "cls"} else ""
            col = _CallCollector(sym_id, file_path)
            col.visit_block(stmt.body)
            sym = Symbol(
                sym_id,
                stmt.name,
                qual,
                file_path,
                stmt.lineno,
                stmt.end_lineno or stmt.lineno,
                is_method,
                cls_name,
                params,
                unparse_node(stmt.returns),
                first_paragraph(ast.get_docstring(stmt)),
                col.sorted_calls(),
            )
            sym.self_param = self_p
            sym.decorators = [unparse_node(d) for d in stmt.decorator_list]
            symbols.append(sym)
            dec_map[sym_id] = list(stmt.decorator_list)


_PARSE_ERRORS = (
    SyntaxError,
    UnicodeDecodeError,
    ValueError,
    OSError,
    RecursionError,
    json.JSONDecodeError,
    TypeError,
)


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
    symbols: list[Symbol] = []
    dec_map: dict[str, list[ast.expr]] = {}
    _collect_symbols(tree.body, discovered.rel_path, module, [], symbols, dec_map)
    mod_col = _CallCollector(f"module:{discovered.rel_path}", discovered.rel_path)
    mod_col.visit_block(tree.body)
    module_calls = mod_col.sorted_calls()

    for cell in cells:
        cell.calls = [c for c in module_calls if cell.start_line <= c.line <= cell.end_line]
        cell.defined_symbol_ids = [
            s.id for s in symbols if cell.start_line <= s.line <= cell.end_line
        ]

    doc = first_paragraph(ast.get_docstring(tree))
    imps = _extract_imports(tree)
    return ParsedFile(
        discovered.rel_path,
        discovered.abs_path,
        module,
        kind,
        doc,
        discovered.explicit,
        imps,
        symbols,
        module_calls,
        cells,
        tree,
        dec_map,
    )
