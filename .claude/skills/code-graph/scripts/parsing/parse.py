"""Per-file AST extraction: module name, imports, symbols, call sites, and cells."""

from __future__ import annotations

import ast
import tokenize

from core.ast_utils import decorator_name, first_paragraph, iter_compound_children, unparse
from core.model import DiscoveredFile, ImportRef, NotebookCell, Param, ParsedFile, Symbol

from parsing.parse_calls import CallCollector
from parsing.parse_nb import extract_percent_cells, parse_ipynb_source

_PARSE_ERRORS = (SyntaxError, UnicodeDecodeError, ValueError, OSError, RecursionError, TypeError)
_FnDef = ast.FunctionDef | ast.AsyncFunctionDef


def canonical_module_name(rel_posix: str) -> str:
    """Convert a root-relative POSIX path to a dotted module path."""
    stem = rel_posix.removesuffix(".py").removesuffix(".ipynb")
    parts = [s for s in stem.split("/") if s and s not in {".", ".."}]
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts) or "module"


def _extract_params(args: ast.arguments) -> list[Param]:
    pos = [*args.posonlyargs, *args.args]
    defaults: list[ast.expr | None] = [None] * (len(pos) - len(args.defaults)) + [*args.defaults]
    n_po = len(args.posonlyargs)
    params = [
        Param(a.arg, unparse(a.annotation), unparse(d), "posonly" if i < n_po else "positional")
        for i, (a, d) in enumerate(zip(pos, defaults, strict=True))
    ]
    if args.vararg:
        params.append(Param(args.vararg.arg, unparse(args.vararg.annotation), "", "vararg"))
    params.extend(
        Param(a.arg, unparse(a.annotation), unparse(d), "kwonly")
        for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True)
    )
    if args.kwarg:
        params.append(Param(args.kwarg.arg, unparse(args.kwarg.annotation), "", "kwarg"))
    return params


def _extract_imports(tree: ast.Module) -> list[ImportRef]:
    out: list[ImportRef] = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out.extend(
                ImportRef(a.name, "", a.asname or a.name.split(".")[0], has_asname=bool(a.asname))
                for a in n.names
            )
        elif isinstance(n, ast.ImportFrom):
            for a in n.names:
                star = a.name == "*"
                alias = "*" if star else (a.asname or a.name)
                out.append(ImportRef(n.module or "", a.name, alias, n.level, star, bool(a.asname)))
    return out


def _returns_self(fn: _FnDef, self_p: str) -> bool:
    """True when a method contains `return self` (annotations handled in resolve.py)."""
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
    """Collect top-level functions, class methods, and parent-scoped nested functions."""

    def __init__(self, file_path: str, module: str) -> None:
        self.file_path, self.module = file_path, module
        self.symbols: list[Symbol] = []
        self.defined_classes: dict[str, str] = {}  # "Outer.Inner" -> qualified name
        self.class_attr_types: dict[str, dict[str, ast.expr]] = {}

    def walk(
        self, stmts: list[ast.stmt], classes: list[str], scope: list[str], pid: str | None
    ) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.ClassDef):
                c_chain, s_chain = [*classes, stmt.name], [*scope, stmt.name]
                if pid is None:
                    cname = ".".join(c_chain)
                    self.defined_classes[cname] = ".".join([self.module, *s_chain])
                    attrs = {
                        s.target.id: s.annotation
                        for s in stmt.body
                        if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name)
                    }
                    if attrs:
                        self.class_attr_types[cname] = attrs
                self.walk(stmt.body, c_chain, s_chain, pid)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._add_func(stmt, classes, scope, pid)
            elif nested := list(iter_compound_children(stmt)):
                self.walk(nested, classes, scope, pid)

    def _add_func(self, fn: _FnDef, classes: list[str], scope: list[str], pid: str | None) -> None:
        is_method = bool(classes) and pid is None
        # Methods of a class defined inside a function should NOT register as nested_children of `pid`.
        effective_pid = None if (bool(classes) and pid is not None) else pid
        qual = ".".join([self.module, *scope, fn.name])
        sym_id = f"{self.file_path}:{fn.lineno}:{qual}"
        params = _extract_params(fn.args)
        decorators = [decorator_name(d) for d in fn.decorator_list]
        first = params[0].name if params and params[0].kind in {"posonly", "positional"} else ""
        self_p = (
            first
            if is_method and "staticmethod" not in decorators and first in {"self", "cls"}
            else ""
        )
        param_types = {
            a.arg: a.annotation
            for a in [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]
            if a.annotation is not None
        }
        calls = CallCollector(sym_id, self.file_path, self_p)
        calls.visit_block(fn.body)
        self.symbols.append(
            Symbol(
                id=sym_id,
                name=fn.name,
                qualname=qual,
                file=self.file_path,
                line=fn.lineno,
                end_line=fn.end_lineno or fn.lineno,
                is_method=is_method,
                class_name=".".join(classes) if is_method else "",
                params=params,
                returns=unparse(fn.returns),
                docstring=first_paragraph(ast.get_docstring(fn)),
                calls=calls.sorted_calls(),
                parent_symbol_id=effective_pid,
                self_param=self_p,
                decorators=decorators,
                returns_self=is_method and _returns_self(fn, self_p),
                var_classes=calls.var_classes,
                var_types={**param_types, **calls.var_types},
                cm_vars=calls.cm_vars,
                return_annotation=fn.returns,
                attr_types=calls.attr_types,
                attr_values=calls.attr_values,
            )
        )
        self.walk(fn.body, [], [*scope, fn.name], sym_id)


def _read_source(item: DiscoveredFile) -> tuple[str, list[NotebookCell], str] | None:
    if item.ext == ".ipynb":
        extracted = parse_ipynb_source(item.abs_path)
        return None if extracted is None else (*extracted, "ipynb")
    with tokenize.open(item.abs_path) as fh:
        source = fh.read()
    cells = extract_percent_cells(source)
    return source, cells, "percent" if cells else "python"


def parse_file(item: DiscoveredFile) -> ParsedFile | None:
    """Parse one `.py` / `.ipynb` file without executing it; None if unreadable or invalid."""
    try:
        if (read := _read_source(item)) is None:
            return None
        source, cells, kind = read
        tree = ast.parse(source, filename=item.rel_path)
    except _PARSE_ERRORS:
        return None

    module = canonical_module_name(item.rel_path)
    sc = _SymbolCollector(item.rel_path, module)
    sc.walk(tree.body, [], [], None)
    mod_calls = CallCollector(f"module:{item.rel_path}", item.rel_path)
    mod_calls.visit_block(tree.body)
    module_calls = mod_calls.sorted_calls()

    for cell in cells:
        cell.calls = [c for c in module_calls if cell.start_line <= c.line <= cell.end_line]
        cell.defined_symbol_ids = [
            s.id
            for s in sc.symbols
            if s.parent_symbol_id is None and cell.start_line <= s.line <= cell.end_line
        ]

    return ParsedFile(
        path=item.rel_path,
        module=module,
        kind=kind,
        docstring=first_paragraph(ast.get_docstring(tree)),
        explicit=item.explicit,
        imports=_extract_imports(tree),
        symbols=sc.symbols,
        module_calls=module_calls,
        cells=cells,
        tree=tree,
        defined_classes=sc.defined_classes,
        var_classes=mod_calls.var_classes,
        var_types=mod_calls.var_types,
        cm_vars=mod_calls.cm_vars,
        class_attr_types=sc.class_attr_types,
    )
