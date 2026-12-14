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
_AIRFLOW_DAG_KWARGS = frozenset(
    {"dag_id", "schedule", "schedule_interval", "default_args", "start_date", "catchup"}
)
_TASK_DECORATOR_FLAVORS = frozenset(
    {
        "python",
        "branch",
        "short_circuit",
        "virtualenv",
        "external_python",
        "sensor",
        "bash",
        "kubernetes",
        "docker",
        "pyspark",
    }
)
_CALLABLE_KWARGS = frozenset(
    {
        "python_callable",
        "on_failure_callback",
        "on_success_callback",
        "on_retry_callback",
        "sla_miss_callback",
        "on_execute_callback",
        "on_skipped_callback",
        "pre_execute",
        "post_execute",
    }
)
_NON_CALLABLE_OP_KWARGS = frozenset(
    {"task_id", "dag", "default_args", "task_group", "doc_md", "op_args", "op_kwargs"}
)
_DEP_WIRING_CALLS = frozenset({"chain", "cross_downstream", "set_downstream", "set_upstream"})
_CODE_DEFAULT_DIRS = (
    "src",
    "notebooks/py",
    "dags",
    "plugins",
    "include",
    "app",
    "pipelines",
    "workflows",
)
_SQL_KEYWORDS = frozenset({"SELECT", "WITH", "INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER"})
_PRAGMA_PREFIXES = ("noqa", "type:", "pylint", "pragma", "todo", "fixme", "note:", "hack:", "xxx:")
_JOIN_PATH_FUNCS = frozenset(
    {("Path",), ("pathlib", "Path"), ("os", "fspath"), ("os", "path", "join")}
)
POOL_CONSTRUCTORS = frozenset({"ThreadPoolExecutor", "ProcessPoolExecutor", "Pool"})
PARALLEL_SUBMIT_METHODS = frozenset({"submit", "starmap", "apply_async"})
MAX_ARG_CHARS = 240
_CELL_RE = re.compile(r"^# %%")
_PY_SCRIPT_RE = re.compile(r"([A-Za-z0-9_./-]+\.py)\b")
_PY_MOD_RE = re.compile(
    r"(?:(?:^|\s)python(?:\d(?:\.\d+)?)?\s+(?:[^\n]*?\s)?-m\s+|\buv\s+run\s+(?:[^\n]*?\s)?-m\s+)([A-Za-z_][A-Za-z0-9_.]*)"
)
_MODULE_KWARGS = frozenset({"module", "python_module", "module_name"})
_SUBCMD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_DOTTED_MOD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")
_PATH_SEG_RE = re.compile(r"^[A-Za-z0-9_./:@+-]+$")
_SEQ_KIND_PRIORITY = {"scalar": 0, "cmd": 1, "single_seq": 2, "multi": 3}
_BANNER_LINE_RE = re.compile(r"^#\s*[-=*#~]{3,}\s+(.+?)(?:\s+[-=*#~]{3,})?\s*$")
_DIVIDER_RE = re.compile(r"^#\s*([\-=*#~])\1{4,}\s*$")
_BOX_TITLE_RE = re.compile(r"^#\s+([^#=\-*~\s].+?)\s*$")
_REGION_RE = re.compile(r"^#\s*region\s+(.+?)\s*$", re.IGNORECASE)
_ENDREGION_RE = re.compile(r"^#\s*endregion\b", re.IGNORECASE)
_STEP_COMMENT_RE = re.compile(
    r"^#\s*(?:step|stage|phase|part)\s+\d+\s*[:.\-–—]\s*(.+?)\s*$", re.IGNORECASE
)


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
    is_operator_call: bool = False
    script_ref: str = ""
    module_ref: str = ""
    subcommand: str = ""
    col: int = 0
    seq_kind: str = ""
    is_callable_ref: bool = False
    scope: str = ""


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
    local_imports: dict[str, str] = field(default_factory=dict)
    local_module_imports: set[str] = field(default_factory=set)
    airflow_role: str = ""
    airflow_id: str = ""
    enclosing_func: str = ""


@dataclass
class EntrypointBlock:
    """A Jupytext notebook top-level flow or `if __name__ == '__main__':` block."""

    kind: str  # "notebook" | "main" | "script" | "dag"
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
    var_classes: dict[str, str] = field(default_factory=dict)
    class_bases: dict[str, list[str]] = field(default_factory=dict)
    class_attr_classes: dict[str, dict[str, str]] = field(default_factory=dict)
    ordered_sections: list[str] = field(default_factory=list)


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


def _top_level_packages(resolved_root: Path, include_tests: bool) -> list[Path]:
    pkgs: list[Path] = []
    for item in sorted(resolved_root.iterdir()):
        if item.is_symlink() or not item.is_dir():
            continue
        if item.name.startswith(".") or item.name in EXCLUDED_DIRS:
            continue
        if not include_tests and item.name in {"tests", "test"}:
            continue
        if (item / "__init__.py").is_file():
            pkgs.append(item)
    return pkgs


def _discover_default(resolved_root: Path, include_tests: bool) -> tuple[list[Path], list[str]]:
    files: set[Path] = set()
    labels: list[str] = []
    code_defaults = [resolved_root / rel for rel in _CODE_DEFAULT_DIRS]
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
    for pkg in _top_level_packages(resolved_root, include_tests):
        labels.append(pkg.name + "/")
        files.update(_walk_py_files(pkg, resolved_root, include_tests))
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


def _is_valid_section_title(title: str) -> bool:
    clean = title.strip()
    if not clean or len(clean) > 80 or not any(ch.isalnum() for ch in clean):
        return False
    return not clean.lower().startswith(_PRAGMA_PREFIXES)


def _match_comment_header(cleaned: list[str], idx0: int) -> tuple[str | None, int]:
    """Return `(new_section_or_empty_on_endregion, lines_consumed)` or `(None, 1)`."""
    stripped = cleaned[idx0].strip()
    if not stripped.startswith("#"):
        return None, 1
    if _ENDREGION_RE.match(stripped):
        return "", 1
    for pattern in (_REGION_RE, _BANNER_LINE_RE, _STEP_COMMENT_RE):
        m = pattern.match(stripped)
        if m and _is_valid_section_title(m.group(1)):
            return m.group(1).strip(), 1
    if _DIVIDER_RE.match(stripped) and idx0 + 1 < len(cleaned):
        nxt = cleaned[idx0 + 1].strip()
        m_box = _BOX_TITLE_RE.match(nxt)
        if m_box and _is_valid_section_title(m_box.group(1)):
            consumed = 3 if (idx0 + 2 < len(cleaned) and _DIVIDER_RE.match(cleaned[idx0 + 2].strip())) else 2
            return m_box.group(1).strip(), consumed
    return None, 1


def _extract_comment_sections(cleaned: list[str]) -> tuple[dict[int, str], list[str]]:
    """Extract production comment section headers from a plain `.py` file."""
    sections_by_line: dict[int, str] = {}
    ordered_sections: list[str] = []
    current = ""
    i = 0
    while i < len(cleaned):
        matched, consumed = _match_comment_header(cleaned, i)
        if matched is not None:
            current = matched
            if current and (not ordered_sections or ordered_sections[-1] != current):
                ordered_sections.append(current)
        for offset in range(consumed):
            if current and i + offset < len(cleaned):
                sections_by_line[i + offset + 1] = current
        i += consumed
    return sections_by_line, ordered_sections


def extract_notebook_sections(text: str, rel_path: str) -> tuple[bool, dict[int, str], list[str]]:
    """Detect Jupytext notebook cells or production comment sections and map line numbers."""
    cleaned = _blank_multiline_strings(text)
    has_cells = any(_CELL_RE.match(line) for line in cleaned)
    is_notebook = rel_path.startswith("notebooks/py/") or has_cells
    if not has_cells:
        sections_by_line, ordered_sections = _extract_comment_sections(cleaned)
        return is_notebook, sections_by_line, ordered_sections

    sections_by_line = {}
    ordered_sections = []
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


def _iter_scope_stmts(stmts: list[ast.stmt]) -> list[ast.stmt]:
    """Yield statements in `stmts` including control-flow blocks, skipping nested defs/classes."""
    out: list[ast.stmt] = []
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        out.append(stmt)
        if isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)):
            out.extend(_iter_scope_stmts(stmt.body))
            if hasattr(stmt, "orelse") and stmt.orelse:
                out.extend(_iter_scope_stmts(stmt.orelse))
        elif isinstance(stmt, ast.Try) or (
            hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar)
        ):
            out.extend(_iter_scope_stmts(stmt.body))
            for handler in stmt.handlers:
                out.extend(_iter_scope_stmts(handler.body))
            out.extend(_iter_scope_stmts(stmt.orelse))
            out.extend(_iter_scope_stmts(stmt.finalbody))
    return out


def _collect_scope_imports(
    stmts: list[ast.stmt], module: str, is_init: bool
) -> tuple[dict[str, str], set[str]]:
    """Collect `{local_alias: dotted_target}` and imported module roots in a scope."""
    imports: dict[str, str] = {}
    mod_roots: set[str] = set()
    for node in _iter_scope_stmts(stmts):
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


def _extract_imports(
    tree: ast.Module, module: str, is_init: bool
) -> tuple[dict[str, str], set[str]]:
    """Collect `{local_alias: dotted_target}` and imported module roots for a module."""
    return _collect_scope_imports(list(tree.body), module, is_init)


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


def _extract_module_var_classes(tree: ast.Module) -> dict[str, str]:
    """Extract module-level `var = ClassName(...)` / `var: ClassName` bindings."""
    var_classes: dict[str, str] = {}
    for stmt in _iter_scope_stmts(list(tree.body)):
        target: ast.AST | None = None
        value: ast.AST | None = None
        ann: ast.AST | None = None
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target, value = stmt.targets[0], stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            target, value, ann = stmt.target, stmt.value, stmt.annotation
        if not isinstance(target, ast.Name):
            continue
        if isinstance(value, ast.Call):
            chain = _root_call_chain(value)
            if chain:
                var_classes[target.id] = ".".join(chain)
                continue
        if ann is not None and target.id not in var_classes:
            chain = _attr_chain(ann)
            if chain:
                var_classes[target.id] = ".".join(chain)
    return var_classes


def _record_self_attr_class(
    target: ast.AST, value: ast.AST | None, ann: ast.AST | None, attrs: dict[str, str]
) -> None:
    if not (
        isinstance(target, ast.Attribute)
        and isinstance(target.value, ast.Name)
        and target.value.id == "self"
    ):
        return
    if isinstance(value, ast.Call):
        chain = _root_call_chain(value)
        if chain:
            attrs[target.attr] = ".".join(chain)
            return
    if ann is not None and target.attr not in attrs:
        chain = _attr_chain(ann)
        if chain:
            attrs[target.attr] = ".".join(chain)


def _extract_class_metadata(
    tree: ast.Module,
) -> tuple[dict[str, list[str]], dict[str, dict[str, str]]]:
    """Extract base class chains and typed/instantiated `self.<attr>` mappings per class."""
    class_bases: dict[str, list[str]] = {}
    class_attrs: dict[str, dict[str, str]] = {}
    for stmt in tree.body:
        if not isinstance(stmt, ast.ClassDef):
            continue
        class_bases[stmt.name] = [".".join(c) for b in stmt.bases if (c := _attr_chain(b))]
        attrs: dict[str, str] = {}
        for item in stmt.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                chain = _attr_chain(item.annotation)
                if chain:
                    attrs[item.target.id] = ".".join(chain)
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for sub in _iter_scope_stmts(list(item.body)):
                    if isinstance(sub, ast.Assign) and len(sub.targets) == 1:
                        _record_self_attr_class(sub.targets[0], sub.value, None, attrs)
                    elif isinstance(sub, ast.AnnAssign):
                        _record_self_attr_class(sub.target, sub.value, sub.annotation, attrs)
        if attrs:
            class_attrs[stmt.name] = attrs
    return class_bases, class_attrs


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


def _joined_str_token(expr: ast.JoinedStr, constants: dict[str, str]) -> str:
    parts: list[str] = []
    for val_node in expr.values:
        if isinstance(val_node, ast.Constant) and isinstance(val_node.value, str):
            parts.append(val_node.value)
        elif isinstance(val_node, ast.FormattedValue):
            resolved = _eval_path_expr(val_node.value, constants)
            parts.append(resolved if resolved is not None else " ")
    return "".join(parts)


def _extract_str_tokens(expr: ast.AST, constants: dict[str, str]) -> list[str]:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return [expr.value]
    if isinstance(expr, ast.Name):
        return [constants[expr.id]] if expr.id in constants else []
    if (isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div)) or isinstance(expr, ast.Call):
        val = _eval_path_expr(expr, constants)
        return [val] if val is not None else []
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        left = _extract_str_tokens(expr.left, constants)
        right = _extract_str_tokens(expr.right, constants)
        return [left[0] + right[0]] if len(left) == 1 and len(right) == 1 else [*left, *right]
    if isinstance(expr, ast.JoinedStr):
        return [_joined_str_token(expr, constants)]
    if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
        return [tok for elt in expr.elts for tok in _extract_str_tokens(elt, constants)]
    if isinstance(expr, ast.Dict):
        return [tok for v in expr.values for tok in _extract_str_tokens(v, constants)]
    return []


def _subcmd_after(text: str, pos: int) -> str:
    rest = text[pos:].lstrip()
    if not rest:
        return ""
    tok = rest.split(None, 1)[0]
    if _SUBCMD_RE.match(tok) and not tok.endswith(".py"):
        return tok
    return ""


def _collect_seq_refs(
    seq: ast.List | ast.Tuple, constants: dict[str, str]
) -> list[tuple[str, str, str]]:
    items = [
        toks[0] if len(toks := _extract_str_tokens(elt, constants)) == 1 else ""
        for elt in seq.elts
    ]
    found: list[tuple[str, str, str]] = []
    for idx, tok in enumerate(items):
        if tok == "-m" and idx + 1 < len(items) and _DOTTED_MOD_RE.match(items[idx + 1]):
            found.append(("", items[idx + 1], ""))
            continue
        for m in _PY_SCRIPT_RE.finditer(tok):
            sub = ""
            if (
                m.end() == len(tok)
                and idx + 1 < len(items)
                and _SUBCMD_RE.match(items[idx + 1])
                and not items[idx + 1].endswith(".py")
            ):
                sub = items[idx + 1]
            found.append((m.group(1), "", sub))
    return found


def _is_operator_call_node(node: ast.Call, uses_airflow: bool) -> bool:
    chain = _attr_chain(node.func)
    if not chain:
        return False
    if _kw_arg(node, "task_id") is not None:
        return True
    return uses_airflow and chain[-1].endswith(("Operator", "Sensor"))


def _contains_operator_call(node: ast.Call, uses_airflow: bool) -> bool:
    for root in (*node.args, *(kw.value for kw in node.keywords)):
        for sub in ast.walk(root):
            if isinstance(sub, ast.Call) and _is_operator_call_node(sub, uses_airflow):
                return True
    return False


def _regex_cmd_refs(text: str, seq_kind: str = "scalar") -> list[tuple[str, str, str, str]]:
    found: list[tuple[str, str, str, str]] = []
    for m in _PY_SCRIPT_RE.finditer(text):
        found.append((m.group(1), "", _subcmd_after(text, m.end()), seq_kind))
    for m in _PY_MOD_RE.finditer(text):
        found.append(("", m.group(1), "", seq_kind))
    return found


def _dedup_cmd_refs(
    found: list[tuple[str, str, str, str]],
) -> list[tuple[str, str, str, str]]:
    dedup: dict[tuple[str, str], tuple[str, str]] = {}
    for s_ref, m_ref, sub, seq_kind in found:
        key = (s_ref, m_ref)
        if key not in dedup:
            dedup[key] = (sub, seq_kind)
            continue
        prev_sub, prev_kind = dedup[key]
        best_sub = prev_sub or sub
        best_kind = (
            seq_kind
            if _SEQ_KIND_PRIORITY.get(seq_kind, 0) > _SEQ_KIND_PRIORITY.get(prev_kind, 0)
            else prev_kind
        )
        dedup[key] = (best_sub, best_kind)
    return [(s_ref, m_ref, sub, sk) for (s_ref, m_ref), (sub, sk) in dedup.items()]


def _is_bare_py_token(tok: str) -> bool:
    return bool(tok and "/" not in tok and "\\" not in tok and _PY_SCRIPT_RE.fullmatch(tok))


def _is_path_seg_token(tok: str) -> bool:
    return bool(tok and not tok.startswith("-") and not tok.endswith(".py") and _PATH_SEG_RE.match(tok))


def _join_helper_path_refs(
    call: ast.Call, constants: dict[str, str]
) -> list[tuple[str, str, str, str]]:
    found: list[tuple[str, str, str, str]] = []
    segs: list[str] = []
    for arg in call.args:
        toks = _extract_str_tokens(arg, constants)
        tok = toks[0].strip() if len(toks) == 1 else ""
        if segs and _is_bare_py_token(tok):
            prefix = "/".join(s.rstrip("/") for s in segs if s.rstrip("/"))
            if prefix:
                found.append((f"{prefix}/{tok}", "", "", "scalar"))
            segs.clear()
        elif _is_path_seg_token(tok):
            segs.append(tok)
        else:
            segs.clear()
    return found


def _seq_ref_tag(
    expr: ast.List | ast.Tuple | ast.Set,
    ref_elts: int,
    combined: list[tuple[str, str, str, str]],
    seq_hits: list[tuple[str, str, str, str]],
) -> str:
    distinct_keys = {(s, m) for s, m, _, _ in combined}
    if ref_elts >= 2 or len(distinct_keys) >= 2:
        return "multi"
    has_mod_flag = any(m for _, m, _, _ in seq_hits)
    if len(expr.elts) == 1 and ref_elts == 1 and not has_mod_flag:
        return "single_seq"
    return "cmd"


def _collect_seq_expr_refs(
    expr: ast.List | ast.Tuple | ast.Set,
    constants: dict[str, str],
    var_refs: dict[str, list[tuple[str, str, str, str]]],
    uses_airflow: bool,
) -> list[tuple[str, str, str, str]]:
    seq_hits = (
        [(s, m, sub, "cmd") for s, m, sub in _collect_seq_refs(expr, constants)]
        if isinstance(expr, (ast.List, ast.Tuple))
        else []
    )
    elt_hits: list[tuple[str, str, str, str]] = []
    ref_elts = 0
    for elt in expr.elts:
        sub_hits = _collect_expr_cmd_refs(elt, constants, var_refs, uses_airflow)
        if sub_hits:
            ref_elts += 1
            elt_hits.extend(sub_hits)
    combined = [*seq_hits, *elt_hits]
    if not combined:
        return []
    tag = _seq_ref_tag(expr, ref_elts, combined, seq_hits)
    return [(s, m, sub, "multi" if sk == "multi" else tag) for s, m, sub, sk in combined]


def _collect_comp_expr_refs(
    expr: ast.ListComp | ast.SetComp | ast.GeneratorExp,
    constants: dict[str, str],
    var_refs: dict[str, list[tuple[str, str, str, str]]],
    uses_airflow: bool,
) -> list[tuple[str, str, str, str]]:
    found = _collect_expr_cmd_refs(expr.elt, constants, var_refs, uses_airflow)
    for comp in expr.generators:
        found.extend(_collect_expr_cmd_refs(comp.iter, constants, var_refs, uses_airflow))
    if not found:
        return []
    distinct_keys = {(s, m) for s, m, _, _ in found}
    tag = "multi" if len(distinct_keys) >= 2 else "single_seq"
    return [(s, m, sub, "multi" if sk == "multi" else tag) for s, m, sub, sk in found]


def _collect_call_expr_refs(
    expr: ast.Call,
    constants: dict[str, str],
    var_refs: dict[str, list[tuple[str, str, str, str]]],
    uses_airflow: bool,
    is_root: bool,
) -> list[tuple[str, str, str, str]]:
    if not is_root and _is_operator_call_node(expr, uses_airflow):
        return []
    found: list[tuple[str, str, str, str]] = []
    if not is_root:
        val = _eval_path_expr(expr, constants)
        if val is not None:
            hits = _regex_cmd_refs(val)
            if hits:
                return hits
        found.extend(_join_helper_path_refs(expr, constants))
    if isinstance(expr.func, ast.Attribute):
        found.extend(_collect_expr_cmd_refs(expr.func.value, constants, var_refs, uses_airflow))
    for arg in expr.args:
        found.extend(_collect_expr_cmd_refs(arg, constants, var_refs, uses_airflow))
    for kw in expr.keywords:
        if kw.arg in _MODULE_KWARGS:
            toks = _extract_str_tokens(kw.value, constants)
            if len(toks) == 1 and _DOTTED_MOD_RE.match(toks[0].strip()):
                found.append(("", toks[0].strip(), "", "scalar"))
        found.extend(_collect_expr_cmd_refs(kw.value, constants, var_refs, uses_airflow))
    return found


def _collect_binop_cmd_refs(
    expr: ast.BinOp,
    constants: dict[str, str],
    var_refs: dict[str, list[tuple[str, str, str, str]]],
    uses_airflow: bool,
) -> list[tuple[str, str, str, str]]:
    if isinstance(expr.op, ast.Mod):
        return _collect_expr_cmd_refs(expr.left, constants, var_refs, uses_airflow)
    if isinstance(expr.op, (ast.Div, ast.Add)):
        for text in _extract_str_tokens(expr, constants):
            if hits := _regex_cmd_refs(text):
                return hits
        return [
            *_collect_expr_cmd_refs(expr.left, constants, var_refs, uses_airflow),
            *_collect_expr_cmd_refs(expr.right, constants, var_refs, uses_airflow),
        ]
    return []


def _collect_joined_cmd_refs(
    expr: ast.JoinedStr,
    constants: dict[str, str],
    var_refs: dict[str, list[tuple[str, str, str, str]]],
    uses_airflow: bool,
) -> list[tuple[str, str, str, str]]:
    found = _regex_cmd_refs(_joined_str_token(expr, constants))
    for val_node in expr.values:
        if isinstance(val_node, ast.FormattedValue):
            found.extend(_collect_expr_cmd_refs(val_node.value, constants, var_refs, uses_airflow))
    return found


def _collect_container_cmd_refs(
    expr: ast.AST,
    constants: dict[str, str],
    var_refs: dict[str, list[tuple[str, str, str, str]]],
    uses_airflow: bool,
) -> list[tuple[str, str, str, str]]:
    if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
        return _collect_seq_expr_refs(expr, constants, var_refs, uses_airflow)
    if isinstance(expr, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        return _collect_comp_expr_refs(expr, constants, var_refs, uses_airflow)
    if isinstance(expr, ast.Dict):
        return [ref for v in expr.values for ref in _collect_expr_cmd_refs(v, constants, var_refs, uses_airflow)]
    if isinstance(expr, ast.IfExp):
        return [
            *_collect_expr_cmd_refs(expr.body, constants, var_refs, uses_airflow),
            *_collect_expr_cmd_refs(expr.orelse, constants, var_refs, uses_airflow),
        ]
    return []


def _collect_expr_cmd_refs(
    expr: ast.AST,
    constants: dict[str, str],
    var_refs: dict[str, list[tuple[str, str, str, str]]],
    uses_airflow: bool,
) -> list[tuple[str, str, str, str]]:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return _regex_cmd_refs(expr.value)
    if isinstance(expr, ast.Name):
        return _regex_cmd_refs(constants[expr.id]) if expr.id in constants else list(var_refs.get(expr.id, ()))
    if isinstance(expr, ast.JoinedStr):
        return _collect_joined_cmd_refs(expr, constants, var_refs, uses_airflow)
    if isinstance(expr, ast.BinOp):
        return _collect_binop_cmd_refs(expr, constants, var_refs, uses_airflow)
    if isinstance(expr, ast.Call):
        return _collect_call_expr_refs(expr, constants, var_refs, uses_airflow, is_root=False)
    return _collect_container_cmd_refs(expr, constants, var_refs, uses_airflow)


def _extract_cmd_refs(
    node: ast.Call,
    constants: dict[str, str],
    var_refs: dict[str, list[tuple[str, str, str, str]]] | None = None,
    uses_airflow: bool = False,
) -> list[tuple[str, str, str, str]]:
    found = _collect_call_expr_refs(node, constants, var_refs or {}, uses_airflow, is_root=True)
    return _dedup_cmd_refs(found)


def _extract_module_cmd_refs(
    tree: ast.Module, constants: dict[str, str], uses_airflow: bool
) -> dict[str, list[tuple[str, str, str, str]]]:
    if not uses_airflow:
        return {}
    var_refs: dict[str, list[tuple[str, str, str, str]]] = {}
    for stmt in tree.body:
        target: ast.AST | None = None
        value: ast.AST | None = None
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target, value = stmt.targets[0], stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            target, value = stmt.target, stmt.value
        if not isinstance(target, ast.Name) or value is None:
            continue
        if isinstance(value, ast.Call) and _is_operator_call_node(value, True):
            continue
        refs = _dedup_cmd_refs(_collect_expr_cmd_refs(value, constants, var_refs, True))
        if refs:
            var_refs[target.id] = refs
    return var_refs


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
    if method == "read_sql" and not resolved.strip().lower().endswith(".sql"):
        return None
    return ArtifactRef(
        path=resolved.replace("\\", "/"),
        mode=mode,
        via=".".join(chain),
        line=call.lineno,
        section=section,
    )


def _looks_like_path(text: str) -> bool:
    if "\n" in text or "\r" in text:
        return False
    stripped = text.lstrip()
    if not stripped:
        return False
    first_tok = stripped.split(None, 1)[0].upper()
    if first_tok in _SQL_KEYWORDS and len(stripped) > len(first_tok) and stripped[len(first_tok)].isspace():
        return False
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
    """Scan statements in a scope, merging plain helper closures but skipping extracted defs."""

    def __init__(
        self,
        constants: dict[str, str],
        sections: dict[int, str],
        initial_var_classes: dict[str, str] | None = None,
        uses_airflow: bool = False,
        skip_nested_funcs: set[int] | None = None,
        initial_cmd_refs: dict[str, list[tuple[str, str, str, str]]] | None = None,
        current_scope: str = "",
    ) -> None:
        self.constants = dict(constants)
        self.sections = sections
        self.calls: list[CallSite] = []
        self.artifacts: list[ArtifactRef] = []
        self.var_classes: dict[str, str] = dict(initial_var_classes or {})
        self.var_cmd_refs: dict[str, list[tuple[str, str, str, str]]] = dict(
            initial_cmd_refs or {}
        )
        self.pool_vars: dict[str, str] = {}
        self.uses_airflow = uses_airflow
        self.current_scope = current_scope
        self._skip_nested_funcs: set[int] = set(skip_nested_funcs or ())
        self._skip_calls: set[int] = set()
        self._cmd_ref_claimed: set[int] = set()
        self._parallel_tags: dict[int, str] = {}

    def _visit_nested_def(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if id(node) in self._skip_nested_funcs:
            return
        merged_vars = {**self.var_classes, **_param_var_classes(node.args)}
        child_scope = f"{self.current_scope}.{node.name}" if self.current_scope else node.name
        child = _BodyScanner(
            self.constants,
            self.sections,
            initial_var_classes=merged_vars,
            uses_airflow=self.uses_airflow,
            skip_nested_funcs=self._skip_nested_funcs,
            initial_cmd_refs=self.var_cmd_refs,
            current_scope=child_scope,
        )
        for stmt in node.body:
            child.visit(stmt)
        self.calls.extend(child.calls)
        self.artifacts.extend(child.artifacts)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_nested_def(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_nested_def(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        return None

    def _section(self, line: int) -> str:
        return self.sections.get(line, "")

    def _record_cmd_ref_binding(self, name: str, value: ast.AST) -> None:
        if not self.uses_airflow:
            return
        if isinstance(value, ast.Call) and _is_operator_call_node(value, True):
            return
        refs = _dedup_cmd_refs(_collect_expr_cmd_refs(value, self.constants, self.var_cmd_refs, True))
        if not refs:
            return
        self.var_cmd_refs[name] = refs
        if isinstance(value, (ast.List, ast.Tuple, ast.Set, ast.ListComp, ast.SetComp)):
            for sub in ast.walk(value):
                if isinstance(sub, ast.Call) and not _is_operator_call_node(sub, True):
                    self._cmd_ref_claimed.add(id(sub))

    def _record_binding(self, target: ast.AST, value: ast.AST | None, ann: ast.AST | None) -> None:
        if not isinstance(target, ast.Name):
            return
        if value is not None:
            path_val = _eval_path_expr(value, self.constants)
            if path_val is not None:
                self.constants[target.id] = path_val
            self._record_cmd_ref_binding(target.id, value)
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

    def visit_Dict(self, node: ast.Dict) -> None:
        for key_node, val_node in zip(node.keys, node.values, strict=True):
            if (
                isinstance(key_node, ast.Constant)
                and isinstance(key_node.value, str)
                and key_node.value in _CALLABLE_KWARGS
            ):
                self._emit_callable_expr(val_node, node.lineno)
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
        args_text_override: str | None = None,
        is_operator_call: bool = False,
        col: int = 0,
        is_callable_ref: bool = False,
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
                args_text=(
                    args_text_override
                    if args_text_override is not None
                    else _format_arg_list(args, keywords)
                ),
                arg_names=_collect_load_names(arg_nodes),
                line=line,
                section=self._section(line),
                parallel=parallel,
                parallel_kind=parallel_kind,
                is_dynamic=is_dynamic,
                dynamic_reason=dynamic_reason,
                is_operator_call=is_operator_call,
                col=col,
                is_callable_ref=is_callable_ref,
                scope=self.current_scope,
            )
        )

    def _emit_callable_expr(
        self,
        expr: ast.expr,
        line: int,
        op_args: list[ast.expr] | None = None,
        op_kwargs: list[ast.keyword] | None = None,
        col: int = 0,
        is_callable_ref: bool = False,
    ) -> None:
        if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
            for elt in expr.elts:
                self._emit_callable_expr(
                    elt,
                    line,
                    op_args=op_args,
                    op_kwargs=op_kwargs,
                    col=col,
                    is_callable_ref=is_callable_ref,
                )
            return
        if (
            isinstance(expr, ast.Call)
            and _attr_chain(expr.func) in {("partial",), ("functools", "partial")}
            and expr.args
            and _attr_chain(expr.args[0])
        ):
            self._skip_calls.add(id(expr))
            merged_args = [*expr.args[1:], *(op_args or ())]
            merged_kws = [*expr.keywords, *(op_kwargs or ())]
            self._emit_call(
                expr.args[0],
                merged_args,
                merged_kws,
                line,
                col=col,
                is_callable_ref=is_callable_ref,
            )
            return
        if _attr_chain(expr):
            self._emit_call(
                expr,
                list(op_args or ()),
                list(op_kwargs or ()),
                line,
                col=col,
                is_callable_ref=is_callable_ref,
            )

    def _extract_op_args_kwargs(
        self, node: ast.Call
    ) -> tuple[list[ast.expr], list[ast.keyword]]:
        op_args_node = _kw_arg(node, "op_args")
        op_kwargs_node = _kw_arg(node, "op_kwargs")
        op_args = list(op_args_node.elts) if isinstance(op_args_node, (ast.List, ast.Tuple)) else []
        op_kwargs: list[ast.keyword] = []
        if isinstance(op_kwargs_node, ast.Dict):
            for k, v in zip(op_kwargs_node.keys, op_kwargs_node.values, strict=True):
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    op_kwargs.append(ast.keyword(arg=k.value, value=v))
        return op_args, op_kwargs

    def _emit_operator_callable_kwargs(self, node: ast.Call) -> None:
        op_args, op_kwargs = self._extract_op_args_kwargs(node)
        is_op = self._is_operator_invocation(node, _attr_chain(node.func))
        for kw in node.keywords:
            if kw.arg in _CALLABLE_KWARGS:
                if kw.arg == "python_callable":
                    self._emit_callable_expr(
                        kw.value, node.lineno, op_args=op_args, op_kwargs=op_kwargs, col=node.col_offset
                    )
                else:
                    self._emit_callable_expr(kw.value, node.lineno, col=node.col_offset)
            elif is_op and kw.arg and kw.arg not in _NON_CALLABLE_OP_KWARGS:
                if (
                    isinstance(kw.value, ast.Call)
                    and _attr_chain(kw.value.func) in {("partial",), ("functools", "partial")}
                    and kw.value.args
                    and _attr_chain(kw.value.args[0])
                ):
                    self._emit_callable_expr(
                        kw.value,
                        node.lineno,
                        op_args=op_args,
                        op_kwargs=op_kwargs,
                        col=node.col_offset,
                        is_callable_ref=True,
                    )
                elif _attr_chain(kw.value):
                    self._emit_call(
                        kw.value, [], [], node.lineno, col=node.col_offset, is_callable_ref=True
                    )

    def _handle_taskflow_wrapper(
        self, node: ast.Call, is_parallel: bool, p_kind: str
    ) -> bool:
        if (
            isinstance(node.func, ast.Call)
            and isinstance(node.func.func, ast.Attribute)
            and node.func.func.attr == "override"
            and _attr_chain(node.func.func.value)
        ):
            self._skip_calls.add(id(node.func))
            self._emit_call(
                node.func.func.value,
                node.args,
                node.keywords,
                node.lineno,
                parallel=is_parallel,
                parallel_kind=p_kind,
            )
            return True
        if isinstance(node.func, ast.Attribute) and node.func.attr in {"expand", "expand_kwargs"}:
            inner = node.func.value
            if (
                isinstance(inner, ast.Call)
                and isinstance(inner.func, ast.Attribute)
                and inner.func.attr == "partial"
                and _attr_chain(inner.func.value)
            ):
                self._skip_calls.add(id(inner))
                self._emit_call(
                    inner.func.value,
                    [*inner.args, *node.args],
                    [*inner.keywords, *node.keywords],
                    node.lineno,
                    parallel=True,
                    parallel_kind="airflow.expand",
                )
                return True
            if self.uses_airflow and _attr_chain(inner):
                self._emit_call(
                    inner,
                    node.args,
                    node.keywords,
                    node.lineno,
                    parallel=True,
                    parallel_kind="airflow.expand",
                )
                return True
        return False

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

    def _is_operator_invocation(self, node: ast.Call, chain: tuple[str, ...]) -> bool:
        if not chain:
            return False
        if _kw_arg(node, "task_id") is not None:
            return True
        return self.uses_airflow and chain[-1].endswith(("Operator", "Sensor"))

    def _visit_call_target(self, node: ast.Call, is_parallel: bool, p_kind: str) -> None:
        chain = _attr_chain(node.func)
        if self._handle_taskflow_wrapper(node, is_parallel, p_kind):
            return
        if chain in {("partial",), ("functools", "partial")} and node.args and _attr_chain(node.args[0]):
            self._emit_call(node.args[0], node.args[1:], node.keywords, node.lineno)
            return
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
                    scope=self.current_scope,
                )
            )
            return
        if isinstance(node.func, ast.Call) and _attr_chain(node.func.func) == ("getattr",):
            self._skip_calls.add(id(node.func))
            self._emit_call(
                node.func,
                node.args,
                node.keywords,
                node.lineno,
                parallel=is_parallel,
                parallel_kind=p_kind,
                is_dynamic=True,
                dynamic_reason="dynamic getattr() dispatch",
            )
            return
        if isinstance(node.func, ast.Subscript):
            self._emit_call(
                node.func,
                node.args,
                node.keywords,
                node.lineno,
                parallel=is_parallel,
                parallel_kind=p_kind,
                is_dynamic=True,
                dynamic_reason="dynamic subscript dispatch",
            )
            return
        if chain:
            self._emit_call(
                node.func,
                node.args,
                node.keywords,
                node.lineno,
                parallel=is_parallel,
                parallel_kind=p_kind,
                is_operator_call=self._is_operator_invocation(node, chain),
            )

    def _claim_nested_cmd_calls(self, node: ast.Call) -> None:
        for root in (*node.args, *(kw.value for kw in node.keywords)):
            for sub in ast.walk(root):
                if isinstance(sub, ast.Call) and not _is_operator_call_node(sub, self.uses_airflow):
                    self._cmd_ref_claimed.add(id(sub))

    def _should_scan_cmd_refs(self, node: ast.Call, chain: tuple[str, ...]) -> bool:
        if id(node) in self._cmd_ref_claimed:
            return False
        is_op = self._is_operator_invocation(node, chain)
        if not (is_op or (self.uses_airflow and chain)):
            return False
        if chain and chain[-1] in _DEP_WIRING_CALLS:
            return False
        return is_op or not _contains_operator_call(node, self.uses_airflow)

    def _emit_cmd_refs(self, node: ast.Call, chain: tuple[str, ...]) -> None:
        if not self._should_scan_cmd_refs(node, chain):
            return
        cmd_refs = _extract_cmd_refs(node, self.constants, self.var_cmd_refs, self.uses_airflow)
        if not cmd_refs:
            return
        self._claim_nested_cmd_calls(node)
        arg_nodes: list[ast.AST] = [*node.args, *(kw.value for kw in node.keywords)]
        args_text = _format_arg_list(node.args, node.keywords)
        arg_names = _collect_load_names(arg_nodes)
        sec = self._section(node.lineno)
        for s_ref, m_ref, subcmd, seq_kind in cmd_refs:
            self.calls.append(
                CallSite(
                    callee_expr=s_ref or m_ref,
                    base_name="",
                    attr_chain=(),
                    args_text=args_text,
                    arg_names=arg_names,
                    line=node.lineno,
                    section=sec,
                    script_ref=s_ref,
                    module_ref=m_ref,
                    subcommand=subcmd,
                    col=node.col_offset,
                    seq_kind=seq_kind,
                    scope=self.current_scope,
                )
            )

    def visit_Call(self, node: ast.Call) -> None:
        if id(node) in self._skip_calls:
            return
        art = _detect_artifact(node, self.constants, self._section(node.lineno))
        if art is not None:
            self.artifacts.append(art)

        self._emit_operator_callable_kwargs(node)
        if self._handle_parallel_call(node):
            self.generic_visit(node)
            return

        chain = _attr_chain(node.func)
        self._emit_cmd_refs(node, chain)
        p_kind = self._parallel_tags.get(id(node), "")
        self._visit_call_target(node, bool(p_kind), p_kind)
        self.generic_visit(node)


def _scan_stmts(
    stmts: list[ast.stmt],
    constants: dict[str, str],
    sections: dict[int, str],
    initial_var_classes: dict[str, str] | None = None,
    uses_airflow: bool = False,
    skip_nested_funcs: set[int] | None = None,
    initial_cmd_refs: dict[str, list[tuple[str, str, str, str]]] | None = None,
) -> _BodyScanner:
    scanner = _BodyScanner(
        constants,
        sections,
        initial_var_classes=initial_var_classes,
        uses_airflow=uses_airflow,
        skip_nested_funcs=skip_nested_funcs,
        initial_cmd_refs=initial_cmd_refs,
    )
    for stmt in stmts:
        scanner.visit(stmt)
    return scanner


def _str_template_literal(expr: ast.AST) -> str:
    if (
        isinstance(expr, ast.BinOp)
        and isinstance(expr.op, ast.Mod)
        and isinstance(expr.left, ast.Constant)
        and isinstance(expr.left.value, str)
    ):
        return expr.left.value
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr == "format"
        and isinstance(expr.func.value, ast.Constant)
        and isinstance(expr.func.value.value, str)
    ):
        return expr.func.value.value
    return ""


def _is_str_like_expr(expr: ast.AST, constants: dict[str, str] | None = None) -> bool:
    if (isinstance(expr, ast.Constant) and isinstance(expr.value, str)) or isinstance(
        expr, ast.JoinedStr
    ):
        return True
    if isinstance(expr, ast.Name) and constants and expr.id in constants:
        return True
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        return _is_str_like_expr(expr.left, constants) or _is_str_like_expr(expr.right, constants)
    return bool(_str_template_literal(expr))


def _render_joined_str(expr: ast.JoinedStr, constants: dict[str, str] | None = None) -> str:
    parts: list[str] = []
    for part in expr.values:
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            parts.append(part.value)
        elif isinstance(part, ast.FormattedValue):
            if isinstance(part.value, ast.Constant):
                parts.append(str(part.value.value))
            elif constants and (resolved := _eval_path_expr(part.value, constants)) is not None:
                parts.append(resolved)
            else:
                parts.append(f"{{{_safe_unparse(part.value) or '…'}}}")
    return "".join(parts)


def _render_add_str(expr: ast.BinOp, constants: dict[str, str] | None = None) -> str:
    if not (_is_str_like_expr(expr.left, constants) or _is_str_like_expr(expr.right, constants)):
        return ""
    left = _render_str_expr(expr.left, constants) or f"{{{_safe_unparse(expr.left) or '…'}}}"
    right = _render_str_expr(expr.right, constants) or f"{{{_safe_unparse(expr.right) or '…'}}}"
    return left + right


def _render_str_expr(expr: ast.AST | None, constants: dict[str, str] | None = None) -> str:
    if expr is None:
        return ""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.Name):
        return constants.get(expr.id, "") if constants else ""
    if isinstance(expr, ast.JoinedStr):
        return _render_joined_str(expr, constants)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        return _render_add_str(expr, constants)
    return _str_template_literal(expr)


def _first_str_arg(
    call: ast.Call, kw_name: str = "path", constants: dict[str, str] | None = None
) -> str:
    kw = _kw_arg(call, kw_name)
    if kw is not None:
        return _render_str_expr(kw, constants)
    if call.args:
        return _render_str_expr(call.args[0], constants)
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


def _extract_entrypoint_meta(
    decorators: list[ast.expr],
    uses_airflow: bool = False,
    constants: dict[str, str] | None = None,
) -> tuple[bool, str, str]:
    """Return `(is_cli_or_api, trigger, route_label)` from a function's decorators."""
    for dec in decorators:
        call_node = dec if isinstance(dec, ast.Call) else None
        chain = _attr_chain(dec.func if call_node else dec)
        if not chain:
            continue
        name = chain[-1]
        if name in _HTTP_DECORATORS:
            path = _first_str_arg(call_node, constants=constants) if call_node else ""
            lbl = f"{name.upper()} {path}".strip() if path else name.upper()
            return True, "api", lbl
        if name in _ROUTE_DECORATORS:
            path = _first_str_arg(call_node, constants=constants) if call_node else ""
            verb = _extract_route_methods(call_node) if call_node else "ROUTE"
            lbl = f"{verb} {path}".strip() if path else verb
            return True, "api", lbl
        if name in _CLI_DECORATORS:
            cmd = _first_str_arg(call_node, "name", constants=constants) if call_node else ""
            lbl = f"CLI {cmd}" if cmd else ""
            return True, "cli", lbl
        if name in _LIFECYCLE_DECORATORS:
            evt = _first_str_arg(call_node, "event_type", constants=constants) if call_node else ""
            lbl = f"EVENT {evt}" if evt else "EVENT"
            return True, "lifecycle", lbl
        if name == "dag" and (
            uses_airflow
            or "airflow" in chain
            or (call_node is not None and any(k.arg in _AIRFLOW_DAG_KWARGS for k in call_node.keywords))
        ):
            dag_id = _first_str_arg(call_node, "dag_id", constants=constants) if call_node else ""
            lbl = f"DAG {dag_id}" if dag_id else ""
            return True, "dag", lbl
    return False, "", ""


def _task_decorator_info(
    decorators: list[ast.expr],
    uses_airflow: bool,
    constants: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Return `(airflow_role, explicit_id)` for Airflow `@task` / `@task_group` decorators."""
    for dec in decorators:
        call_node = dec if isinstance(dec, ast.Call) else None
        chain = _attr_chain(dec.func if call_node else dec)
        if not chain:
            continue
        if chain[-1] == "task_group" and (
            uses_airflow or "airflow" in chain or call_node is not None
        ):
            gid = _first_str_arg(call_node, "group_id", constants=constants) if call_node else ""
            return "task_group", gid
        is_task = chain[-1] == "task" or (
            len(chain) >= 2 and chain[-2] == "task" and chain[-1] in _TASK_DECORATOR_FLAVORS
        )
        if is_task and (
            uses_airflow
            or "airflow" in chain
            or (
                call_node is not None
                and any(k.arg in {"task_id", "multiple_outputs", "retries"} for k in call_node.keywords)
            )
        ):
            tid = _first_str_arg(call_node, "task_id", constants=constants) if call_node else ""
            return "task", tid
    return "", ""


def _iter_scope_calls(stmts: list[ast.stmt]) -> list[ast.Call]:
    """Return `ast.Call` nodes in `stmts` without entering nested `def`/`class` bodies."""
    calls: list[ast.Call] = []
    for stmt in _iter_scope_stmts(stmts):
        if isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While)):
            expr = stmt.test if isinstance(stmt, ast.If) else stmt.iter
            calls.extend(n for n in ast.walk(expr) if isinstance(n, ast.Call))
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                calls.extend(n for n in ast.walk(item.context_expr) if isinstance(n, ast.Call))
        elif not isinstance(stmt, ast.Try) and not (
            hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar)
        ):
            calls.extend(n for n in ast.walk(stmt) if isinstance(n, ast.Call))
    return calls


def _has_dag_instantiation(
    stmts: list[ast.stmt], constants: dict[str, str] | None = None
) -> tuple[bool, str]:
    """Return `(True, dag_id)` when `stmts` instantiates an Airflow `DAG(...)`."""
    for call in _iter_scope_calls(stmts):
        if _attr_chain(call.func)[-1:] == ("DAG",):
            return True, _first_str_arg(call, "dag_id", constants=constants)
    return False, ""


def _direct_nested_defs(
    stmts: list[ast.stmt],
) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Collect nested function defs directly in `stmts` (including inside `with`/`if` blocks)."""
    found: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append(stmt)
        elif isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)):
            found.extend(_direct_nested_defs(stmt.body))
            if hasattr(stmt, "orelse") and stmt.orelse:
                found.extend(_direct_nested_defs(stmt.orelse))
        elif isinstance(stmt, ast.Try) or (
            hasattr(ast, "TryStar") and isinstance(stmt, ast.TryStar)
        ):
            found.extend(_direct_nested_defs(stmt.body))
            for handler in stmt.handlers:
                found.extend(_direct_nested_defs(handler.body))
            found.extend(_direct_nested_defs(stmt.orelse))
            found.extend(_direct_nested_defs(stmt.finalbody))
    return found


def _uses_airflow(all_imports: set[str]) -> bool:
    return "airflow" in all_imports


def _build_func_def(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    class_name: str | None,
    constants: dict[str, str],
    sections: dict[int, str],
    module: str = "",
    is_init: bool = False,
    file_var_classes: dict[str, str] | None = None,
    uses_airflow: bool = False,
    qualname_prefix: str = "",
    enclosing_func: str = "",
    initial_cmd_refs: dict[str, list[tuple[str, str, str, str]]] | None = None,
) -> tuple[FuncDef, list[FuncDef]]:
    params, param_text = _extract_params(node.args)
    ret = _safe_unparse(node.returns)
    if qualname_prefix:
        qualname = f"{qualname_prefix}.{node.name}"
    elif class_name:
        qualname = f"{class_name}.{node.name}"
    else:
        qualname = node.name
    sig = f"{qualname}({param_text})" + (f" -> {ret}" if ret else "")
    doc = (ast.get_docstring(node) or "").strip().split("\n\n")[0].strip()
    decs = [_safe_unparse(d) for d in node.decorator_list]
    is_cli_or_api, trigger, route_label = _extract_entrypoint_meta(
        node.decorator_list, uses_airflow=uses_airflow, constants=constants
    )
    airflow_role, airflow_id = _task_decorator_info(
        node.decorator_list, uses_airflow, constants=constants
    )
    if trigger == "dag":
        airflow_role = "dag"
        if not route_label:
            route_label = f"DAG {node.name}"
        airflow_id = route_label.removeprefix("DAG ").strip() or node.name

    dag_inst_ok, dag_inst_id = (
        _has_dag_instantiation(list(node.body), constants=constants)
        if (uses_airflow and class_name is None and not is_cli_or_api and not airflow_role)
        else (False, "")
    )
    allow_nested_tasks = airflow_role in {"dag", "task_group"} or dag_inst_ok
    local_imports, local_mod_imports = _collect_scope_imports(list(node.body), module, is_init)

    nested_out: list[FuncDef] = []
    skip_nested: set[int] = set()
    for child in _direct_nested_defs(list(node.body)):
        c_ep, _, _ = _extract_entrypoint_meta(
            child.decorator_list, uses_airflow=uses_airflow, constants=constants
        )
        c_role, _ = _task_decorator_info(child.decorator_list, uses_airflow, constants=constants)
        if c_ep or (allow_nested_tasks and c_role in {"task", "task_group"}):
            skip_nested.add(id(child))
            c_fn, c_sub = _build_func_def(
                child,
                None,
                constants,
                sections,
                module=module,
                is_init=is_init,
                file_var_classes=file_var_classes,
                uses_airflow=uses_airflow,
                qualname_prefix=qualname,
                enclosing_func=qualname,
                initial_cmd_refs=initial_cmd_refs,
            )
            nested_out.append(c_fn)
            nested_out.extend(c_sub)

    init_vars = {**(file_var_classes or {}), **_param_var_classes(node.args)}
    scanner = _scan_stmts(
        node.body,
        constants,
        sections,
        initial_var_classes=init_vars,
        uses_airflow=uses_airflow,
        skip_nested_funcs=skip_nested,
        initial_cmd_refs=initial_cmd_refs,
    )
    if dag_inst_ok and (
        any(c.is_operator_call for c in scanner.calls)
        or any(n.airflow_role in {"task", "task_group"} for n in nested_out)
        or len(scanner.calls) > 1
    ):
        is_cli_or_api = True
        trigger = "dag"
        airflow_role = "dag"
        airflow_id = dag_inst_id or node.name
        route_label = f"DAG {airflow_id}"

    fn = FuncDef(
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
        local_imports=local_imports,
        local_module_imports=local_mod_imports,
        airflow_role=airflow_role,
        airflow_id=airflow_id,
        enclosing_func=enclosing_func,
    )
    return fn, nested_out


def _build_block_ep(
    kind: str,
    name: str,
    stmts: list[ast.stmt],
    constants: dict[str, str],
    sections: dict[int, str],
    ordered_sections: list[str] | None = None,
    line: int | None = None,
    end_line: int | None = None,
    initial_var_classes: dict[str, str] | None = None,
    uses_airflow: bool = False,
    initial_cmd_refs: dict[str, list[tuple[str, str, str, str]]] | None = None,
) -> EntrypointBlock:
    scanner = _scan_stmts(
        stmts,
        constants,
        sections,
        initial_var_classes=initial_var_classes,
        uses_airflow=uses_airflow,
        initial_cmd_refs=initial_cmd_refs,
    )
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
    module: str = "",
    is_init: bool = False,
    file_var_classes: dict[str, str] | None = None,
    uses_airflow: bool = False,
    initial_cmd_refs: dict[str, list[tuple[str, str, str, str]]] | None = None,
) -> tuple[list[FuncDef], list[EntrypointBlock], list[ast.stmt]]:
    functions: list[FuncDef] = []
    entrypoints: list[EntrypointBlock] = []
    top_stmts: list[ast.stmt] = []

    for idx, stmt in enumerate(tree.body):
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn, nested = _build_func_def(
                stmt,
                None,
                constants,
                sections,
                module=module,
                is_init=is_init,
                file_var_classes=file_var_classes,
                uses_airflow=uses_airflow,
                initial_cmd_refs=initial_cmd_refs,
            )
            functions.append(fn)
            functions.extend(nested)
        elif isinstance(stmt, ast.ClassDef):
            for item in stmt.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    fn, nested = _build_func_def(
                        item,
                        stmt.name,
                        constants,
                        sections,
                        module=module,
                        is_init=is_init,
                        file_var_classes=file_var_classes,
                        uses_airflow=uses_airflow,
                        initial_cmd_refs=initial_cmd_refs,
                    )
                    functions.append(fn)
                    functions.extend(nested)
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
                    initial_var_classes=file_var_classes,
                    uses_airflow=uses_airflow,
                    initial_cmd_refs=initial_cmd_refs,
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
            ordered_sections=ordered_sections,
        )

    is_init = resolved.name == "__init__.py"
    file_doc = (ast.get_docstring(tree) or "").strip().split("\n\n")[0].strip()
    imports, module_imports = _extract_imports(tree, module, is_init)
    all_imports = _collect_all_import_roots(tree)
    uses_airflow = _uses_airflow(all_imports)
    constants = _extract_constants(tree)
    module_cmd_refs = _extract_module_cmd_refs(tree, constants, uses_airflow)
    file_var_classes = _extract_module_var_classes(tree)
    class_bases, class_attr_classes = _extract_class_metadata(tree)
    functions, entrypoints, top_stmts = _collect_body_items(
        tree,
        resolved,
        constants,
        sections,
        module=module,
        is_init=is_init,
        file_var_classes=file_var_classes,
        uses_airflow=uses_airflow,
        initial_cmd_refs=module_cmd_refs,
    )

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
                initial_var_classes=file_var_classes,
                uses_airflow=uses_airflow,
                initial_cmd_refs=module_cmd_refs,
            )
        )
    elif (
        uses_airflow
        and not is_notebook
        and not any(fn.trigger == "dag" for fn in functions)
        and top_stmts
        and (dag_info := _has_dag_instantiation(top_stmts, constants=constants))[0]
    ):
        entrypoints.append(
            _build_block_ep(
                "dag",
                dag_info[1] or resolved.stem,
                top_stmts,
                constants,
                sections,
                ordered_sections=ordered_sections or None,
                initial_var_classes=file_var_classes,
                uses_airflow=True,
                initial_cmd_refs=module_cmd_refs,
            )
        )
    elif (
        not is_notebook
        and not entrypoints
        and not any(fn.is_cli_or_api for fn in functions)
        and top_stmts
    ):
        cand = _build_block_ep(
            "script",
            resolved.name,
            top_stmts,
            constants,
            sections,
            initial_var_classes=file_var_classes,
            uses_airflow=uses_airflow,
            initial_cmd_refs=module_cmd_refs,
        )
        if cand.calls or cand.artifacts:
            script_candidate = cand

    if any(fn.trigger == "dag" for fn in functions) or any(
        ep.kind == "dag" for ep in entrypoints
    ):
        entrypoints = [ep for ep in entrypoints if ep.kind != "main"]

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
        var_classes=file_var_classes,
        class_bases=class_bases,
        class_attr_classes=class_attr_classes,
        ordered_sections=ordered_sections,
    )
