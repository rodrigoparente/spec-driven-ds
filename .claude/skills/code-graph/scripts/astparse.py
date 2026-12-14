"""Pure Python AST discovery and per-file extraction for code-graph.

No cross-file resolution, no graph derivation, no HTML. Extracts files,
imports, functions/methods with full signatures, call sites (including
call-site argument expressions and parallel dispatch patterns), Jupytext
notebook sections, `__main__`/CLI/API entrypoints, and literal file I/O.
"""

from __future__ import annotations

import ast
import io
import posixpath
import re
import tokenize
from dataclasses import dataclass, field
from pathlib import Path

EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        ".agents",
        ".claude",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "node_modules",
        "build",
        "dist",
        ".ipynb_checkpoints",
        "data",
        "models",
        "docs",
        "logs",
        "outputs",
        "artifacts",
        "checkpoints",
        "mlruns",
        "wandb",
        "htmlcov",
        "site-packages",
        ".tox",
        ".nox",
        ".eggs",
    }
)

READ_METHODS = frozenset(
    {
        "read_csv",
        "read_parquet",
        "read_json",
        "read_excel",
        "read_feather",
        "read_pickle",
        "read_sql",
        "read_table",
    }
)
PATH_READ_METHODS = frozenset({"read_text", "read_bytes"})
WRITE_METHODS = frozenset(
    {
        "to_csv",
        "to_parquet",
        "to_json",
        "to_excel",
        "to_feather",
        "to_pickle",
        "savefig",
    }
)
PATH_WRITE_METHODS = frozenset({"write_text", "write_bytes"})

LOAD_RECEIVERS = frozenset({"joblib", "torch", "pickle", "np", "numpy", "json", "yaml"})
LOAD_FUNCS = frozenset({"load", "safe_load"})
SAVE_SECOND_ARG_FUNCS = frozenset({"dump", "save"})  # (obj, path) for joblib/torch/pickle/json
SAVE_FIRST_ARG_FUNCS = frozenset({"savez", "savez_compressed"})  # np.savez(path, ...)

_HTTP_DECORATORS = frozenset(
    {"get", "post", "put", "delete", "patch", "options", "head", "websocket"}
)
_ROUTE_DECORATORS = frozenset({"route", "api_route"})
_CLI_DECORATORS = frozenset({"command", "callback"})
_LIFECYCLE_DECORATORS = frozenset({"on_event"})
_JOIN_PATH_FUNCS = frozenset(
    {("Path",), ("pathlib", "Path"), ("os", "fspath"), ("os", "path", "join")}
)
POOL_CONSTRUCTORS = frozenset({"ThreadPoolExecutor", "ProcessPoolExecutor", "Pool"})
PARALLEL_SUBMIT_METHODS = frozenset({"submit", "starmap", "apply_async"})
MAX_ARG_CHARS = 240
_CELL_RE = re.compile(r"^# %%")


@dataclass(frozen=True)
class ParamInfo:
    """One formal parameter on a function or method."""

    name: str
    kind: str
    annotation: str = ""
    default: str = ""


@dataclass(frozen=True)
class CallSite:
    """One static call site extracted from a function or entrypoint body."""

    callee_expr: str
    base_name: str
    attr_chain: tuple[str, ...]
    args_text: str
    arg_names: tuple[str, ...]
    line: int
    section: str = ""
    parallel: bool = False
    parallel_kind: str = ""
    is_dynamic: bool = False
    dynamic_reason: str = ""


@dataclass(frozen=True)
class ArtifactRef:
    """One statically visible file read or write."""

    path: str
    mode: str  # "read" | "write"
    via: str
    line: int
    section: str = ""


@dataclass
class FuncDef:
    """A top-level function or class method."""

    qualname: str
    name: str
    class_name: str | None
    params: list[ParamInfo]
    return_type: str
    signature: str
    docstring: str
    line: int
    end_line: int
    section: str
    decorators: list[str]
    is_async: bool
    is_cli_or_api: bool
    trigger: str = ""
    route_label: str = ""
    calls: list[CallSite] = field(default_factory=list)
    artifacts: list[ArtifactRef] = field(default_factory=list)
    var_classes: dict[str, str] = field(default_factory=dict)
    body_stmts: list[ast.stmt] = field(default_factory=list)


@dataclass
class EntrypointBlock:
    """A Jupytext notebook top-level flow or `if __name__ == '__main__':` block."""

    kind: str  # "notebook" | "main"
    name: str
    line: int
    end_line: int
    section: str
    calls: list[CallSite] = field(default_factory=list)
    artifacts: list[ArtifactRef] = field(default_factory=list)
    var_classes: dict[str, str] = field(default_factory=dict)
    body_stmts: list[ast.stmt] = field(default_factory=list)


@dataclass
class FileInfo:
    """Extracted AST representation of one `.py` file."""

    path: Path
    rel_path: str
    module: str
    short_module: str
    is_notebook: bool
    docstring: str = ""
    imports: dict[str, str] = field(default_factory=dict)
    module_imports: set[str] = field(default_factory=set)
    all_imports: set[str] = field(default_factory=set)
    constants: dict[str, str] = field(default_factory=dict)
    functions: list[FuncDef] = field(default_factory=list)
    entrypoints: list[EntrypointBlock] = field(default_factory=list)
    script_candidate: EntrypointBlock | None = None
    sections: dict[int, str] = field(default_factory=dict)
    parse_error: str | None = None


def _is_test_path(path: Path, root: Path) -> bool:
    """Return True if `path` looks like a test file or lives under `tests/`."""
    try:
        rel_parts = path.relative_to(root).parts
    except ValueError:
        rel_parts = path.parts
    if any(p in {"tests", "test"} for p in rel_parts[:-1]):
        return True
    name = path.name
    return name.startswith("test_") or name.endswith("_test.py")


def _walk_py_files(directory: Path, root: Path, include_tests: bool) -> list[Path]:
    """Recursively collect `.py` files under `directory`, skipping excluded dirs and symlinks."""
    found: list[Path] = []
    if not directory.is_dir() or directory.is_symlink():
        return found
    for item in sorted(directory.iterdir()):
        if item.is_symlink() or item.name.startswith(".") or item.name in EXCLUDED_DIRS:
            continue
        if item.is_dir():
            if not include_tests and item.name in {"tests", "test"}:
                continue
            found.extend(_walk_py_files(item, root, include_tests))
        elif (
            item.is_file()
            and item.suffix == ".py"
            and (include_tests or not _is_test_path(item, root))
        ):
            found.append(item)
    return found


def _discover_default(resolved_root: Path, include_tests: bool) -> tuple[list[Path], list[str]]:
    files: set[Path] = set()
    labels: list[str] = []
    code_defaults = [resolved_root / "src", resolved_root / "notebooks" / "py"]
    existing_code = [d for d in code_defaults if d.is_dir() and not d.is_symlink()]
    if existing_code:
        targets = list(existing_code)
        tests_dir = resolved_root / "tests"
        if include_tests and tests_dir.is_dir() and not tests_dir.is_symlink():
            targets.append(tests_dir)
        for d in targets:
            labels.append(d.relative_to(resolved_root).as_posix() + "/")
            files.update(_walk_py_files(d, resolved_root, include_tests))
        return sorted(files), labels

    for item in sorted(resolved_root.glob("*.py")):
        if not item.is_symlink() and (include_tests or not _is_test_path(item, resolved_root)):
            files.add(item)
    labels.append("*.py")
    tests_dir = resolved_root / "tests"
    if include_tests and tests_dir.is_dir() and not tests_dir.is_symlink():
        labels.append("tests/")
        files.update(_walk_py_files(tests_dir, resolved_root, True))
    return sorted(files), labels


def discover_files(
    paths: list[str], root: Path, include_tests: bool = False
) -> tuple[list[Path], list[str]]:
    """Discover `.py` files to graph, defaulting to `src/` and `notebooks/py/`."""
    resolved_root = root.resolve()
    if not paths:
        return _discover_default(resolved_root, include_tests)

    files: set[Path] = set()
    labels: list[str] = []
    for raw in paths:
        candidate = Path(raw)
        raw_target = (resolved_root / candidate) if not candidate.is_absolute() else candidate
        if raw_target.is_symlink():
            continue
        target = raw_target.resolve()
        if target.is_file() and target.suffix == ".py":
            files.add(target)
            labels.append(_rel_label(target, resolved_root))
        elif target.is_dir():
            labels.append(_rel_label(target, resolved_root) + "/")
            dir_tests = (
                include_tests
                or target.name in {"tests", "test"}
                or _is_test_path(target, resolved_root)
            )
            files.update(_walk_py_files(target, resolved_root, dir_tests))

    return sorted(files), sorted(set(labels))


def _rel_label(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _blank_multiline_strings(text: str) -> list[str]:
    """Blank interior lines of multiline strings so `# %%` inside strings is ignored."""
    lines = text.splitlines()
    try:
        interior: set[int] = set()
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.STRING and tok.end[0] > tok.start[0]:
                interior.update(range(tok.start[0] + 1, tok.end[0] + 1))
    except tokenize.TokenError:
        return lines
    if not interior:
        return lines
    return ["" if idx in interior else line for idx, line in enumerate(lines, 1)]


def _extract_md_heading(lines: list[str], start_idx: int) -> str:
    """Return the first markdown heading or non-empty text inside a `# %% [markdown]` cell."""
    fallback = ""
    for line in lines[start_idx:]:
        if _CELL_RE.match(line):
            break
        stripped = line.strip()
        if not stripped.startswith("#"):
            if stripped:
                break
            continue
        content = stripped.lstrip("#").strip()
        if not content:
            continue
        if stripped.startswith("# #") or content.startswith("#"):
            return content.lstrip("#").strip()
        if not fallback:
            fallback = content
    return fallback


def extract_notebook_sections(text: str, rel_path: str) -> tuple[bool, dict[int, str], list[str]]:
    """Detect Jupytext notebook cells and map 1-based line numbers to section headings."""
    cleaned = _blank_multiline_strings(text)
    has_cells = any(_CELL_RE.match(line) for line in cleaned)
    is_notebook = rel_path.startswith("notebooks/py/") or has_cells
    if not has_cells:
        return is_notebook, {}, []

    sections_by_line: dict[int, str] = {}
    ordered_sections: list[str] = []
    current = ""

    for idx, line in enumerate(cleaned, 1):
        if _CELL_RE.match(line):
            header = line[4:].strip()
            if "[markdown]" in header:
                heading = _extract_md_heading(cleaned, idx)
                if heading:
                    current = heading
            elif header and not header.startswith("["):
                current = header
            if current and (not ordered_sections or ordered_sections[-1] != current):
                ordered_sections.append(current)
        if current:
            sections_by_line[idx] = current

    return is_notebook, sections_by_line, ordered_sections


def _module_names(rel_path: str) -> tuple[str, str]:
    """Derive `(module, short_module)` from a relative POSIX `.py` path."""
    stem = rel_path[:-3] if rel_path.endswith(".py") else rel_path
    parts = [p for p in stem.split("/") if p]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    module = ".".join(parts)
    short = module[4:] if module.startswith("src.") else module
    return module, short


def _resolve_relative_module(module: str, is_init: bool, level: int, target: str | None) -> str:
    """Resolve `from .foo import bar` relative to the current file's module."""
    parts = module.split(".") if module else []
    pkg_parts = parts if is_init else parts[:-1]
    up = max(0, level - 1)
    base = pkg_parts[: len(pkg_parts) - up] if up <= len(pkg_parts) else []
    if target:
        base.extend(target.split("."))
    return ".".join(base)


def _extract_imports(
    tree: ast.Module, module: str, is_init: bool
) -> tuple[dict[str, str], set[str]]:
    """Collect `{local_alias: dotted_target}` and imported module roots."""
    imports: dict[str, str] = {}
    mod_roots: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                mod_roots.add(alias.name)
                if alias.asname:
                    imports[alias.asname] = alias.name
                elif "." not in alias.name:
                    imports[alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom):
            base = (
                _resolve_relative_module(module, is_init, node.level, node.module)
                if node.level > 0
                else (node.module or "")
            )
            if base:
                mod_roots.add(base)
            for alias in node.names:
                if alias.name == "*":
                    continue
                key = alias.asname or alias.name
                full = f"{base}.{alias.name}" if base else alias.name
                imports[key] = full
    return imports, mod_roots


def _collect_all_import_roots(tree: ast.Module) -> set[str]:
    """Collect unique top-level package names for all non-relative imports in `tree`."""
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root:
                    roots.add(root)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            root = node.module.split(".")[0]
            if root:
                roots.add(root)
    return roots


def _eval_path_expr(node: ast.AST, constants: dict[str, str]) -> str | None:
    """Resolve literal strings, `Path(...)`, `a / b`, and known constants into a path string."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _eval_path_expr(node.left, constants)
        right = _eval_path_expr(node.right, constants)
        if left is not None and right is not None:
            return f"{left.rstrip('/')}/{right.lstrip('/')}"
    if isinstance(node, ast.Call):
        name = _attr_chain(node.func)
        if name in _JOIN_PATH_FUNCS and node.args:
            parts = [_eval_path_expr(a, constants) for a in node.args]
            if all(p is not None for p in parts):
                str_parts = [p for p in parts if p]
                return posixpath.join(*str_parts) if str_parts else ""
    return None


def _extract_constants(tree: ast.Module) -> dict[str, str]:
    """Extract module-level literal string / `Path(...)` assignments."""
    constants: dict[str, str] = {}
    for stmt in tree.body:
        target: ast.AST | None = None
        value: ast.AST | None = None
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target, value = stmt.targets[0], stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            target, value = stmt.target, stmt.value
        if isinstance(target, ast.Name) and value is not None:
            resolved = _eval_path_expr(value, constants)
            if resolved is not None:
                constants[target.id] = resolved
    return constants


def _attr_chain(node: ast.AST) -> tuple[str, ...]:
    """Return dotted attribute tuple when `node` is a plain `Name` or `Attribute` chain."""
    parts: list[str] = []
    cur: ast.AST | None = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return tuple(reversed(parts))
    return ()


def _safe_unparse(node: ast.AST | None) -> str:
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def _truncate_args(inner: str) -> str:
    if len(inner) <= MAX_ARG_CHARS:
        return f"({inner})"
    return f"({inner[: MAX_ARG_CHARS - 1]}…)"


def _format_arg_list(args: list[ast.expr], keywords: list[ast.keyword]) -> str:
    parts = [_safe_unparse(a) for a in args]
    for kw in keywords:
        val = _safe_unparse(kw.value)
        parts.append(f"{kw.arg}={val}" if kw.arg else f"**{val}")
    return _truncate_args(", ".join(p for p in parts if p))


def _collect_load_names(nodes: list[ast.AST]) -> tuple[str, ...]:
    """Return sorted unique loaded `Name` identifiers referenced across `nodes`."""
    names: set[str] = set()
    for root in nodes:
        for sub in ast.walk(root):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                names.add(sub.id)
    return tuple(sorted(names))


def _extract_params(args: ast.arguments) -> tuple[list[ParamInfo], str]:
    """Convert `ast.arguments` into structured `ParamInfo` list + compact text."""
    params: list[ParamInfo] = []
    text_parts: list[str] = []
    positional = list(args.posonlyargs) + list(args.args)
    pad = len(positional) - len(args.defaults)
    for idx, arg in enumerate(positional):
        default = _safe_unparse(args.defaults[idx - pad]) if idx >= pad else ""
        ann = _safe_unparse(arg.annotation)
        params.append(ParamInfo(arg.arg, "positional", ann, default))
        text_parts.append(_fmt_param(arg.arg, ann, default))
        if args.posonlyargs and idx == len(args.posonlyargs) - 1:
            text_parts.append("/")
    if args.vararg:
        ann = _safe_unparse(args.vararg.annotation)
        params.append(ParamInfo(args.vararg.arg, "vararg", ann, ""))
        text_parts.append(_fmt_param(f"*{args.vararg.arg}", ann, ""))
    elif args.kwonlyargs:
        text_parts.append("*")
    for arg, dflt in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        default = _safe_unparse(dflt)
        ann = _safe_unparse(arg.annotation)
        params.append(ParamInfo(arg.arg, "kwonly", ann, default))
        text_parts.append(_fmt_param(arg.arg, ann, default))
    if args.kwarg:
        ann = _safe_unparse(args.kwarg.annotation)
        params.append(ParamInfo(args.kwarg.arg, "kwarg", ann, ""))
        text_parts.append(_fmt_param(f"**{args.kwarg.arg}", ann, ""))
    return params, ", ".join(text_parts)


def _fmt_param(name: str, ann: str, default: str) -> str:
    piece = f"{name}: {ann}" if ann else name
    return f"{piece}={default}" if default else piece


def _is_main_guard(node: ast.stmt) -> bool:
    """Return True when `node` is `if __name__ == '__main__':`."""
    if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
        return False
    test = node.test
    if len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq) or len(test.comparators) != 1:
        return False
    left, right = test.left, test.comparators[0]
    pairs = [(left, right), (right, left)]
    return any(
        isinstance(a, ast.Name)
        and a.id == "__name__"
        and isinstance(b, ast.Constant)
        and b.value == "__main__"
        for a, b in pairs
    )


def _kw_arg(call: ast.Call, name: str) -> ast.expr | None:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return None


def _is_write_open_mode(call: ast.Call) -> str:
    mode_expr = call.args[1] if len(call.args) >= 2 else _kw_arg(call, "mode")
    if (
        isinstance(mode_expr, ast.Constant)
        and isinstance(mode_expr.value, str)
        and any(ch in mode_expr.value for ch in ("w", "a", "x", "+"))
    ):
        return "write"
    return "read"


def _receiver_artifact_path(
    chain: tuple[str, ...], method: str, call: ast.Call
) -> tuple[ast.expr | None, str]:
    if method in LOAD_FUNCS and call.args:
        return call.args[0], "read"
    if chain[-2] in {"np", "numpy"} and method == "save" and call.args:
        return call.args[0], "write"
    if method in SAVE_SECOND_ARG_FUNCS and len(call.args) >= 2:
        return call.args[1], "write"
    if method in SAVE_FIRST_ARG_FUNCS and call.args:
        return call.args[0], "write"
    return None, ""


def _detect_artifact(call: ast.Call, constants: dict[str, str], section: str) -> ArtifactRef | None:
    """Extract literal read/write file I/O from `call`, if present."""
    chain = _attr_chain(call.func)
    if not chain:
        return None
    method = chain[-1]
    mode = ""
    path_expr: ast.expr | None = None

    if len(chain) == 1 and method == "open" and call.args:
        path_expr = call.args[0]
        mode = _is_write_open_mode(call)
    elif method in READ_METHODS and (call.args or _kw_arg(call, "filepath_or_buffer")):
        path_expr = call.args[0] if call.args else _kw_arg(call, "filepath_or_buffer")
        mode = "read"
    elif method in WRITE_METHODS and call.args:
        path_expr = call.args[0]
        mode = "write"
    elif method in PATH_READ_METHODS | PATH_WRITE_METHODS and isinstance(call.func, ast.Attribute):
        path_expr = call.func.value
        mode = "read" if method in PATH_READ_METHODS else "write"
    elif len(chain) >= 2 and chain[-2] in LOAD_RECEIVERS:
        path_expr, mode = _receiver_artifact_path(chain, method, call)

    if path_expr is None or not mode:
        return None
    resolved = _eval_path_expr(path_expr, constants)
    if not resolved or not _looks_like_path(resolved):
        return None
    return ArtifactRef(
        path=resolved.replace("\\", "/"),
        mode=mode,
        via=".".join(chain),
        line=call.lineno,
        section=section,
    )


def _looks_like_path(text: str) -> bool:
    return "/" in text or "\\" in text or "." in Path(text).name


def _extract_delayed_calls(
    node: ast.Call,
) -> list[tuple[ast.expr, list[ast.expr], list[ast.keyword], int]]:
    """Extract `(fn_expr, args, keywords, line)` items from `Parallel(...)(...)`."""
    results: list[tuple[ast.expr, list[ast.expr], list[ast.keyword], int]] = []
    for arg in node.args:
        for sub in ast.walk(arg):
            if (
                isinstance(sub, ast.Call)
                and isinstance(sub.func, ast.Call)
                and _attr_chain(sub.func.func)[-1:] == ("delayed",)
                and sub.func.args
            ):
                results.append((sub.func.args[0], sub.args, sub.keywords, sub.lineno))
    return results


def _collect_gather_calls(node: ast.Call) -> list[ast.Call]:
    """Extract inner `Call` nodes inside `asyncio.gather(...)` / `create_task(...)`."""
    found: list[ast.Call] = []
    for arg in node.args:
        target = arg.value if isinstance(arg, ast.Starred) else arg
        if isinstance(target, ast.Call):
            found.append(target)
        elif isinstance(target, (ast.GeneratorExp, ast.ListComp)) and isinstance(
            target.elt, ast.Call
        ):
            found.append(target.elt)
    return found


def _root_call_chain(expr: ast.AST) -> tuple[str, ...]:
    """Return constructor/callee chain for a direct or chained call expression."""
    cur: ast.AST = expr
    while isinstance(cur, ast.Call):
        chain = _attr_chain(cur.func)
        if chain:
            return chain
        if isinstance(cur.func, ast.Attribute) and isinstance(cur.func.value, ast.Call):
            cur = cur.func.value
            continue
        return ()
    return ()


def _is_pool_receiver(name: str, pool_vars: dict[str, str]) -> bool:
    low = name.lower()
    return name in pool_vars or "pool" in low or "executor" in low


def _param_var_classes(args: ast.arguments) -> dict[str, str]:
    classes: dict[str, str] = {}
    all_args = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    if args.vararg:
        all_args.append(args.vararg)
    if args.kwarg:
        all_args.append(args.kwarg)
    for arg in all_args:
        if arg.annotation is not None:
            chain = _attr_chain(arg.annotation)
            if chain:
                classes[arg.arg] = ".".join(chain)
    return classes


class _BodyScanner(ast.NodeVisitor):
    """Scan statements in a single scope without entering nested `def` / `class`."""

    def __init__(
        self,
        constants: dict[str, str],
        sections: dict[int, str],
        initial_var_classes: dict[str, str] | None = None,
    ) -> None:
        self.constants = dict(constants)
        self.sections = sections
        self.calls: list[CallSite] = []
        self.artifacts: list[ArtifactRef] = []
        self.var_classes: dict[str, str] = dict(initial_var_classes or {})
        self.pool_vars: dict[str, str] = {}
        self._skip_calls: set[int] = set()
        self._parallel_tags: dict[int, str] = {}

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        return None

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        return None

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        return None

    def _section(self, line: int) -> str:
        return self.sections.get(line, "")

    def _record_binding(self, target: ast.AST, value: ast.AST | None, ann: ast.AST | None) -> None:
        if not isinstance(target, ast.Name):
            return
        if value is not None:
            path_val = _eval_path_expr(value, self.constants)
            if path_val is not None:
                self.constants[target.id] = path_val
            if isinstance(value, ast.Call):
                chain = _root_call_chain(value)
                if chain:
                    joined = ".".join(chain)
                    self.var_classes[target.id] = joined
                    if chain[-1] in POOL_CONSTRUCTORS:
                        self.pool_vars[target.id] = chain[-1]
        if ann is not None and target.id not in self.var_classes:
            chain = _attr_chain(ann)
            if chain:
                self.var_classes[target.id] = ".".join(chain)

    def visit_Assign(self, node: ast.Assign) -> None:
        if len(node.targets) == 1:
            self._record_binding(node.targets[0], node.value, None)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._record_binding(node.target, node.value, node.annotation)
        self.generic_visit(node)

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            if item.optional_vars is not None:
                self._record_binding(item.optional_vars, item.context_expr, None)
        self.generic_visit(node)

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        for item in node.items:
            if item.optional_vars is not None:
                self._record_binding(item.optional_vars, item.context_expr, None)
        self.generic_visit(node)

    def _emit_call(
        self,
        target_expr: ast.expr,
        args: list[ast.expr],
        keywords: list[ast.keyword],
        line: int,
        parallel: bool = False,
        parallel_kind: str = "",
        is_dynamic: bool = False,
        dynamic_reason: str = "",
    ) -> None:
        chain = _attr_chain(target_expr)
        callee_expr = ".".join(chain) if chain else _safe_unparse(target_expr)
        base_name = chain[0] if chain else ""
        arg_nodes: list[ast.AST] = [*args, *(kw.value for kw in keywords)]
        self.calls.append(
            CallSite(
                callee_expr=callee_expr,
                base_name=base_name,
                attr_chain=chain,
                args_text=_format_arg_list(args, keywords),
                arg_names=_collect_load_names(arg_nodes),
                line=line,
                section=self._section(line),
                parallel=parallel,
                parallel_kind=parallel_kind,
                is_dynamic=is_dynamic,
                dynamic_reason=dynamic_reason,
            )
        )

    def _handle_parallel_call(self, node: ast.Call) -> bool:
        if isinstance(node.func, ast.Call) and _attr_chain(node.func.func)[-1:] == ("Parallel",):
            delayed_items = _extract_delayed_calls(node)
            for fn_expr, args, keywords, line in delayed_items:
                self._emit_call(
                    fn_expr,
                    args,
                    keywords,
                    line,
                    parallel=True,
                    parallel_kind="joblib.Parallel",
                )
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and sub is not node:
                    self._skip_calls.add(id(sub))
            return True

        chain = _attr_chain(node.func)
        if (
            len(chain) >= 2
            and chain[-1] in (*PARALLEL_SUBMIT_METHODS, "map")
            and _is_pool_receiver(chain[-2], self.pool_vars)
            and node.args
            and _attr_chain(node.args[0])
        ):
            pool_name = self.pool_vars.get(chain[-2], chain[-2])
            self._emit_call(
                node.args[0],
                node.args[1:],
                node.keywords,
                node.lineno,
                parallel=True,
                parallel_kind=f"{pool_name}.{chain[-1]}",
            )
            return True

        if chain in (
            ("asyncio", "gather"),
            ("gather",),
            ("asyncio", "create_task"),
            ("create_task",),
        ):
            tag = f"asyncio.{chain[-1]}"
            for inner in _collect_gather_calls(node):
                self._parallel_tags[id(inner)] = tag
            return False

        return False

    def visit_Call(self, node: ast.Call) -> None:
        if id(node) in self._skip_calls:
            return
        art = _detect_artifact(node, self.constants, self._section(node.lineno))
        if art is not None:
            self.artifacts.append(art)

        if self._handle_parallel_call(node):
            self.generic_visit(node)
            return

        chain = _attr_chain(node.func)
        p_kind = self._parallel_tags.get(id(node), "")
        is_parallel = bool(p_kind)

        if (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Call)
            and (root := _root_call_chain(node.func.value))
        ):
            chained_parts = (*root, node.func.attr)
            arg_nodes: list[ast.AST] = [*node.args, *(kw.value for kw in node.keywords)]
            self.calls.append(
                CallSite(
                    callee_expr=".".join(chained_parts),
                    base_name=chained_parts[0],
                    attr_chain=chained_parts,
                    args_text=_format_arg_list(node.args, node.keywords),
                    arg_names=_collect_load_names(arg_nodes),
                    line=node.lineno,
                    section=self._section(node.lineno),
                    parallel=is_parallel,
                    parallel_kind=p_kind,
                )
            )
        elif isinstance(node.func, (ast.Subscript, ast.Call)):
            if isinstance(node.func, ast.Call) and _attr_chain(node.func.func) == ("getattr",):
                reason = "dynamic getattr() dispatch"
                self._skip_calls.add(id(node.func))
            elif isinstance(node.func, ast.Subscript):
                reason = "dynamic subscript dispatch"
            else:
                reason = "call on returned callable"
            self._emit_call(
                node.func,
                node.args,
                node.keywords,
                node.lineno,
                parallel=is_parallel,
                parallel_kind=p_kind,
                is_dynamic=True,
                dynamic_reason=reason,
            )
        elif chain:
            self._emit_call(
                node.func,
                node.args,
                node.keywords,
                node.lineno,
                parallel=is_parallel,
                parallel_kind=p_kind,
            )
        self.generic_visit(node)


def _scan_stmts(
    stmts: list[ast.stmt],
    constants: dict[str, str],
    sections: dict[int, str],
    initial_var_classes: dict[str, str] | None = None,
) -> _BodyScanner:
    scanner = _BodyScanner(constants, sections, initial_var_classes=initial_var_classes)
    for stmt in stmts:
        scanner.visit(stmt)
    return scanner


def _first_str_arg(call: ast.Call, kw_name: str = "path") -> str:
    if call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
        return call.args[0].value
    kw = _kw_arg(call, kw_name)
    if isinstance(kw, ast.Constant) and isinstance(kw.value, str):
        return kw.value
    return ""


def _extract_route_methods(call: ast.Call) -> str:
    kw = _kw_arg(call, "methods")
    if isinstance(kw, (ast.List, ast.Tuple, ast.Set)):
        vals = [
            e.value.upper()
            for e in kw.elts
            if isinstance(e, ast.Constant) and isinstance(e.value, str)
        ]
        if vals:
            return "/".join(vals)
    return "ROUTE"


def _extract_entrypoint_meta(decorators: list[ast.expr]) -> tuple[bool, str, str]:
    """Return `(is_cli_or_api, trigger, route_label)` from a function's decorators."""
    for dec in decorators:
        call_node = dec if isinstance(dec, ast.Call) else None
        chain = _attr_chain(dec.func if call_node else dec)
        if not chain:
            continue
        name = chain[-1]
        if name in _HTTP_DECORATORS:
            path = _first_str_arg(call_node) if call_node else ""
            lbl = f"{name.upper()} {path}".strip() if path else name.upper()
            return True, "api", lbl
        if name in _ROUTE_DECORATORS:
            path = _first_str_arg(call_node) if call_node else ""
            verb = _extract_route_methods(call_node) if call_node else "ROUTE"
            lbl = f"{verb} {path}".strip() if path else verb
            return True, "api", lbl
        if name in _CLI_DECORATORS:
            cmd = _first_str_arg(call_node, "name") if call_node else ""
            lbl = f"CLI {cmd}" if cmd else ""
            return True, "cli", lbl
        if name in _LIFECYCLE_DECORATORS:
            evt = _first_str_arg(call_node, "event_type") if call_node else ""
            lbl = f"EVENT {evt}" if evt else "EVENT"
            return True, "lifecycle", lbl
    return False, "", ""


def _build_func_def(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    class_name: str | None,
    constants: dict[str, str],
    sections: dict[int, str],
) -> FuncDef:
    params, param_text = _extract_params(node.args)
    ret = _safe_unparse(node.returns)
    qualname = f"{class_name}.{node.name}" if class_name else node.name
    sig = f"{qualname}({param_text})" + (f" -> {ret}" if ret else "")
    doc = (ast.get_docstring(node) or "").strip().split("\n\n")[0].strip()
    decs = [_safe_unparse(d) for d in node.decorator_list]
    is_cli_or_api, trigger, route_label = _extract_entrypoint_meta(node.decorator_list)
    scanner = _scan_stmts(
        node.body, constants, sections, initial_var_classes=_param_var_classes(node.args)
    )
    return FuncDef(
        qualname=qualname,
        name=node.name,
        class_name=class_name,
        params=params,
        return_type=ret,
        signature=sig,
        docstring=doc,
        line=node.lineno,
        end_line=node.end_lineno or node.lineno,
        section=sections.get(node.lineno, ""),
        decorators=decs,
        is_async=isinstance(node, ast.AsyncFunctionDef),
        is_cli_or_api=is_cli_or_api,
        trigger=trigger,
        route_label=route_label,
        calls=scanner.calls,
        artifacts=scanner.artifacts,
        var_classes=scanner.var_classes,
        body_stmts=list(node.body),
    )


def _build_block_ep(
    kind: str,
    name: str,
    stmts: list[ast.stmt],
    constants: dict[str, str],
    sections: dict[int, str],
    ordered_sections: list[str] | None = None,
    line: int | None = None,
    end_line: int | None = None,
) -> EntrypointBlock:
    scanner = _scan_stmts(stmts, constants, sections)
    start_ln = line if line is not None else stmts[0].lineno
    end_ln = end_line if end_line is not None else max(s.end_lineno or s.lineno for s in stmts)
    sec = ordered_sections[0] if ordered_sections else sections.get(start_ln, "")
    return EntrypointBlock(
        kind=kind,
        name=name,
        line=start_ln,
        end_line=end_ln,
        section=sec,
        calls=scanner.calls,
        artifacts=scanner.artifacts,
        var_classes=scanner.var_classes,
        body_stmts=list(stmts),
    )


def _is_module_docstring(stmt: ast.stmt, idx: int) -> bool:
    return (
        idx == 0
        and isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and isinstance(stmt.value.value, str)
    )


def _collect_body_items(
    tree: ast.Module,
    resolved: Path,
    constants: dict[str, str],
    sections: dict[int, str],
) -> tuple[list[FuncDef], list[EntrypointBlock], list[ast.stmt]]:
    functions: list[FuncDef] = []
    entrypoints: list[EntrypointBlock] = []
    top_stmts: list[ast.stmt] = []

    for idx, stmt in enumerate(tree.body):
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(_build_func_def(stmt, None, constants, sections))
        elif isinstance(stmt, ast.ClassDef):
            for item in stmt.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    functions.append(_build_func_def(item, stmt.name, constants, sections))
        elif _is_main_guard(stmt):
            assert isinstance(stmt, ast.If)
            entrypoints.append(
                _build_block_ep(
                    "main",
                    f"{resolved.stem}.__main__",
                    list(stmt.body),
                    constants,
                    sections,
                    line=stmt.lineno,
                    end_line=stmt.end_lineno or stmt.lineno,
                )
            )
        elif not isinstance(stmt, (ast.Import, ast.ImportFrom)) and not _is_module_docstring(
            stmt, idx
        ):
            top_stmts.append(stmt)
    return functions, entrypoints, top_stmts


def parse_file(path: Path, root: Path) -> FileInfo:
    """Parse one `.py` file into a `FileInfo` without raising on syntax errors."""
    resolved = path.resolve()
    rel_path = _rel_label(resolved, root.resolve())
    module, short_module = _module_names(rel_path)

    try:
        text = resolved.read_text(encoding="utf-8")
    except OSError as exc:
        return FileInfo(resolved, rel_path, module, short_module, False, parse_error=str(exc))

    is_notebook, sections, ordered_sections = extract_notebook_sections(text, rel_path)
    try:
        tree = ast.parse(text, filename=str(resolved))
    except SyntaxError as exc:
        return FileInfo(
            resolved,
            rel_path,
            module,
            short_module,
            is_notebook,
            sections=sections,
            parse_error=f"SyntaxError line {exc.lineno}: {exc.msg}",
        )

    is_init = resolved.name == "__init__.py"
    file_doc = (ast.get_docstring(tree) or "").strip().split("\n\n")[0].strip()
    imports, module_imports = _extract_imports(tree, module, is_init)
    all_imports = _collect_all_import_roots(tree)
    constants = _extract_constants(tree)
    functions, entrypoints, top_stmts = _collect_body_items(tree, resolved, constants, sections)

    script_candidate: EntrypointBlock | None = None
    if is_notebook and top_stmts:
        entrypoints.append(
            _build_block_ep(
                "notebook",
                resolved.name,
                top_stmts,
                constants,
                sections,
                ordered_sections=ordered_sections,
            )
        )
    elif (
        not is_notebook
        and not entrypoints
        and not any(fn.is_cli_or_api for fn in functions)
        and top_stmts
    ):
        cand = _build_block_ep("script", resolved.name, top_stmts, constants, sections)
        if cand.calls or cand.artifacts:
            script_candidate = cand

    return FileInfo(
        path=resolved,
        rel_path=rel_path,
        module=module,
        short_module=short_module,
        is_notebook=is_notebook,
        docstring=file_doc,
        imports=imports,
        module_imports=module_imports,
        all_imports=all_imports,
        constants=constants,
        functions=functions,
        entrypoints=entrypoints,
        script_candidate=script_candidate,
        sections=sections,
    )
