"""Pure Python AST discovery and per-file extraction for code-graph.

No cross-file resolution, no graph derivation, and no HTML. Extracts files,
imports, functions/methods with full signatures, call sites (arguments,
callbacks, and parallel dispatch), value references, Jupytext/comment sections,
Airflow DAGs/tasks/variables/runtime packages, entrypoints, and literal file I/O.
"""

from __future__ import annotations

import ast
import io
import posixpath
import re
import tokenize
from dataclasses import dataclass, field
from pathlib import Path

# Dotfiles/dotdirs are skipped separately via `startswith(".")`.
EXCLUDED_DIRS = frozenset(
    {
        "__pycache__",
        "node_modules",
        "build",
        "dist",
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
    }
)

SOURCE_ROOT_PREFIXES = (
    "src",
    "dags",
    "plugins",
    "include",
    "app",
    "lib",
    "pipelines",
    "workflows",
)
CODE_DEFAULT_DIRS = (
    "src",
    "notebooks/py",
    "dags",
    "plugins",
    "include",
    "app",
    "pipelines",
    "workflows",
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

SQL_KEYWORDS = frozenset({"SELECT", "WITH", "INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER"})
ZONE_KEYS = ("zone", "layer", "catalog", "bucket")
NS_KEYS = ("namespace", "schema", "database", "db")
DS_KEYS = (
    "dataset",
    "table",
    "table_name",
    "table_id",
    "path",
    "filepath",
    "filepath_or_buffer",
    "path_or_buf",
    "uri",
    "location",
    "destination",
)
PART_KEYS = ("partition_by", "partitionBy", "partition_cols", "partitions")
DATASET_KWARGS = frozenset((*ZONE_KEYS, *NS_KEYS, *DS_KEYS, *PART_KEYS, "mode"))

SECRET_TOKENS = (
    "secret",
    "credential",
    "token",
    "password",
    "passwd",
    "private_key",
    "privatekey",
    "api_key",
    "apikey",
    "access_key",
    "ssh_key",
    "id_rsa",
    "id_ed25519",
    "dsn",
    "connection_string",
)

_HTTP_DECORATORS = frozenset(
    {"get", "post", "put", "delete", "patch", "options", "head", "websocket"}
)
_ROUTE_DECORATORS = frozenset({"route", "api_route"})
_CLI_DECORATORS = frozenset({"command", "callback", "group"})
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
        "branch_virtualenv",
        "external_python",
        "sensor",
        "bash",
        "kubernetes",
        "docker",
        "pyspark",
        "sql",
    }
)
CALLABLE_KWARGS = frozenset(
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
NON_CALLABLE_OP_KWARGS = frozenset(
    {"task_id", "dag", "default_args", "task_group", "doc_md", "op_args", "op_kwargs"}
)
PARTIAL_CHAINS = frozenset({("partial",), ("functools", "partial")})
_DEP_WIRING_CALLS = frozenset({"chain", "cross_downstream", "set_downstream", "set_upstream"})
_LOGGING_SKIP_RECEIVERS = frozenset({"logger", "log", "logging", "print"})
_EXTERNAL_EXPAND_RECEIVERS = frozenset({"torch", "tf", "np", "numpy", "df", "x", "t", "tensor"})
_PRAGMA_PREFIXES = ("noqa", "type:", "pylint", "pragma", "todo", "fixme", "note:", "hack:", "xxx:")
_JOIN_PATH_FUNCS = frozenset(
    {("Path",), ("pathlib", "Path"), ("os", "fspath"), ("os", "path", "join")}
)
POOL_CONSTRUCTORS = frozenset({"ThreadPoolExecutor", "ProcessPoolExecutor", "Pool"})
PARALLEL_SUBMIT_METHODS = frozenset(
    {"submit", "starmap", "starmap_async", "apply_async", "imap", "imap_unordered"}
)
MAX_ARG_CHARS = 240
_CELL_RE = re.compile(r"^# %%(?:\s|$)")
_PY_SCRIPT_RE = re.compile(r"([A-Za-z0-9_./\\-]+\.py)(?![\w.])")
_PY_MOD_RE = re.compile(
    r"(?:(?:^|[;&|\s])(?:[^\s;&|]*/)?python(?:\d(?:\.\d+)?)?\s+(?:[^;&|\n]*?\s)?-m\s+"
    r"|(?:^|[;&|\s])uv\s+run\s+(?:[^;&|\n]*?\s)?-m\s+)([A-Za-z_][A-Za-z0-9_.]*)"
)
_MODULE_KWARGS = frozenset({"module", "python_module", "module_name"})
_SUBCMD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_DOTTED_MOD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")
_PATH_SEG_RE = re.compile(r"^[A-Za-z0-9_./:@+-]+$")
SEQ_KIND_PRIORITY = {"scalar": 0, "cmd": 1, "single_seq": 2, "multi": 3}
_BANNER_LINE_RE = re.compile(r"^#\s*[-=*#~]{3,}\s+(.+?)(?:\s+[-=*#~]{3,})?\s*$")
_DIVIDER_RE = re.compile(r"^#\s*([\-=*#~])\1{4,}\s*$")
_BOX_TITLE_RE = re.compile(r"^#\s+([^#=\-*~\s].+?)\s*$")
_REGION_RE = re.compile(r"^#\s*region\s+(.+?)\s*$", re.IGNORECASE)
_ENDREGION_RE = re.compile(r"^#\s*endregion\b", re.IGNORECASE)
_STEP_COMMENT_RE = re.compile(
    r"^#\s*(?:step|stage|phase|part)\s+\d+\s*[:.\-–—]\s*(.+?)\s*$", re.IGNORECASE
)
_ENCODING_RE = re.compile(r"coding[:=]\s*[-\w.]+")
_HEADER_PRAGMA_PREFIXES = (
    *_PRAGMA_PREFIXES,
    "ruff:",
    "flake8:",
    "fmt:",
    "isort:",
    "mypy:",
    "pyright:",
)

# Temporary compatibility aliases (none).


@dataclass(frozen=True)
class ParamInfo:
    """One formal parameter on a function or method."""

    name: str
    kind: str
    annotation: str = ""
    default: str = ""


@dataclass(frozen=True)
class CallbackArg:
    """Static summary of a positional or keyword argument that may pass a callback."""

    kind: str  # "ref" | "lambda" | "none" | "dynamic"
    chain: tuple[str, ...] = ()
    lambda_calls: tuple[CallSite, ...] = ()


@dataclass(frozen=True)
class DataIoCall:
    """Candidate `read_*` / `write_*` / `load_*` / `save_*` call for dataset resolution."""

    mode: str  # "read" | "write"
    via: str
    callee_chain: tuple[str, ...]
    args_text: str
    pos_exprs: tuple[ast.expr, ...]
    kw_exprs: tuple[tuple[str, ast.expr], ...]
    line: int
    section: str = ""


@dataclass(frozen=True)
class ValueRef:
    """Static reference to a symbol/attribute as a value (argument, decorator, alias, default)."""

    chain: tuple[str, ...]


@dataclass(frozen=True)
class AirflowVarAccess:
    """Safe metadata about an Airflow `Variable.get(...)` and accessed config keys."""

    var_name: str
    file_rel: str
    required: bool
    has_default: bool
    default_literal: str | None = None
    key: str = ""


@dataclass(frozen=True)
class PipPackageSpec:
    """One package requirement extracted from an operator's `PIP_PACKAGES` metadata."""

    raw: str
    source: str


@dataclass(frozen=True)
class CallSite:
    """One static call site extracted from a function or entrypoint body."""

    callee_expr: str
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
    pos_cb_args: tuple[CallbackArg, ...] = ()
    kw_cb_args: tuple[tuple[str, CallbackArg], ...] = ()
    has_star_args: bool = False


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
    value_refs: list[ValueRef] = field(default_factory=list)
    data_io_calls: list[DataIoCall] = field(default_factory=list)
    parallel_kinds: tuple[str, ...] = ()
    var_aliases: dict[str, tuple[str, ...]] = field(default_factory=dict)
    local_constants: dict[str, str] = field(default_factory=dict)
    local_list_constants: dict[str, list[str]] = field(default_factory=dict)
    nested_closure_names: frozenset[str] = field(default_factory=frozenset)


@dataclass
class EntrypointBlock:
    """A Jupytext notebook top-level flow, Airflow DAG block, `__main__`, or bare script."""

    kind: str  # "notebook" | "main" | "script" | "dag"
    name: str
    line: int
    calls: list[CallSite] = field(default_factory=list)
    artifacts: list[ArtifactRef] = field(default_factory=list)
    var_classes: dict[str, str] = field(default_factory=dict)
    body_stmts: list[ast.stmt] = field(default_factory=list)
    value_refs: list[ValueRef] = field(default_factory=list)
    data_io_calls: list[DataIoCall] = field(default_factory=list)
    parallel_kinds: tuple[str, ...] = ()
    var_aliases: dict[str, tuple[str, ...]] = field(default_factory=dict)
    local_constants: dict[str, str] = field(default_factory=dict)
    local_list_constants: dict[str, list[str]] = field(default_factory=dict)
    nested_closure_names: frozenset[str] = field(default_factory=frozenset)


@dataclass
class FileInfo:
    """Extracted AST representation of one `.py` file."""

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
    header_comment: str = ""
    import_paths: set[str] = field(default_factory=set)
    list_constants: dict[str, list[str]] = field(default_factory=dict)
    dict_constants: dict[str, dict[str, str | list[str]]] = field(default_factory=dict)
    const_exprs: dict[str, ast.expr] = field(default_factory=dict)
    class_constants: dict[str, dict[str, str | list[str]]] = field(default_factory=dict)
    class_const_exprs: dict[str, dict[str, ast.expr]] = field(default_factory=dict)
    module_value_refs: list[ValueRef] = field(default_factory=list)
    module_var_aliases: dict[str, tuple[str, ...]] = field(default_factory=dict)
    airflow_var_accesses: list[AirflowVarAccess] = field(default_factory=list)
    pip_packages: list[PipPackageSpec] = field(default_factory=list)


def _is_test_path(path: Path, root: Path) -> bool:
    """Return True if `path` looks like a test file or lives under `tests/`/`test/`."""
    try:
        rel = path.relative_to(root)
    except ValueError:
        name = path.name
        return name.startswith("test_") or name.endswith("_test.py")
    if not rel.parts:
        return False
    if any(p in {"tests", "test"} for p in rel.parts[:-1]):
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


def _collect_test_dirs(resolved_root: Path, include_tests: bool) -> list[Path]:
    if not include_tests:
        return []
    out: list[Path] = []
    for name in ("tests", "test"):
        tdir = resolved_root / name
        if tdir.is_dir() and not tdir.is_symlink():
            out.append(tdir)
    return out


def _discover_default(resolved_root: Path, include_tests: bool) -> list[Path]:
    files: set[Path] = set()
    code_defaults = [resolved_root / rel for rel in CODE_DEFAULT_DIRS]
    existing_code = [d for d in code_defaults if d.is_dir() and not d.is_symlink()]
    if existing_code:
        for d in [*existing_code, *_collect_test_dirs(resolved_root, include_tests)]:
            files.update(_walk_py_files(d, resolved_root, include_tests))
        return sorted(files)

    for item in sorted(resolved_root.glob("*.py")):
        if not item.is_symlink() and (include_tests or not _is_test_path(item, resolved_root)):
            files.add(item)
    for pkg in _top_level_packages(resolved_root, include_tests):
        files.update(_walk_py_files(pkg, resolved_root, include_tests))
    for tdir in _collect_test_dirs(resolved_root, include_tests):
        files.update(_walk_py_files(tdir, resolved_root, True))
    return sorted(files)


def discover_files(paths: list[str], root: Path, include_tests: bool = False) -> list[Path]:
    """Discover `.py` files to graph under default source dirs or explicit `paths`."""
    resolved_root = root.resolve()
    if not paths:
        return _discover_default(resolved_root, include_tests)

    files: set[Path] = set()
    for raw in paths:
        candidate = Path(raw)
        raw_target = (resolved_root / candidate) if not candidate.is_absolute() else candidate
        if raw_target.is_symlink():
            continue
        target = raw_target.resolve()
        if target.is_file() and target.suffix == ".py":
            files.add(target)
        elif target.is_dir():
            dir_tests = include_tests or (
                target != resolved_root
                and (target.name in {"tests", "test"} or _is_test_path(target, resolved_root))
            )
            files.update(_walk_py_files(target, resolved_root, dir_tests))
    return sorted(files)


def _rel_label(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _blank_multiline_strings(text: str) -> list[str]:
    """Blank interior lines of multiline strings/f-strings so `# %%` inside strings is ignored."""
    lines = text.splitlines()
    fmid = getattr(tokenize, "FSTRING_MIDDLE", None)
    fend = getattr(tokenize, "FSTRING_END", None)
    try:
        interior: set[int] = set()
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.end[0] <= tok.start[0]:
                continue
            if tok.type == tokenize.STRING or (fend is not None and tok.type == fend):
                interior.update(range(tok.start[0] + 1, tok.end[0] + 1))
            elif fmid is not None and tok.type == fmid:
                end_line = tok.end[0] if tok.end[1] == 0 else tok.end[0] + 1
                interior.update(range(tok.start[0] + 1, end_line))
    except (tokenize.TokenError, IndentationError):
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
            consumed = (
                3
                if (idx0 + 2 < len(cleaned) and _DIVIDER_RE.match(cleaned[idx0 + 2].strip()))
                else 2
            )
            return m_box.group(1).strip(), consumed
    return None, 1


def _extract_comment_sections(cleaned: list[str]) -> dict[int, str]:
    """Extract production comment section headers from a plain `.py` file."""
    sections_by_line: dict[int, str] = {}
    current = ""
    i = 0
    while i < len(cleaned):
        matched, consumed = _match_comment_header(cleaned, i)
        if matched is not None:
            current = matched
        for offset in range(consumed):
            if current and i + offset < len(cleaned):
                sections_by_line[i + offset + 1] = current
        i += consumed
    return sections_by_line


def extract_notebook_sections(text: str, rel_path: str) -> tuple[bool, dict[int, str]]:
    """Detect Jupytext notebook cells or production comment sections and map line numbers."""
    cleaned = _blank_multiline_strings(text)
    has_cells = any(_CELL_RE.match(line) for line in cleaned)
    is_notebook = rel_path.startswith("notebooks/py/") or has_cells
    if not has_cells:
        return is_notebook, _extract_comment_sections(cleaned)

    sections_by_line: dict[int, str] = {}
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
        if current:
            sections_by_line[idx] = current
    return is_notebook, sections_by_line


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


def iter_child_stmt_blocks(stmt: ast.stmt) -> list[list[ast.stmt]]:
    """Return child statement lists inside compound control-flow statements."""
    if isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)):
        blocks = [list(stmt.body)]
        orelse = getattr(stmt, "orelse", None)
        if orelse:
            blocks.append(list(orelse))
        return blocks
    if isinstance(stmt, (ast.Try, ast.TryStar)):
        blocks = [list(stmt.body), *(list(h.body) for h in stmt.handlers)]
        if stmt.orelse:
            blocks.append(list(stmt.orelse))
        if stmt.finalbody:
            blocks.append(list(stmt.finalbody))
        return blocks
    if isinstance(stmt, ast.Match):
        return [list(case.body) for case in stmt.cases]
    return []


def _iter_scope_stmts(stmts: list[ast.stmt]) -> list[ast.stmt]:
    """Yield statements in `stmts` including control-flow blocks, skipping nested defs/classes."""
    out: list[ast.stmt] = []
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        out.append(stmt)
        for block in iter_child_stmt_blocks(stmt):
            out.extend(_iter_scope_stmts(block))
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


def _collect_import_paths(tree: ast.Module) -> set[str]:
    """Collect dotted module/submodule import paths for non-relative imports."""
    paths: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name:
                    paths.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            paths.add(node.module)
            for alias in node.names:
                if alias.name != "*" and alias.name and alias.name[0].islower():
                    paths.add(f"{node.module}.{alias.name}")
    return paths


def _extract_header_comment(text: str) -> str:
    """Return the first meaningful leading comment line from `text`, or empty string."""
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        if not stripped.startswith("#"):
            break
        if stripped.startswith("#!") or _CELL_RE.match(stripped) or _DIVIDER_RE.match(stripped):
            continue
        if _ENCODING_RE.search(stripped):
            continue
        banner = _BANNER_LINE_RE.match(stripped)
        content = banner.group(1).strip() if banner else stripped.lstrip("#").strip()
        if not content or content.lower().startswith(_HEADER_PRAGMA_PREFIXES):
            continue
        if any(ch.isalnum() for ch in content):
            return content
    return ""


def eval_path_expr(
    node: ast.AST,
    constants: dict[str, str],
    class_consts: dict[str, dict[str, str | list[str]]] | None = None,
) -> str | None:
    """Resolve literal strings, `Path(...)`, `a / b`, `Class.ATTR`, and constants into a path."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.Attribute) and class_consts:
        chain = attr_chain(node)
        if len(chain) >= 2:
            val = class_consts.get(".".join(chain[:-1]), {}).get(chain[-1])
            return val if isinstance(val, str) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = eval_path_expr(node.left, constants, class_consts)
        right = eval_path_expr(node.right, constants, class_consts)
        if left is not None and right is not None:
            if not left:
                return right
            if not right:
                return left
            return posixpath.join(left, right)
    if isinstance(node, ast.Call):
        name = attr_chain(node.func)
        if name in _JOIN_PATH_FUNCS and node.args:
            parts = [eval_path_expr(a, constants, class_consts) for a in node.args]
            if all(p is not None for p in parts):
                str_parts = [p for p in parts if p]
                return posixpath.join(*str_parts) if str_parts else ""
    return None


def _eval_joined_literal(
    expr: ast.JoinedStr,
    constants: dict[str, str],
    list_constants: dict[str, list[str]] | None,
    class_consts: dict[str, dict[str, str | list[str]]] | None,
) -> str | None:
    parts: list[str] = []
    for part in expr.values:
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            parts.append(part.value)
        elif isinstance(part, ast.FormattedValue):
            if isinstance(part.value, ast.Constant) and isinstance(part.value.value, (str, int, float, bool)):
                parts.append(str(part.value.value))
            else:
                val = eval_literal_val(part.value, constants, list_constants, class_consts)
                if not isinstance(val, str):
                    return None
                parts.append(val)
        else:
            return None
    return "".join(parts)


def _eval_call_literal(
    node: ast.Call,
    constants: dict[str, str],
    list_constants: dict[str, list[str]] | None,
    class_consts: dict[str, dict[str, str | list[str]]] | None,
) -> str | None:
    if (
        isinstance(node.func, ast.Attribute)
        and node.func.attr == "join"
        and len(node.args) == 1
        and isinstance(node.func.value, ast.Constant)
        and isinstance(node.func.value.value, str)
    ):
        seq = eval_literal_val(node.args[0], constants, list_constants, class_consts)
        if isinstance(seq, list):
            return node.func.value.value.join(seq)
    return eval_path_expr(node, constants, class_consts)


def _eval_add_literal(
    node: ast.BinOp,
    constants: dict[str, str],
    list_constants: dict[str, list[str]] | None,
    class_consts: dict[str, dict[str, str | list[str]]] | None,
) -> str | list[str] | None:
    left = eval_literal_val(node.left, constants, list_constants, class_consts)
    right = eval_literal_val(node.right, constants, list_constants, class_consts)
    if isinstance(left, str) and isinstance(right, str):
        return left + right
    if isinstance(left, list) and isinstance(right, list):
        return left + right
    return None


def eval_literal_val(
    node: ast.AST,
    constants: dict[str, str],
    list_constants: dict[str, list[str]] | None = None,
    class_consts: dict[str, dict[str, str | list[str]]] | None = None,
) -> str | list[str] | None:
    """Resolve literal strings, `Path`, `a + b`, all-literal f-strings, `Class.ATTR`, and string lists."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return constants[node.id] if node.id in constants else (list_constants or {}).get(node.id)
    if isinstance(node, ast.Attribute) and class_consts and len(chain := attr_chain(node)) >= 2:
        return class_consts.get(".".join(chain[:-1]), {}).get(chain[-1])
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Div):
            return eval_path_expr(node, constants, class_consts)
        if isinstance(node.op, ast.Add):
            return _eval_add_literal(node, constants, list_constants, class_consts)
        return None
    if isinstance(node, ast.JoinedStr):
        return _eval_joined_literal(node, constants, list_constants, class_consts)
    if isinstance(node, (ast.List, ast.Tuple)):
        elts = [eval_literal_val(e, constants, list_constants, class_consts) for e in node.elts]
        return elts if all(isinstance(v, str) for v in elts) else None  # type: ignore[return-value]
    if isinstance(node, ast.Call):
        return _eval_call_literal(node, constants, list_constants, class_consts)
    return None


def extract_dict_literal(
    node: ast.Dict,
    constants: dict[str, str],
    list_constants: dict[str, list[str]],
    dict_constants: dict[str, dict[str, str | list[str]]],
    class_consts: dict[str, dict[str, str | list[str]]],
) -> dict[str, str | list[str]]:
    out: dict[str, str | list[str]] = {}
    for k_node, v_node in zip(node.keys, node.values, strict=True):
        if k_node is None:
            if isinstance(v_node, ast.Name) and v_node.id in dict_constants:
                out.update(dict_constants[v_node.id])
            continue
        k_val = eval_literal_val(k_node, constants, list_constants, class_consts)
        if not isinstance(k_val, str):
            continue
        v_val = eval_literal_val(v_node, constants, list_constants, class_consts)
        if v_val is not None:
            out[k_val] = v_val
    return out


def _collect_class_consts(
    cls_node: ast.ClassDef,
    prefix: str,
    constants: dict[str, str],
    list_constants: dict[str, list[str]],
    class_constants: dict[str, dict[str, str | list[str]]],
    class_const_exprs: dict[str, dict[str, ast.expr]],
) -> None:
    cls_key = f"{prefix}.{cls_node.name}" if prefix else cls_node.name
    vals = class_constants.setdefault(cls_key, {})
    exprs = class_const_exprs.setdefault(cls_key, {})
    local_consts = dict(constants)
    for item in cls_node.body:
        if isinstance(item, ast.ClassDef):
            _collect_class_consts(
                item, cls_key, local_consts, list_constants, class_constants, class_const_exprs
            )
            continue
        target: ast.AST | None = None
        value: ast.AST | None = None
        if isinstance(item, ast.Assign) and len(item.targets) == 1:
            target, value = item.targets[0], item.value
        elif isinstance(item, ast.AnnAssign) and item.value is not None:
            target, value = item.target, item.value
        if isinstance(target, ast.Name) and value is not None:
            exprs[target.id] = value
            resolved = eval_literal_val(value, local_consts, list_constants, class_constants)
            if resolved is not None:
                vals[target.id] = resolved
                if isinstance(resolved, str):
                    local_consts[target.id] = resolved


def _extract_rich_constants(
    tree: ast.Module,
) -> tuple[
    dict[str, str],
    dict[str, list[str]],
    dict[str, dict[str, str | list[str]]],
    dict[str, ast.expr],
    dict[str, dict[str, str | list[str]]],
    dict[str, dict[str, ast.expr]],
]:
    """Extract module constants (str, list, dict, raw expr) and class attribute constants."""
    constants: dict[str, str] = {}
    list_constants: dict[str, list[str]] = {}
    dict_constants: dict[str, dict[str, str | list[str]]] = {}
    const_exprs: dict[str, ast.expr] = {}
    class_constants: dict[str, dict[str, str | list[str]]] = {}
    class_const_exprs: dict[str, dict[str, ast.expr]] = {}

    for stmt in tree.body:
        if isinstance(stmt, ast.ClassDef):
            _collect_class_consts(
                stmt, "", constants, list_constants, class_constants, class_const_exprs
            )
            continue
        target: ast.AST | None = None
        value: ast.AST | None = None
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target, value = stmt.targets[0], stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            target, value = stmt.target, stmt.value
        if not isinstance(target, ast.Name) or value is None:
            continue
        const_exprs[target.id] = value
        if isinstance(value, ast.Dict):
            dict_val = extract_dict_literal(
                value, constants, list_constants, dict_constants, class_constants
            )
            if dict_val:
                dict_constants[target.id] = dict_val
            continue
        resolved = eval_literal_val(value, constants, list_constants, class_constants)
        if isinstance(resolved, str):
            constants[target.id] = resolved
        elif isinstance(resolved, list):
            list_constants[target.id] = resolved
    return constants, list_constants, dict_constants, const_exprs, class_constants, class_const_exprs


def _first_non_none_annotation(nodes: tuple[ast.expr, ...] | list[ast.expr]) -> tuple[str, ...]:
    for node in nodes:
        if not (isinstance(node, ast.Constant) and node.value is None) and (
            chain := _annotation_chain(node)
        ):
            return chain
    return ()


def _annotation_chain(ann: ast.AST | None) -> tuple[str, ...]:
    """Extract primary class/type chain from simple, Optional, Union, Annotated, or generic annotations."""
    if ann is None:
        return ()
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        return _first_non_none_annotation((ann.left, ann.right))
    if isinstance(ann, ast.Subscript):
        base = attr_chain(ann.value)
        tail = base[-1] if base else ""
        if tail == "Optional":
            return _annotation_chain(ann.slice)
        if tail == "Annotated" and isinstance(ann.slice, ast.Tuple) and ann.slice.elts:
            return _annotation_chain(ann.slice.elts[0])
        if tail == "Union" and isinstance(ann.slice, ast.Tuple):
            return _first_non_none_annotation(ann.slice.elts)
        return base
    return attr_chain(ann)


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
        rhs = value.value if isinstance(value, ast.Await) else value
        if isinstance(rhs, ast.Call):
            chain = _root_call_chain(rhs)
            if chain and chain[0] != target.id:
                var_classes[target.id] = ".".join(chain)
                continue
        if ann is not None and target.id not in var_classes:
            chain = _annotation_chain(ann)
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
    rhs = value.value if isinstance(value, ast.Await) else value
    if isinstance(rhs, ast.Call):
        chain = _root_call_chain(rhs)
        if chain and chain[:2] != ("self", target.attr):
            attrs[target.attr] = ".".join(chain)
            return
    if ann is not None and target.attr not in attrs:
        chain = _annotation_chain(ann)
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
        class_bases[stmt.name] = [".".join(c) for b in stmt.bases if (c := _annotation_chain(b))]
        attrs: dict[str, str] = {}
        for item in stmt.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                chain = _annotation_chain(item.annotation)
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


def attr_chain(node: ast.AST) -> tuple[str, ...]:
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


def safe_unparse(node: ast.AST | None) -> str:
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def _is_secret_expr(expr: ast.AST) -> bool:
    return not (isinstance(expr, ast.Constant) and expr.value is None) and isinstance(
        expr, (ast.Constant, ast.JoinedStr, ast.BinOp)
    )


def _format_arg_expr_safe(expr: ast.expr) -> str:
    if isinstance(expr, ast.Dict):
        items: list[str] = []
        for k, v in zip(expr.keys, expr.values, strict=True):
            if k is None:
                items.append(f"**{safe_unparse(v)}")
            elif isinstance(k, ast.Constant) and isinstance(k.value, str) and is_secret_name(k.value):
                val = "'***'" if _is_secret_expr(v) else _format_arg_expr_safe(v)
                items.append(f"{k.value!r}: {val}")
            else:
                items.append(f"{safe_unparse(k)}: {_format_arg_expr_safe(v)}")
        return "{" + ", ".join(items) + "}"
    if isinstance(expr, ast.List):
        return "[" + ", ".join(_format_arg_expr_safe(e) for e in expr.elts) + "]"
    if isinstance(expr, ast.Tuple):
        inner = ", ".join(_format_arg_expr_safe(e) for e in expr.elts)
        return f"({inner},)" if len(expr.elts) == 1 else f"({inner})"
    if isinstance(expr, ast.Call):
        return f"{safe_unparse(expr.func)}({_format_arg_items(expr.args, expr.keywords)})"
    return safe_unparse(expr)


def _format_arg_items(args: list[ast.expr], keywords: list[ast.keyword]) -> str:
    parts = [_format_arg_expr_safe(a) for a in args]
    for kw in keywords:
        if kw.arg and is_secret_name(kw.arg) and _is_secret_expr(kw.value):
            val = "'***'"
        else:
            val = _format_arg_expr_safe(kw.value)
        parts.append(f"{kw.arg}={val}" if kw.arg else f"**{val}")
    return ", ".join(p for p in parts if p)


def format_arg_list(args: list[ast.expr], keywords: list[ast.keyword]) -> str:
    inner = _format_arg_items(args, keywords)
    if len(inner) <= MAX_ARG_CHARS:
        return f"({inner})"
    return f"({inner[: MAX_ARG_CHARS - 1]}…)"


def collect_load_names(nodes: list[ast.AST]) -> tuple[str, ...]:
    """Return sorted unique loaded `Name` identifiers referenced across `nodes`."""
    names: set[str] = set()
    for root in nodes:
        for sub in ast.walk(root):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                names.add(sub.id)
    return tuple(sorted(names))


def target_names(target: ast.AST) -> list[str]:
    """Extract assigned identifier names from simple, starred, or unpacked targets."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        out: list[str] = []
        for elt in target.elts:
            out.extend(target_names(elt))
        return out
    if isinstance(target, ast.Starred):
        return target_names(target.value)
    return []


def _safe_param_default(arg_name: str, dflt: ast.expr | None) -> str:
    raw = safe_unparse(dflt)
    if raw and raw != "None" and is_secret_name(arg_name) and dflt is not None and _is_secret_expr(dflt):
        return "'***'"
    return raw


def _extract_params(args: ast.arguments) -> tuple[list[ParamInfo], str]:
    """Convert `ast.arguments` into structured `ParamInfo` list + compact text."""
    params: list[ParamInfo] = []
    text_parts: list[str] = []
    positional = list(args.posonlyargs) + list(args.args)
    pad = len(positional) - len(args.defaults)
    for idx, arg in enumerate(positional):
        default = _safe_param_default(arg.arg, args.defaults[idx - pad]) if idx >= pad else ""
        ann = safe_unparse(arg.annotation)
        params.append(ParamInfo(arg.arg, "positional", ann, default))
        text_parts.append(_fmt_param(arg.arg, ann, default))
        if args.posonlyargs and idx == len(args.posonlyargs) - 1:
            text_parts.append("/")
    if args.vararg:
        ann = safe_unparse(args.vararg.annotation)
        params.append(ParamInfo(args.vararg.arg, "vararg", ann, ""))
        text_parts.append(_fmt_param(f"*{args.vararg.arg}", ann, ""))
    elif args.kwonlyargs:
        text_parts.append("*")
    for arg, dflt in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        default = _safe_param_default(arg.arg, dflt)
        ann = safe_unparse(arg.annotation)
        params.append(ParamInfo(arg.arg, "kwonly", ann, default))
        text_parts.append(_fmt_param(arg.arg, ann, default))
    if args.kwarg:
        ann = safe_unparse(args.kwarg.annotation)
        params.append(ParamInfo(args.kwarg.arg, "kwarg", ann, ""))
        text_parts.append(_fmt_param(f"**{args.kwarg.arg}", ann, ""))
    return params, ", ".join(text_parts)


def _fmt_param(name: str, ann: str, default: str) -> str:
    piece = f"{name}: {ann}" if ann else name
    return f"{piece}={default}" if default else piece


def is_main_guard(node: ast.stmt) -> bool:
    """Return True when `node` is `if __name__ == '__main__':`."""
    if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
        return False
    test = node.test
    if len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq) or len(test.comparators) != 1:
        return False
    left, right = test.left, test.comparators[0]
    return any(
        isinstance(a, ast.Name)
        and a.id == "__name__"
        and isinstance(b, ast.Constant)
        and b.value == "__main__"
        for a, b in ((left, right), (right, left))
    )


def unwrap_partial(expr: ast.AST) -> tuple[ast.expr, list[ast.expr], list[ast.keyword]] | None:
    """Return `(fn_expr, pos_args, keywords)` when `expr` is `partial(fn, ...)`."""
    if (
        isinstance(expr, ast.Call)
        and attr_chain(expr.func) in PARTIAL_CHAINS
        and expr.args
    ):
        return expr.args[0], list(expr.args[1:]), list(expr.keywords)
    return None


def is_operator_call(node: ast.Call, uses_airflow: bool) -> bool:
    chain = attr_chain(node.func)
    if not chain:
        return False
    if kw_arg(node, "task_id") is not None:
        return True
    return uses_airflow and chain[-1].endswith(("Operator", "Sensor"))


def extract_op_callable_args(node: ast.Call) -> tuple[list[ast.expr], list[ast.keyword]]:
    op_args_node = kw_arg(node, "op_args")
    op_kwargs_node = kw_arg(node, "op_kwargs")
    op_args = list(op_args_node.elts) if isinstance(op_args_node, (ast.List, ast.Tuple)) else []
    op_kwargs: list[ast.keyword] = []
    if isinstance(op_kwargs_node, ast.Dict):
        for k, v in zip(op_kwargs_node.keys, op_kwargs_node.values, strict=True):
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                op_kwargs.append(ast.keyword(arg=k.value, value=v))
    return op_args, op_kwargs


def unwrap_taskflow_call(
    call: ast.Call, constants: dict[str, str] | None = None
) -> tuple[str, int, bool, str, str, list[ast.expr], list[ast.keyword], list[ast.Call]]:
    """Peel `.expand`/`.expand_kwargs`, `.partial`, and `.override` wrappers from `call`.

    Returns `(callee_expr, line, parallel, parallel_kind, override_tid, args, kws, peeled_calls)`.
    """
    cur: ast.AST = call
    parallel = False
    p_kind = ""
    override_tid = ""
    pos_args: list[ast.expr] = []
    kws: list[ast.keyword] = []
    peeled: list[ast.Call] = []

    while isinstance(cur, ast.Call):
        if isinstance(cur.func, ast.Attribute) and cur.func.attr in {"expand", "expand_kwargs"}:
            parallel = True
            p_kind = "airflow.expand"
            pos_args = [*cur.args, *pos_args]
            kws = [*cur.keywords, *kws]
            cur = cur.func.value
            if isinstance(cur, ast.Call):
                peeled.append(cur)
            continue
        if isinstance(cur.func, ast.Attribute) and cur.func.attr == "partial" and cur is not call:
            pos_args = [*cur.args, *pos_args]
            kws = [*cur.keywords, *kws]
            cur = cur.func.value
            if isinstance(cur, ast.Call):
                peeled.append(cur)
            continue
        if (
            isinstance(cur.func, ast.Call)
            and isinstance(cur.func.func, ast.Attribute)
            and cur.func.func.attr == "override"
        ):
            peeled.append(cur.func)
            override_tid = override_tid or first_str_arg(cur.func, "task_id", constants=constants)
            pos_args = [*cur.args, *pos_args]
            kws = [*cur.keywords, *kws]
            cur = cur.func.func.value
            continue
        if (
            isinstance(cur.func, ast.Attribute)
            and cur.func.attr == "override"
            and cur is not call
        ):
            override_tid = override_tid or first_str_arg(cur, "task_id", constants=constants)
            cur = cur.func.value
            if isinstance(cur, ast.Call):
                peeled.append(cur)
            continue
        break

    if cur is call:
        chain = attr_chain(call.func)
        return ".".join(chain), call.lineno, False, "", "", list(call.args), list(call.keywords), []

    chain = attr_chain(cur)
    if not chain:
        return "", call.lineno, False, "", "", list(call.args), list(call.keywords), []
    if cur is call.func:
        pos_args = [*call.args, *pos_args]
        kws = [*call.keywords, *kws]
    return ".".join(chain), call.lineno, parallel, p_kind, override_tid, pos_args, kws, peeled


class _CmdRefExtractor:
    """Extract static Python script/module command targets inside Airflow operator calls."""

    def __init__(
        self,
        constants: dict[str, str],
        var_refs: dict[str, list[tuple[str, str, str, str]]],
        uses_airflow: bool,
        class_constants: dict[str, dict[str, str | list[str]]] | None = None,
    ) -> None:
        self.constants = constants
        self.var_refs = var_refs
        self.uses_airflow = uses_airflow
        self.class_constants = class_constants

    def joined_str_token(self, expr: ast.JoinedStr) -> str:
        parts: list[str] = []
        for val_node in expr.values:
            if isinstance(val_node, ast.Constant) and isinstance(val_node.value, str):
                parts.append(val_node.value)
            elif isinstance(val_node, ast.FormattedValue):
                resolved = eval_path_expr(val_node.value, self.constants)
                parts.append(resolved if resolved is not None else " ")
        return "".join(parts)

    def str_tokens(self, expr: ast.AST) -> list[str]:
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return [expr.value]
        if isinstance(expr, ast.Name):
            return [self.constants[expr.id]] if expr.id in self.constants else []
        if isinstance(expr, ast.Attribute) and self.class_constants:
            val = eval_literal_val(expr, self.constants, class_consts=self.class_constants)
            return [val] if isinstance(val, str) else []
        if (isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div)) or isinstance(expr, ast.Call):
            val = eval_path_expr(expr, self.constants)
            return [val] if val is not None else []
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            left = self.str_tokens(expr.left)
            right = self.str_tokens(expr.right)
            is_scalar_l = not isinstance(expr.left, (ast.List, ast.Tuple, ast.Set))
            is_scalar_r = not isinstance(expr.right, (ast.List, ast.Tuple, ast.Set))
            if is_scalar_l and is_scalar_r and len(left) == 1 and len(right) == 1:
                return [left[0] + right[0]]
            return [*left, *right]
        if isinstance(expr, ast.JoinedStr):
            return [self.joined_str_token(expr)]
        if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
            return [tok for elt in expr.elts for tok in self.str_tokens(elt)]
        if isinstance(expr, ast.Dict):
            return [tok for v in expr.values for tok in self.str_tokens(v)]
        return []

    @staticmethod
    def _subcmd_after(text: str, pos: int) -> str:
        rest = text[pos:].lstrip()
        if not rest:
            return ""
        tok = rest.split(None, 1)[0]
        return tok if (_SUBCMD_RE.match(tok) and not tok.endswith(".py")) else ""

    @staticmethod
    def _is_python_runner_tok(tok: str) -> bool:
        base = tok.replace("\\", "/").rsplit("/", 1)[-1].lower()
        return base.startswith("python") or base in {"uv", "run", "poetry", "pipenv"}

    def _collect_seq_refs(self, seq: ast.List | ast.Tuple) -> list[tuple[str, str, str]]:
        items = [
            toks[0] if len(toks := self.str_tokens(elt)) == 1 else ""
            for elt in seq.elts
        ]
        found: list[tuple[str, str, str]] = []
        for idx, tok in enumerate(items):
            if (
                tok == "-m"
                and idx >= 1
                and any(self._is_python_runner_tok(items[p]) for p in range(max(0, idx - 3), idx))
                and idx + 1 < len(items)
                and _DOTTED_MOD_RE.match(items[idx + 1])
            ):
                sub = (
                    items[idx + 2]
                    if (
                        idx + 2 < len(items)
                        and _SUBCMD_RE.match(items[idx + 2])
                        and not items[idx + 2].endswith(".py")
                    )
                    else ""
                )
                found.append(("", items[idx + 1], sub))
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
                found.append((m.group(1).replace("\\", "/"), "", sub))
        return found

    def _regex_refs(self, text: str, seq_kind: str = "scalar") -> list[tuple[str, str, str, str]]:
        found: list[tuple[str, str, str, str]] = []
        for m in _PY_SCRIPT_RE.finditer(text):
            found.append((m.group(1).replace("\\", "/"), "", self._subcmd_after(text, m.end()), seq_kind))
        for m in _PY_MOD_RE.finditer(text):
            found.append(("", m.group(1), "", seq_kind))
        return found

    def _join_helper_path_refs(self, call: ast.Call) -> list[tuple[str, str, str, str]]:
        found: list[tuple[str, str, str, str]] = []
        segs: list[str] = []
        for arg in call.args:
            toks = self.str_tokens(arg)
            tok = toks[0].strip() if len(toks) == 1 else ""
            is_bare_py = bool(tok and "/" not in tok and "\\" not in tok and _PY_SCRIPT_RE.fullmatch(tok))
            is_seg = bool(tok and not tok.startswith("-") and not tok.endswith(".py") and _PATH_SEG_RE.match(tok))
            if segs and is_bare_py:
                prefix = "/".join(s.rstrip("/") for s in segs if s.rstrip("/"))
                if prefix:
                    found.append((f"{prefix}/{tok}", "", "", "scalar"))
                segs.clear()
            elif is_seg:
                segs.append(tok)
            else:
                segs.clear()
        return found

    def _seq_expr_refs(self, expr: ast.List | ast.Tuple | ast.Set) -> list[tuple[str, str, str, str]]:
        seq_hits = (
            [(s, m, sub, "cmd") for s, m, sub in self._collect_seq_refs(expr)]
            if isinstance(expr, (ast.List, ast.Tuple))
            else []
        )
        elt_hits: list[tuple[str, str, str, str]] = []
        ref_elts = 0
        for elt in expr.elts:
            if sub_hits := self.expr_refs(elt):
                ref_elts += 1
                elt_hits.extend(sub_hits)
        combined = [*seq_hits, *elt_hits]
        if not combined:
            return []
        distinct_keys = {(s, m) for s, m, _, _ in combined}
        if ref_elts >= 2 or len(distinct_keys) >= 2:
            tag = "multi"
        elif len(expr.elts) == 1 and ref_elts == 1 and not any(m for _, m, _, _ in seq_hits):
            tag = "single_seq"
        else:
            tag = "cmd"
        return [(s, m, sub, "multi" if sk == "multi" else tag) for s, m, sub, sk in combined]

    def call_refs(self, expr: ast.Call, *, is_root: bool) -> list[tuple[str, str, str, str]]:
        if not is_root and is_operator_call(expr, self.uses_airflow):
            return []
        found: list[tuple[str, str, str, str]] = []
        if not is_root:
            val = eval_path_expr(expr, self.constants)
            if val is not None and (hits := self._regex_refs(val)):
                return hits
            found.extend(self._join_helper_path_refs(expr))
        if isinstance(expr.func, ast.Attribute):
            found.extend(self.expr_refs(expr.func.value))
        for arg in expr.args:
            found.extend(self.expr_refs(arg))
        for kw in expr.keywords:
            if kw.arg in _MODULE_KWARGS:
                toks = self.str_tokens(kw.value)
                if len(toks) == 1 and _DOTTED_MOD_RE.match(toks[0].strip()):
                    found.append(("", toks[0].strip(), "", "scalar"))
            found.extend(self.expr_refs(kw.value))
        return found

    def _binop_refs(self, expr: ast.BinOp) -> list[tuple[str, str, str, str]]:
        if isinstance(expr.op, ast.Mod):
            return [*self.expr_refs(expr.left), *self.expr_refs(expr.right)]
        if isinstance(expr.op, (ast.Div, ast.Add)):
            for text in self.str_tokens(expr):
                if hits := self._regex_refs(text):
                    return hits
            return [*self.expr_refs(expr.left), *self.expr_refs(expr.right)]
        return []

    def _comp_refs(
        self, expr: ast.ListComp | ast.SetComp | ast.GeneratorExp
    ) -> list[tuple[str, str, str, str]]:
        found = self.expr_refs(expr.elt)
        for comp in expr.generators:
            found.extend(self.expr_refs(comp.iter))
        if not found:
            return []
        tag = "multi" if len({(s, m) for s, m, _, _ in found}) >= 2 else "single_seq"
        return [(s, m, sub, "multi" if sk == "multi" else tag) for s, m, sub, sk in found]

    def _joined_str_refs(self, expr: ast.JoinedStr) -> list[tuple[str, str, str, str]]:
        found = self._regex_refs(self.joined_str_token(expr))
        for vn in expr.values:
            if isinstance(vn, ast.FormattedValue):
                found.extend(self.expr_refs(vn.value))
        return found

    def expr_refs(self, expr: ast.AST) -> list[tuple[str, str, str, str]]:
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return self._regex_refs(expr.value)
        if isinstance(expr, ast.Name):
            return (
                self._regex_refs(self.constants[expr.id])
                if expr.id in self.constants
                else list(self.var_refs.get(expr.id, ()))
            )
        if isinstance(expr, ast.Attribute) and self.class_constants:
            val = eval_literal_val(expr, self.constants, class_consts=self.class_constants)
            return self._regex_refs(val) if isinstance(val, str) else []
        if isinstance(expr, ast.JoinedStr):
            return self._joined_str_refs(expr)
        if isinstance(expr, ast.BinOp):
            return self._binop_refs(expr)
        if isinstance(expr, ast.Call):
            return self.call_refs(expr, is_root=False)
        if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
            return self._seq_expr_refs(expr)
        if isinstance(expr, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            return self._comp_refs(expr)
        if isinstance(expr, ast.Dict):
            return [ref for v in expr.values for ref in self.expr_refs(v)]
        if isinstance(expr, ast.IfExp):
            return [*self.expr_refs(expr.body), *self.expr_refs(expr.orelse)]
        return []

    @staticmethod
    def dedup(found: list[tuple[str, str, str, str]]) -> list[tuple[str, str, str, str]]:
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
                if SEQ_KIND_PRIORITY.get(seq_kind, 99) < SEQ_KIND_PRIORITY.get(prev_kind, 99)
                else prev_kind
            )
            dedup[key] = (best_sub, best_kind)
        return [(s_ref, m_ref, sub, sk) for (s_ref, m_ref), (sub, sk) in dedup.items()]


def _contains_operator_call(node: ast.Call, uses_airflow: bool) -> bool:
    for root in (*node.args, *(kw.value for kw in node.keywords)):
        for sub in ast.walk(root):
            if isinstance(sub, ast.Call) and is_operator_call(sub, uses_airflow):
                return True
    return False


def _extract_module_cmd_refs(
    tree: ast.Module,
    constants: dict[str, str],
    uses_airflow: bool,
    class_constants: dict[str, dict[str, str | list[str]]] | None = None,
) -> dict[str, list[tuple[str, str, str, str]]]:
    if not uses_airflow:
        return {}
    var_refs: dict[str, list[tuple[str, str, str, str]]] = {}
    extractor = _CmdRefExtractor(constants, var_refs, True, class_constants=class_constants)
    for stmt in tree.body:
        target: ast.AST | None = None
        value: ast.AST | None = None
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target, value = stmt.targets[0], stmt.value
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            target, value = stmt.target, stmt.value
        if not isinstance(target, ast.Name) or value is None:
            continue
        if isinstance(value, ast.Call) and is_operator_call(value, True):
            continue
        refs = _CmdRefExtractor.dedup(extractor.expr_refs(value))
        if refs:
            var_refs[target.id] = refs
    return var_refs


def kw_arg(call: ast.Call, name: str) -> ast.expr | None:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return None


def _is_write_open_mode(call: ast.Call, constants: dict[str, str], mode_pos: int = 1) -> str:
    mode_expr = call.args[mode_pos] if len(call.args) > mode_pos else kw_arg(call, "mode")
    mode_val = eval_literal_val(mode_expr, constants) if mode_expr is not None else None
    if isinstance(mode_val, str) and any(ch in mode_val for ch in ("w", "a", "x", "+")):
        return "write"
    return "read"


def _first_kw(call: ast.Call, keys: tuple[str, ...]) -> ast.expr | None:
    for k in keys:
        if (val := kw_arg(call, k)) is not None:
            return val
    return None


def _receiver_artifact_path(
    chain: tuple[str, ...], method: str, call: ast.Call
) -> tuple[ast.expr | None, str]:
    kw_path = _first_kw(call, ("file", "f", "filename", "filepath"))
    if method in LOAD_FUNCS:
        return (call.args[0] if call.args else kw_path), "read"
    if chain[-2] in {"np", "numpy"} and method == "save":
        return (call.args[0] if call.args else kw_path), "write"
    if method in SAVE_SECOND_ARG_FUNCS:
        return (call.args[1] if len(call.args) >= 2 else kw_path), "write"
    if method in SAVE_FIRST_ARG_FUNCS:
        return (call.args[0] if call.args else kw_path), "write"
    return None, ""


def _detect_artifact(call: ast.Call, constants: dict[str, str], section: str) -> ArtifactRef | None:
    """Extract literal read/write file I/O from `call`, if present."""
    chain = attr_chain(call.func)
    if not chain and not isinstance(call.func, ast.Attribute):
        return None
    method = chain[-1] if chain else call.func.attr  # type: ignore[union-attr]
    mode = ""
    path_expr: ast.expr | None = None

    if len(chain) == 1 and method == "open":
        path_expr = call.args[0] if call.args else kw_arg(call, "file")
        mode = _is_write_open_mode(call, constants, mode_pos=1)
    elif method == "open" and isinstance(call.func, ast.Attribute):
        path_expr = call.func.value
        mode = _is_write_open_mode(call, constants, mode_pos=0)
    elif method in READ_METHODS:
        path_expr = (
            call.args[0]
            if call.args
            else _first_kw(call, ("filepath_or_buffer", "path_or_buf", "path", "io"))
        )
        mode = "read"
    elif method in WRITE_METHODS:
        path_expr = (
            call.args[0]
            if call.args
            else _first_kw(call, ("path_or_buf", "path", "fname", "excel_writer"))
        )
        mode = "write"
    elif method in PATH_READ_METHODS | PATH_WRITE_METHODS and isinstance(call.func, ast.Attribute):
        path_expr = call.func.value
        mode = "read" if method in PATH_READ_METHODS else "write"
    elif len(chain) >= 2 and chain[-2] in LOAD_RECEIVERS:
        path_expr, mode = _receiver_artifact_path(chain, method, call)

    if path_expr is None or not mode:
        return None
    resolved = eval_path_expr(path_expr, constants)
    if not resolved or not _looks_like_path(resolved):
        return None
    if is_inline_sql(resolved, method):
        return None
    if chain:
        via = ".".join(chain)
    else:
        root = _root_call_chain(call.func.value)  # type: ignore[union-attr]
        via = ".".join((*root, method)) if root else method
    return ArtifactRef(
        path=resolved.replace("\\", "/"),
        mode=mode,
        via=via,
        line=call.lineno,
        section=section,
    )


def is_inline_sql(text: str, via: str) -> bool:
    """Return True if `text` is an inline SQL query rather than a `.sql` file or dataset."""
    method = via.rsplit(".", 1)[-1]
    stripped = text.lstrip()
    if not stripped:
        return True
    first_tok = stripped.split(None, 1)[0].upper()
    if first_tok in SQL_KEYWORDS and len(stripped) > len(first_tok) and stripped[len(first_tok)].isspace():
        return True
    return method == "read_sql" and not stripped.lower().endswith(".sql")


def _looks_like_path(text: str) -> bool:
    if "\n" in text or "\r" in text:
        return False
    stripped = text.lstrip()
    if not stripped:
        return False
    first_tok = stripped.split(None, 1)[0].upper()
    if first_tok in SQL_KEYWORDS and len(stripped) > len(first_tok) and stripped[len(first_tok)].isspace():
        return False
    return "/" in text or "\\" in text or "." in Path(text).name


def _extract_delayed_calls(
    node: ast.Call,
) -> list[tuple[ast.Call, ast.expr, list[ast.expr], list[ast.keyword], int]]:
    """Extract `(delayed_call, fn_expr, args, keywords, line)` from `Parallel(...)(...)`."""
    results: list[tuple[ast.Call, ast.expr, list[ast.expr], list[ast.keyword], int]] = []
    for arg in node.args:
        for sub in ast.walk(arg):
            if (
                isinstance(sub, ast.Call)
                and isinstance(sub.func, ast.Call)
                and attr_chain(sub.func.func)[-1:] == ("delayed",)
                and sub.func.args
            ):
                results.append((sub, sub.func.args[0], sub.args, sub.keywords, sub.lineno))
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
        chain = attr_chain(cur.func)
        if chain:
            return chain
        if isinstance(cur.func, ast.Attribute) and isinstance(cur.func.value, ast.Call):
            cur = cur.func.value
            continue
        return ()
    return ()


def param_var_classes(args: ast.arguments) -> dict[str, str]:
    classes: dict[str, str] = {}
    all_args = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    if args.vararg:
        all_args.append(args.vararg)
    if args.kwarg:
        all_args.append(args.kwarg)
    for arg in all_args:
        chain = _annotation_chain(arg.annotation)
        if chain:
            classes[arg.arg] = ".".join(chain)
    return classes


def _is_pool_receiver(name: str, pool_vars: dict[str, str]) -> bool:
    low = name.lower()
    return name in pool_vars or "pool" in low or "executor" in low


def is_secret_name(text: str) -> bool:
    """Return True if an identifier, key, or filename contains a secret-like token."""
    low = text.lower()
    return any(tok in low for tok in SECRET_TOKENS)


def _kw_from_list(keywords: list[ast.keyword], name: str) -> ast.expr | None:
    for kw in keywords:
        if kw.arg == name:
            return kw.value
    return None


def _op_args_from_kws(keywords: list[ast.keyword]) -> tuple[list[ast.expr], list[ast.keyword]]:
    op_args_node = _kw_from_list(keywords, "op_args")
    op_kwargs_node = _kw_from_list(keywords, "op_kwargs")
    op_args = list(op_args_node.elts) if isinstance(op_args_node, (ast.List, ast.Tuple)) else []
    op_kwargs: list[ast.keyword] = []
    if isinstance(op_kwargs_node, ast.Dict):
        for k, v in zip(op_kwargs_node.keys, op_kwargs_node.values, strict=True):
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                op_kwargs.append(ast.keyword(arg=k.value, value=v))
    return op_args, op_kwargs


class BodyScanner(ast.NodeVisitor):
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
        self.data_io_calls: list[DataIoCall] = []
        self.var_classes: dict[str, str] = dict(initial_var_classes or {})
        self.var_cmd_refs: dict[str, list[tuple[str, str, str, str]]] = dict(
            initial_cmd_refs or {}
        )
        self.pool_vars: dict[str, str] = {}
        self.parallel_kinds: set[str] = set()
        self.var_aliases: dict[str, tuple[str, ...]] = {}
        self.local_list_constants: dict[str, list[str]] = {}
        self.nested_closure_names: set[str] = set()
        self.uses_airflow = uses_airflow
        self.current_scope = current_scope
        self._skip_nested_funcs: set[int] = set(skip_nested_funcs or ())
        self._skip_calls: set[int] = set()
        self._cmd_ref_claimed: set[int] = set()
        self._parallel_tags: dict[int, str] = {}

    def _visit_nested_def(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if id(node) in self._skip_nested_funcs:
            return
        self.nested_closure_names.add(node.name)
        p_vars = param_var_classes(node.args)
        merged_vars = {**self.var_classes, **p_vars}
        child_scope = f"{self.current_scope}.{node.name}" if self.current_scope else node.name
        child = BodyScanner(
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
        self.data_io_calls.extend(child.data_io_calls)
        self.parallel_kinds.update(child.parallel_kinds)
        self.var_classes.update({k: v for k, v in child.var_classes.items() if k not in p_vars})
        self.var_aliases.update(child.var_aliases)
        self.constants.update(child.constants)
        self.local_list_constants.update(child.local_list_constants)
        self.pool_vars.update(child.pool_vars)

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
        if isinstance(value, ast.Call) and is_operator_call(value, True):
            return
        extractor = _CmdRefExtractor(self.constants, self.var_cmd_refs, True)
        refs = _CmdRefExtractor.dedup(extractor.expr_refs(value))
        if not refs:
            return
        self.var_cmd_refs[name] = refs
        if isinstance(value, (ast.List, ast.Tuple, ast.Set, ast.ListComp, ast.SetComp)):
            for sub in ast.walk(value):
                if isinstance(sub, ast.Call) and not is_operator_call(sub, True):
                    self._cmd_ref_claimed.add(id(sub))

    def _record_binding(self, target: ast.AST, value: ast.AST | None, ann: ast.AST | None) -> None:
        if not isinstance(target, ast.Name):
            return
        if value is not None:
            lit_val = eval_literal_val(value, self.constants, self.local_list_constants)
            if isinstance(lit_val, str):
                self.constants[target.id] = lit_val
            elif isinstance(lit_val, list):
                self.local_list_constants[target.id] = lit_val
            self._record_alias_binding(target.id, value)
            self._record_cmd_ref_binding(target.id, value)
            rhs = value.value if isinstance(value, ast.Await) else value
            if isinstance(rhs, ast.Call) and (chain := _root_call_chain(rhs)):
                if chain[0] != target.id:
                    self.var_classes[target.id] = ".".join(chain)
                if chain[-1] in POOL_CONSTRUCTORS:
                    self.pool_vars[target.id] = chain[-1]
                    self.parallel_kinds.add(chain[-1])
        if ann is not None and target.id not in self.var_classes and (chain := _annotation_chain(ann)):
            self.var_classes[target.id] = ".".join(chain)

    def _record_alias_binding(self, target_name: str, value: ast.AST) -> None:
        if (alias_chain := attr_chain(value)) and alias_chain[0] != target_name:
            self.var_aliases[target_name] = alias_chain
        elif (
            (unwrapped := unwrap_partial(value))
            and (p_chain := attr_chain(unwrapped[0]))
            and p_chain[0] != target_name
        ):
            self.var_aliases[target_name] = p_chain

    def _build_callback_arg(self, expr: ast.expr) -> CallbackArg:
        if isinstance(expr, ast.Constant) and expr.value is None:
            return CallbackArg("none")
        if unwrapped := unwrap_partial(expr):
            p_chain = attr_chain(unwrapped[0])
            return CallbackArg("ref", p_chain) if p_chain else CallbackArg("dynamic")
        if chain := attr_chain(expr):
            return CallbackArg("ref", chain)
        if isinstance(expr, ast.Lambda):
            child = BodyScanner(
                self.constants,
                self.sections,
                initial_var_classes=self.var_classes,
                uses_airflow=self.uses_airflow,
                skip_nested_funcs=self._skip_nested_funcs,
                initial_cmd_refs=self.var_cmd_refs,
                current_scope="<lambda>",
            )
            child.visit(ast.Expr(value=expr.body))
            return CallbackArg("lambda", lambda_calls=tuple(child.calls))
        return CallbackArg("dynamic")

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
                and key_node.value in CALLABLE_KWARGS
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
        is_operator_call: bool = False,
        col: int = 0,
        is_callable_ref: bool = False,
        chain_override: tuple[str, ...] | None = None,
    ) -> None:
        chain = chain_override if chain_override is not None else attr_chain(target_expr)
        callee_expr = ".".join(chain) if chain else safe_unparse(target_expr)
        arg_nodes: list[ast.AST] = [*args, *(kw.value for kw in keywords)]
        capture_cbs = not is_callable_ref and not is_operator_call and not is_dynamic
        pos_cbs = tuple(self._build_callback_arg(a) for a in args) if capture_cbs else ()
        kw_cbs = (
            tuple((kw.arg, self._build_callback_arg(kw.value)) for kw in keywords if kw.arg)
            if capture_cbs
            else ()
        )
        has_star = any(isinstance(a, ast.Starred) for a in args) or any(
            kw.arg is None for kw in keywords
        )
        self.calls.append(
            CallSite(
                callee_expr=callee_expr,
                attr_chain=chain,
                args_text=format_arg_list(args, keywords),
                arg_names=collect_load_names(arg_nodes),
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
                pos_cb_args=pos_cbs,
                kw_cb_args=kw_cbs,
                has_star_args=has_star,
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
                    elt, line, op_args=op_args, op_kwargs=op_kwargs, col=col, is_callable_ref=is_callable_ref
                )
            return
        if (unwrapped := unwrap_partial(expr)) and attr_chain(unwrapped[0]):
            self._skip_calls.add(id(expr))
            fn_expr, p_args, p_kws = unwrapped
            self._emit_call(
                fn_expr,
                [*p_args, *(op_args or ())],
                [*p_kws, *(op_kwargs or ())],
                line,
                col=col,
                is_callable_ref=is_callable_ref,
            )
            return
        if attr_chain(expr):
            self._emit_call(
                expr,
                list(op_args or ()),
                list(op_kwargs or ()),
                line,
                col=col,
                is_callable_ref=is_callable_ref,
            )

    def _emit_kws_callables(
        self, keywords: list[ast.keyword], line: int, col: int, is_op: bool
    ) -> None:
        op_args, op_kwargs = _op_args_from_kws(keywords)
        for kw in keywords:
            if kw.arg in CALLABLE_KWARGS:
                extra = (op_args, op_kwargs) if kw.arg == "python_callable" else (None, None)
                self._emit_callable_expr(kw.value, line, op_args=extra[0], op_kwargs=extra[1], col=col)
            elif is_op and kw.arg and kw.arg not in NON_CALLABLE_OP_KWARGS:
                if (unwrapped := unwrap_partial(kw.value)) and attr_chain(unwrapped[0]):
                    self._emit_callable_expr(
                        kw.value, line, op_args=op_args, op_kwargs=op_kwargs, col=col, is_callable_ref=True
                    )
                elif attr_chain(kw.value):
                    self._emit_call(kw.value, [], [], line, col=col, is_callable_ref=True)

    def _handle_taskflow_wrapper(
        self, node: ast.Call, is_parallel: bool, p_kind: str
    ) -> bool:
        callee_expr, _, wrap_par, wrap_pkind, _, wrap_args, wrap_kws, peeled = unwrap_taskflow_call(
            node, self.constants
        )
        if not callee_expr or (not wrap_par and not peeled):
            return False
        if wrap_par and not peeled:
            recv = callee_expr.split(".", 1)[0]
            if not self.uses_airflow or recv in _EXTERNAL_EXPAND_RECEIVERS:
                return False
        for p_call in peeled:
            self._skip_calls.add(id(p_call))
        chain = tuple(callee_expr.split("."))
        is_op = bool(
            _kw_from_list(wrap_kws, "task_id") is not None
            or (self.uses_airflow and chain[-1].endswith(("Operator", "Sensor")))
        )
        if is_op:
            self._emit_kws_callables(wrap_kws, node.lineno, node.col_offset, is_op)
        self._emit_call(
            node.func,
            wrap_args,
            wrap_kws,
            node.lineno,
            parallel=wrap_par or is_parallel,
            parallel_kind=wrap_pkind or p_kind,
            is_operator_call=is_op,
            chain_override=chain,
        )
        return True

    def _handle_pool_call(self, node: ast.Call, chain: tuple[str, ...]) -> bool:
        if not (
            len(chain) >= 2
            and chain[-1] in (*PARALLEL_SUBMIT_METHODS, "map")
            and _is_pool_receiver(chain[-2], self.pool_vars)
            and node.args
        ):
            return False
        pool_name = self.pool_vars.get(chain[-2], chain[-2])
        p_kind = f"{pool_name}.{chain[-1]}"
        self.parallel_kinds.add(p_kind)
        first = node.args[0]
        if (unwrapped := unwrap_partial(first)) and attr_chain(unwrapped[0]):
            self._skip_calls.add(id(first))
            fn_expr, p_args, p_kws = unwrapped
            self._emit_call(
                fn_expr,
                [*p_args, *node.args[1:]],
                [*p_kws, *node.keywords],
                node.lineno,
                parallel=True,
                parallel_kind=p_kind,
            )
            return True
        if attr_chain(first):
            self._emit_call(
                first,
                list(node.args[1:]),
                list(node.keywords),
                node.lineno,
                parallel=True,
                parallel_kind=p_kind,
            )
            return True
        if isinstance(first, ast.Lambda):
            for sub in ast.walk(first.body):
                if isinstance(sub, ast.Call):
                    self._parallel_tags[id(sub)] = p_kind
        return False

    def _handle_parallel_call(self, node: ast.Call) -> bool:
        if isinstance(node.func, ast.Call) and attr_chain(node.func.func)[-1:] == ("Parallel",):
            self.parallel_kinds.add("joblib.Parallel")
            self._skip_calls.add(id(node.func))
            for d_call, fn_expr, args, keywords, line in _extract_delayed_calls(node):
                self._emit_call(
                    fn_expr, args, keywords, line, parallel=True, parallel_kind="joblib.Parallel"
                )
                self._skip_calls.add(id(d_call))
                self._skip_calls.add(id(d_call.func))
            return True

        chain = attr_chain(node.func)
        if chain and chain[-1] in POOL_CONSTRUCTORS:
            self.parallel_kinds.add(chain[-1])
        if self._handle_pool_call(node, chain):
            return True
        if chain in (("asyncio", "gather"), ("gather",), ("asyncio", "create_task"), ("create_task",)):
            tag = f"asyncio.{chain[-1]}"
            self.parallel_kinds.add(tag)
            for inner in _collect_gather_calls(node):
                self._parallel_tags[id(inner)] = tag
        return False

    def _visit_call_target(self, node: ast.Call, is_parallel: bool, p_kind: str) -> None:
        if self._handle_taskflow_wrapper(node, is_parallel, p_kind):
            return
        if (unwrapped := unwrap_partial(node)) and attr_chain(unwrapped[0]):
            self._emit_call(
                unwrapped[0],
                unwrapped[1],
                unwrapped[2],
                node.lineno,
                parallel=is_parallel,
                parallel_kind=p_kind,
            )
            return
        if (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Call)
            and (root := _root_call_chain(node.func.value))
        ):
            self._emit_call(
                node.func,
                node.args,
                node.keywords,
                node.lineno,
                parallel=is_parallel,
                parallel_kind=p_kind,
                chain_override=(*root, node.func.attr),
            )
            return
        if isinstance(node.func, ast.Call) and attr_chain(node.func.func) == ("getattr",):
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
        if attr_chain(node.func):
            self._emit_call(
                node.func,
                node.args,
                node.keywords,
                node.lineno,
                parallel=is_parallel,
                parallel_kind=p_kind,
                is_operator_call=is_operator_call(node, self.uses_airflow),
            )

    def _claim_nested_cmd_calls(self, node: ast.Call) -> None:
        for root in (*node.args, *(kw.value for kw in node.keywords)):
            for sub in ast.walk(root):
                if isinstance(sub, ast.Call) and not is_operator_call(sub, self.uses_airflow):
                    self._cmd_ref_claimed.add(id(sub))

    def _should_scan_cmd_refs(self, node: ast.Call, chain: tuple[str, ...]) -> bool:
        if id(node) in self._cmd_ref_claimed or not chain:
            return False
        is_op = is_operator_call(node, self.uses_airflow)
        if not is_op and (not self.uses_airflow or chain[-1] in _DEP_WIRING_CALLS):
            return False
        if not is_op and (
            chain[0] in _LOGGING_SKIP_RECEIVERS
            or (len(chain) >= 2 and chain[-2] in _LOGGING_SKIP_RECEIVERS)
        ):
            return False
        return is_op or not _contains_operator_call(node, self.uses_airflow)

    def _emit_cmd_refs(self, node: ast.Call, chain: tuple[str, ...]) -> None:
        if not self._should_scan_cmd_refs(node, chain):
            return
        extractor = _CmdRefExtractor(self.constants, self.var_cmd_refs, self.uses_airflow)
        cmd_refs = _CmdRefExtractor.dedup(extractor.call_refs(node, is_root=True))
        if not cmd_refs:
            return
        self._claim_nested_cmd_calls(node)
        arg_nodes: list[ast.AST] = [*node.args, *(kw.value for kw in node.keywords)]
        args_text = format_arg_list(node.args, node.keywords)
        arg_names = collect_load_names(arg_nodes)
        sec = self._section(node.lineno)
        for s_ref, m_ref, subcmd, seq_kind in cmd_refs:
            self.calls.append(
                CallSite(
                    callee_expr=s_ref or m_ref,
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

    def _maybe_record_data_io(
        self, node: ast.Call, chain: tuple[str, ...], art: ArtifactRef | None
    ) -> None:
        eff_chain = chain
        if not eff_chain and isinstance(node.func, ast.Attribute):
            root = _root_call_chain(node.func.value)
            eff_chain = (*root, node.func.attr) if root else (node.func.attr,)
        if not eff_chain:
            return
        method = eff_chain[-1]
        is_load_recv = len(eff_chain) >= 2 and eff_chain[-2] in LOAD_RECEIVERS and method in (
            LOAD_FUNCS | SAVE_SECOND_ARG_FUNCS | SAVE_FIRST_ARG_FUNCS | {"save"}
        )
        is_std_io = (len(eff_chain) == 1 and method == "open") or method in (READ_METHODS | WRITE_METHODS)
        is_rw_prefix = method.startswith(("read_", "write_", "load_", "save_")) and method not in (
            PATH_READ_METHODS | PATH_WRITE_METHODS
        )
        if not (is_load_recv or is_std_io or is_rw_prefix):
            return
        if art is not None and not any(kw.arg in DATASET_KWARGS for kw in node.keywords if kw.arg):
            return
        mode = (
            "write"
            if (
                method.startswith(("write_", "save_"))
                or method in (WRITE_METHODS | SAVE_SECOND_ARG_FUNCS | SAVE_FIRST_ARG_FUNCS | {"save"})
                or (
                    method == "open"
                    and _is_write_open_mode(node, self.constants, mode_pos=1 if len(eff_chain) == 1 else 0)
                    == "write"
                )
            )
            else "read"
        )
        self.data_io_calls.append(
            DataIoCall(
                mode=mode,
                via=".".join(eff_chain),
                callee_chain=eff_chain,
                args_text=format_arg_list(node.args, node.keywords),
                pos_exprs=tuple(node.args),
                kw_exprs=tuple((kw.arg, kw.value) for kw in node.keywords if kw.arg),
                line=node.lineno,
                section=self._section(node.lineno),
            )
        )

    def visit_Call(self, node: ast.Call) -> None:
        if id(node) in self._skip_calls:
            self.generic_visit(node)
            return
        chain = attr_chain(node.func)
        art = _detect_artifact(node, self.constants, self._section(node.lineno))
        if art is not None:
            self.artifacts.append(art)
        self._maybe_record_data_io(node, chain, art)

        self._emit_kws_callables(
            node.keywords, node.lineno, node.col_offset, is_operator_call(node, self.uses_airflow)
        )
        if self._handle_parallel_call(node):
            self.generic_visit(node)
            return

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
) -> BodyScanner:
    scanner = BodyScanner(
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


def _render_str_expr(expr: ast.AST | None, constants: dict[str, str] | None = None) -> str:
    if expr is None:
        return ""
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.Name):
        return constants.get(expr.id, "") if constants else ""
    if isinstance(expr, ast.JoinedStr):
        parts: list[str] = []
        for part in expr.values:
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                parts.append(part.value)
            elif isinstance(part, ast.FormattedValue):
                resolved = eval_path_expr(part.value, constants or {})
                parts.append(resolved if resolved is not None else f"{{{safe_unparse(part.value) or '…'}}}")
        return "".join(parts)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        left = _render_str_expr(expr.left, constants)
        right = _render_str_expr(expr.right, constants)
        if not left and not right:
            return ""
        return (left or f"{{{safe_unparse(expr.left) or '…'}}}") + (
            right or f"{{{safe_unparse(expr.right) or '…'}}}"
        )
    return _str_template_literal(expr)


def first_str_arg(
    call: ast.Call, kw_name: str = "path", constants: dict[str, str] | None = None
) -> str:
    """Return rendered string argument by `kw_name` or first positional arg of `call`."""
    kw = kw_arg(call, kw_name)
    if kw is not None:
        return _render_str_expr(kw, constants)
    return _render_str_expr(call.args[0], constants) if call.args else ""


def _extract_route_methods(call: ast.Call) -> str:
    kw = kw_arg(call, "methods")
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
        chain = attr_chain(dec.func if call_node else dec)
        if not chain:
            continue
        name = chain[-1]
        if name in _HTTP_DECORATORS:
            path = first_str_arg(call_node, constants=constants) if call_node else ""
            return True, "api", f"{name.upper()} {path}".strip() if path else name.upper()
        if name in _ROUTE_DECORATORS:
            path = first_str_arg(call_node, constants=constants) if call_node else ""
            verb = _extract_route_methods(call_node) if call_node else "ROUTE"
            return True, "api", f"{verb} {path}".strip() if path else verb
        if name in _CLI_DECORATORS:
            cmd = first_str_arg(call_node, "name", constants=constants) if call_node else ""
            return True, "cli", f"CLI {cmd}" if cmd else ""
        if name in _LIFECYCLE_DECORATORS:
            evt = first_str_arg(call_node, "event_type", constants=constants) if call_node else ""
            return True, "lifecycle", f"EVENT {evt}" if evt else "EVENT"
        if name == "dag" and (
            uses_airflow
            or "airflow" in chain
            or (call_node is not None and any(k.arg in _AIRFLOW_DAG_KWARGS for k in call_node.keywords))
        ):
            dag_id = first_str_arg(call_node, "dag_id", constants=constants) if call_node else ""
            return True, "dag", f"DAG {dag_id}" if dag_id else ""
    return False, "", ""


def _task_decorator_info(
    decorators: list[ast.expr],
    uses_airflow: bool,
    constants: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Return `(airflow_role, explicit_id)` for Airflow `@task` / `@task_group` decorators."""
    for dec in decorators:
        call_node = dec if isinstance(dec, ast.Call) else None
        chain = attr_chain(dec.func if call_node else dec)
        if not chain:
            continue
        if chain[-1] == "task_group" and (
            uses_airflow or "airflow" in chain or call_node is not None
        ):
            gid = first_str_arg(call_node, "group_id", constants=constants) if call_node else ""
            return "task_group", gid
        is_task = chain[-1] == "task" or (
            len(chain) >= 2 and chain[-2] == "task" and chain[-1] in _TASK_DECORATOR_FLAVORS
        )
        has_task_kw = call_node is not None and any(
            k.arg in {"task_id", "multiple_outputs", "retries"} for k in call_node.keywords
        )
        if is_task and (uses_airflow or "airflow" in chain or has_task_kw):
            tid = first_str_arg(call_node, "task_id", constants=constants) if call_node else ""
            return "task", tid
    return "", ""


def _iter_scope_calls(stmts: list[ast.stmt]) -> list[ast.Call]:
    """Return `ast.Call` nodes in `stmts` without entering nested `def`/`class` bodies."""
    calls: list[ast.Call] = []
    for stmt in _iter_scope_stmts(stmts):
        if isinstance(stmt, (ast.If, ast.While)):
            calls.extend(n for n in ast.walk(stmt.test) if isinstance(n, ast.Call))
        elif isinstance(stmt, (ast.For, ast.AsyncFor)):
            calls.extend(n for n in ast.walk(stmt.iter) if isinstance(n, ast.Call))
        elif isinstance(stmt, ast.Match):
            calls.extend(n for n in ast.walk(stmt.subject) if isinstance(n, ast.Call))
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                calls.extend(n for n in ast.walk(item.context_expr) if isinstance(n, ast.Call))
        elif not isinstance(stmt, (ast.Try, ast.TryStar)):
            calls.extend(n for n in ast.walk(stmt) if isinstance(n, ast.Call))
    return calls


def _has_dag_instantiation(
    stmts: list[ast.stmt], constants: dict[str, str] | None = None
) -> tuple[bool, str]:
    """Return `(True, dag_id)` when `stmts` instantiates an Airflow `DAG(...)`."""
    for call in _iter_scope_calls(stmts):
        if attr_chain(call.func)[-1:] == ("DAG",):
            return True, first_str_arg(call, "dag_id", constants=constants)
    return False, ""


def _direct_nested_defs(
    stmts: list[ast.stmt],
) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Collect nested function defs directly in `stmts` (including compound control-flow blocks)."""
    found: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append(stmt)
        else:
            for block in iter_child_stmt_blocks(stmt):
                found.extend(_direct_nested_defs(block))
    return found


def _collect_call_value_refs(
    expr: ast.Call, out: list[ValueRef], *, skip_top_call_func: bool
) -> None:
    if skip_top_call_func:
        if isinstance(expr.func, ast.Attribute) and not attr_chain(expr.func):
            _collect_expr_value_refs(expr.func.value, out, skip_top_call_func=True)
        elif not isinstance(expr.func, (ast.Name, ast.Attribute)):
            _collect_expr_value_refs(expr.func, out, skip_top_call_func=True)
    else:
        _collect_expr_value_refs(expr.func, out, skip_top_call_func=False)
    for arg in expr.args:
        _collect_expr_value_refs(arg, out, skip_top_call_func=False)
    for kw in expr.keywords:
        _collect_expr_value_refs(kw.value, out, skip_top_call_func=False)


def _collect_expr_value_refs(
    expr: ast.AST | None, out: list[ValueRef], *, skip_top_call_func: bool = True
) -> None:
    """Collect maximal Load `Name`/`Attribute` chains referenced as values in `expr`."""
    if expr is None:
        return
    if isinstance(expr, ast.Call):
        _collect_call_value_refs(expr, out, skip_top_call_func=skip_top_call_func)
        return
    if isinstance(expr, (ast.Name, ast.Attribute)):
        if isinstance(getattr(expr, "ctx", ast.Load()), ast.Load) and (chain := attr_chain(expr)):
            out.append(ValueRef(chain))
            return
        if isinstance(expr, ast.Attribute):
            _collect_expr_value_refs(expr.value, out, skip_top_call_func=True)
        return
    if isinstance(expr, ast.Lambda):
        for d in (*expr.args.defaults, *(x for x in expr.args.kw_defaults if x is not None)):
            _collect_expr_value_refs(d, out, skip_top_call_func=False)
        _collect_expr_value_refs(expr.body, out, skip_top_call_func=False)
        return
    for child in ast.iter_child_nodes(expr):
        if not isinstance(child, (ast.expr_context, ast.operator, ast.unaryop, ast.boolop, ast.cmpop)):
            _collect_expr_value_refs(child, out, skip_top_call_func=isinstance(child, ast.Call))


def _collect_target_load_refs(target: ast.AST, out: list[ValueRef]) -> None:
    if isinstance(target, ast.Subscript):
        _collect_expr_value_refs(target.value, out, skip_top_call_func=True)
        _collect_expr_value_refs(target.slice, out, skip_top_call_func=False)
    elif isinstance(target, ast.Attribute):
        _collect_expr_value_refs(target.value, out, skip_top_call_func=True)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            _collect_target_load_refs(elt, out)
    elif isinstance(target, ast.Starred):
        _collect_target_load_refs(target.value, out)


def _collect_fn_header_refs(
    fn_node: ast.FunctionDef | ast.AsyncFunctionDef, out: list[ValueRef]
) -> None:
    for dec in fn_node.decorator_list:
        _collect_expr_value_refs(dec, out, skip_top_call_func=False)
    for d in (*fn_node.args.defaults, *(x for x in fn_node.args.kw_defaults if x is not None)):
        _collect_expr_value_refs(d, out, skip_top_call_func=False)


def _collect_stmt_value_refs(
    stmts: list[ast.stmt], skip_nested_funcs: set[int], out: list[ValueRef]
) -> None:
    for stmt in stmts:
        if isinstance(stmt, ast.ClassDef):
            continue
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if id(stmt) not in skip_nested_funcs:
                _collect_fn_header_refs(stmt, out)
                _collect_stmt_value_refs(list(stmt.body), skip_nested_funcs, out)
            continue
        if isinstance(stmt, ast.Assign):
            for tgt in stmt.targets:
                _collect_target_load_refs(tgt, out)
            _collect_expr_value_refs(stmt.value, out, skip_top_call_func=True)
        elif isinstance(stmt, ast.AnnAssign):
            _collect_target_load_refs(stmt.target, out)
            if stmt.value is not None:
                _collect_expr_value_refs(stmt.value, out, skip_top_call_func=True)
        elif isinstance(stmt, ast.AugAssign):
            _collect_target_load_refs(stmt.target, out)
            _collect_expr_value_refs(stmt.value, out, skip_top_call_func=True)
        elif isinstance(stmt, (ast.Expr, ast.Return, ast.Assert, ast.Raise)):
            for child in ast.iter_child_nodes(stmt):
                _collect_expr_value_refs(child, out, skip_top_call_func=isinstance(child, ast.Call))
        else:
            _collect_compound_value_refs(stmt, skip_nested_funcs, out)


def _collect_compound_value_refs(
    stmt: ast.stmt, skip_nested_funcs: set[int], out: list[ValueRef]
) -> None:
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        for item in stmt.items:
            _collect_expr_value_refs(item.context_expr, out, skip_top_call_func=True)
    elif isinstance(stmt, (ast.For, ast.AsyncFor)):
        _collect_expr_value_refs(stmt.iter, out, skip_top_call_func=True)
    elif isinstance(stmt, (ast.If, ast.While)):
        _collect_expr_value_refs(stmt.test, out, skip_top_call_func=True)
    elif isinstance(stmt, ast.Match):
        _collect_expr_value_refs(stmt.subject, out, skip_top_call_func=True)
        for case in stmt.cases:
            if case.guard is not None:
                _collect_expr_value_refs(case.guard, out, skip_top_call_func=True)
    for block in iter_child_stmt_blocks(stmt):
        _collect_stmt_value_refs(block, skip_nested_funcs, out)


def _safe_literal_repr(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float, bool, type(None))):
        return repr(node.value)
    if (
        isinstance(node, (ast.List, ast.Tuple))
        and len(node.elts) <= 6
        and all(
            isinstance(e, ast.Constant) and isinstance(e.value, (str, int, float, bool, type(None)))
            for e in node.elts
        )
    ):
        return safe_unparse(node) or None
    if isinstance(node, ast.Dict) and not node.keys:
        return "{}"
    return None


def _unwrap_var_get_call(
    expr: ast.AST | None, constants: dict[str, str]
) -> tuple[str, bool, str | None] | None:
    if (
        isinstance(expr, ast.Call)
        and attr_chain(expr.func) in {("json", "loads"), ("ast", "literal_eval"), ("literal_eval",)}
        and expr.args
    ):
        expr = expr.args[0]
    if not isinstance(expr, ast.Call):
        return None
    chain = attr_chain(expr.func)
    if len(chain) < 2 or chain[-2:] != ("Variable", "get"):
        return None
    key_node = expr.args[0] if expr.args else kw_arg(expr, "key")
    if key_node is None:
        return None
    var_name = eval_literal_val(key_node, constants)
    if not isinstance(var_name, str) or not var_name:
        return None
    def_node = expr.args[1] if len(expr.args) >= 2 else kw_arg(expr, "default_var")
    raw_def = _safe_literal_repr(def_node)
    hide = is_secret_name(var_name) or (raw_def is not None and is_secret_name(raw_def))
    return var_name, def_node is not None, None if hide else raw_def


class _AirflowVarVisitor(ast.NodeVisitor):
    """Collect `Variable.get(...)` key accesses in one lexical scope without descending into defs."""

    def __init__(
        self,
        file_rel: str,
        constants: dict[str, str],
        var_map: dict[str, tuple[str, bool, str | None]],
        seen_gets: dict[str, tuple[bool, str | None]],
        out: list[AirflowVarAccess],
    ) -> None:
        self.file_rel = file_rel
        self.constants = constants
        self.var_map = var_map
        self.seen_gets = seen_gets
        self.out = out

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        return None

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        return None

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        return None

    def _bound_var_info(self, expr: ast.AST) -> tuple[str, bool, str | None] | None:
        return self.var_map.get(expr.id) if isinstance(expr, ast.Name) else _unwrap_var_get_call(expr, self.constants)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        v_info = self._bound_var_info(node.value)
        if v_info is not None and isinstance(k := eval_literal_val(node.slice, self.constants), str) and k:
            self.out.append(AirflowVarAccess(v_info[0], self.file_rel, True, False, None, k))
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if (info := _unwrap_var_get_call(node, self.constants)) is not None:
            self.seen_gets.setdefault(info[0], (info[1], info[2]))
        if isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            v_info = self._bound_var_info(node.func.value)
            k_node = node.args[0] if node.args else kw_arg(node, "key")
            if v_info is not None and k_node is not None:
                k = eval_literal_val(k_node, self.constants)
                if isinstance(k, str) and k:
                    def_node = node.args[1] if len(node.args) >= 2 else kw_arg(node, "default")
                    raw_def = _safe_literal_repr(def_node) if def_node is not None else "None"
                    hide = (
                        is_secret_name(v_info[0])
                        or is_secret_name(k)
                        or (raw_def is not None and is_secret_name(raw_def))
                    )
                    self.out.append(
                        AirflowVarAccess(v_info[0], self.file_rel, False, True, None if hide else raw_def, k)
                    )
        self.generic_visit(node)


def _visit_stmt_own_var_exprs(stmt: ast.stmt, visitor: _AirflowVarVisitor) -> None:
    if isinstance(stmt, (ast.If, ast.While)):
        visitor.visit(stmt.test)
    elif isinstance(stmt, (ast.For, ast.AsyncFor)):
        visitor.visit(stmt.iter)
    elif isinstance(stmt, ast.Match):
        visitor.visit(stmt.subject)
    elif isinstance(stmt, (ast.With, ast.AsyncWith)):
        for item in stmt.items:
            visitor.visit(item.context_expr)
    elif not iter_child_stmt_blocks(stmt):
        visitor.visit(stmt)


def _scan_var_scope(
    stmts: list[ast.stmt],
    file_rel: str,
    constants: dict[str, str],
    inherited: dict[str, tuple[str, bool, str | None]],
    seen_gets: dict[str, tuple[bool, str | None]],
    out: list[AirflowVarAccess],
) -> None:
    var_map = dict(inherited)
    visitor = _AirflowVarVisitor(file_rel, constants, var_map, seen_gets, out)
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _scan_var_scope(list(stmt.body), file_rel, constants, var_map, seen_gets, out)
            continue
        if isinstance(stmt, ast.ClassDef):
            for item in stmt.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    _scan_var_scope(list(item.body), file_rel, constants, var_map, seen_gets, out)
            continue
        if (
            isinstance(stmt, ast.Assign)
            and len(stmt.targets) == 1
            and isinstance(stmt.targets[0], ast.Name)
            and (info := _unwrap_var_get_call(stmt.value, constants))
        ):
            var_map[stmt.targets[0].id] = info
        elif (
            isinstance(stmt, ast.AnnAssign)
            and stmt.value is not None
            and isinstance(stmt.target, ast.Name)
            and (info := _unwrap_var_get_call(stmt.value, constants))
        ):
            var_map[stmt.target.id] = info
        _visit_stmt_own_var_exprs(stmt, visitor)
        for block in iter_child_stmt_blocks(stmt):
            _scan_var_scope(block, file_rel, constants, var_map, seen_gets, out)


def _extract_airflow_variables(
    tree: ast.Module, file_rel: str, constants: dict[str, str], uses_airflow: bool
) -> list[AirflowVarAccess]:
    """Detect Airflow `Variable.get(...)` accesses and safe key/default metadata."""
    if not uses_airflow:
        return []
    out: list[AirflowVarAccess] = []
    seen_gets: dict[str, tuple[bool, str | None]] = {}
    _scan_var_scope(list(tree.body), file_rel, constants, {}, seen_gets, out)
    keyed_vars = {acc.var_name for acc in out if acc.key}
    for var_name, (has_def, def_lit) in seen_gets.items():
        if var_name not in keyed_vars:
            out.append(AirflowVarAccess(var_name, file_rel, not has_def, has_def, def_lit, ""))
    return out


def _append_pip_val(val: object, rel_path: str, out: list[PipPackageSpec]) -> None:
    if isinstance(val, str) and val.strip():
        out.append(PipPackageSpec(val.strip(), rel_path))
    elif isinstance(val, list):
        for item in val:
            if isinstance(item, str) and item.strip():
                out.append(PipPackageSpec(item.strip(), rel_path))


def _extract_operator_pip_packages(
    tree: ast.Module,
    rel_path: str,
    constants: dict[str, str],
    list_constants: dict[str, list[str]],
    dict_constants: dict[str, dict[str, str | list[str]]],
    class_constants: dict[str, dict[str, str | list[str]]],
    uses_airflow: bool,
) -> list[PipPackageSpec]:
    """Extract `PIP_PACKAGES` / `pip_packages` metadata from Airflow operator calls."""
    if not uses_airflow:
        return []
    out: list[PipPackageSpec] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        is_op = is_operator_call(node, True) or any(
            kw.arg in {"metadata", "pip_packages", "properties", "conf"} for kw in node.keywords
        )
        if not is_op:
            continue
        for kw in node.keywords:
            if kw.arg == "pip_packages":
                _append_pip_val(
                    eval_literal_val(kw.value, constants, list_constants, class_constants),
                    rel_path,
                    out,
                )
            elif kw.arg in {"metadata", "properties", "conf"}:
                d_val: dict[str, str | list[str]] = {}
                if isinstance(kw.value, ast.Name) and kw.value.id in dict_constants:
                    d_val = dict_constants[kw.value.id]
                elif isinstance(kw.value, ast.Dict):
                    d_val = extract_dict_literal(
                        kw.value, constants, list_constants, dict_constants, class_constants
                    )
                for k, v in d_val.items():
                    if "pip_packages" in k.lower() or "pip.packages" in k.lower():
                        _append_pip_val(v, rel_path, out)
    return out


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
    ret = safe_unparse(node.returns)
    qualname = f"{qualname_prefix}.{node.name}" if qualname_prefix else (
        f"{class_name}.{node.name}" if class_name else node.name
    )
    sig = f"{qualname}({param_text})" + (f" -> {ret}" if ret else "")
    doc = (ast.get_docstring(node) or "").strip().split("\n\n")[0].strip()
    decs = [safe_unparse(d) for d in node.decorator_list]
    is_cli_or_api, trigger, route_label = _extract_entrypoint_meta(
        node.decorator_list, uses_airflow=uses_airflow, constants=constants
    )
    airflow_role, airflow_id = _task_decorator_info(
        node.decorator_list, uses_airflow, constants=constants
    )
    if trigger == "dag":
        airflow_role = "dag"
        route_label = route_label or f"DAG {node.name}"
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

    init_vars = {**(file_var_classes or {}), **param_var_classes(node.args)}
    scanner = _scan_stmts(
        node.body,
        constants,
        sections,
        initial_var_classes=init_vars,
        uses_airflow=uses_airflow,
        skip_nested_funcs=skip_nested,
        initial_cmd_refs=initial_cmd_refs,
    )
    value_refs: list[ValueRef] = []
    _collect_fn_header_refs(node, value_refs)
    _collect_stmt_value_refs(list(node.body), skip_nested, value_refs)
    if dag_inst_ok and (
        any(c.is_operator_call for c in scanner.calls)
        or any(n.airflow_role in {"task", "task_group"} for n in nested_out)
        or len(scanner.calls) > 1
    ):
        is_cli_or_api, trigger, airflow_role = True, "dag", "dag"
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
        value_refs=value_refs,
        data_io_calls=scanner.data_io_calls,
        parallel_kinds=tuple(sorted(scanner.parallel_kinds)),
        var_aliases=scanner.var_aliases,
        local_constants=scanner.constants,
        local_list_constants=scanner.local_list_constants,
        nested_closure_names=frozenset(scanner.nested_closure_names),
    )
    return fn, nested_out


def _build_block_ep(
    kind: str,
    name: str,
    stmts: list[ast.stmt],
    constants: dict[str, str],
    sections: dict[int, str],
    line: int | None = None,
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
    value_refs: list[ValueRef] = []
    _collect_stmt_value_refs(stmts, set(), value_refs)
    start_ln = line if line is not None else stmts[0].lineno
    return EntrypointBlock(
        kind=kind,
        name=name,
        line=start_ln,
        calls=scanner.calls,
        artifacts=scanner.artifacts,
        var_classes=scanner.var_classes,
        body_stmts=list(stmts),
        value_refs=value_refs,
        data_io_calls=scanner.data_io_calls,
        parallel_kinds=tuple(sorted(scanner.parallel_kinds)),
        var_aliases=scanner.var_aliases,
        local_constants=scanner.constants,
        local_list_constants=scanner.local_list_constants,
        nested_closure_names=frozenset(scanner.nested_closure_names),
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
        elif is_main_guard(stmt):
            assert isinstance(stmt, ast.If)
            entrypoints.append(
                _build_block_ep(
                    "main",
                    f"{resolved.stem}.__main__",
                    list(stmt.body),
                    constants,
                    sections,
                    line=stmt.lineno,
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


def _extract_module_var_aliases(stmts: list[ast.stmt]) -> dict[str, tuple[str, ...]]:
    aliases: dict[str, tuple[str, ...]] = {}
    for stmt in _iter_scope_stmts(stmts):
        target: ast.AST | None = None
        value: ast.AST | None = None
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            target, value = stmt.targets[0], stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            target, value = stmt.target, stmt.value
        if isinstance(target, ast.Name) and value is not None:
            if (chain := attr_chain(value)) and chain[0] != target.id:
                aliases[target.id] = chain
            elif (
                (unwrapped := unwrap_partial(value))
                and (p_chain := attr_chain(unwrapped[0]))
                and p_chain[0] != target.id
            ):
                aliases[target.id] = p_chain
    return aliases


def _collect_module_value_refs(tree: ast.Module, top_stmts: list[ast.stmt]) -> list[ValueRef]:
    refs: list[ValueRef] = []
    _collect_stmt_value_refs(top_stmts, set(), refs)
    for cls_stmt in tree.body:
        if isinstance(cls_stmt, ast.ClassDef):
            for node in (*cls_stmt.decorator_list, *cls_stmt.bases, *(kw.value for kw in cls_stmt.keywords)):
                _collect_expr_value_refs(node, refs, skip_top_call_func=False)
            method_ids = {
                id(item)
                for item in cls_stmt.body
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            _collect_stmt_value_refs(list(cls_stmt.body), method_ids, refs)
    return refs


def parse_file(path: Path, root: Path) -> FileInfo:
    """Parse one `.py` file into a `FileInfo` without raising on read/syntax errors."""
    resolved = path.resolve()
    rel_path = _rel_label(resolved, root.resolve())
    module, short_module = _module_names(rel_path)

    try:
        with tokenize.open(resolved) as fh:
            text = fh.read()
    except (OSError, UnicodeError, SyntaxError) as exc:
        return FileInfo(rel_path, module, short_module, False, parse_error=str(exc))

    is_notebook, sections = extract_notebook_sections(text, rel_path)
    try:
        tree = ast.parse(text, filename=str(resolved))
    except SyntaxError as exc:
        return FileInfo(
            rel_path,
            module,
            short_module,
            is_notebook,
            sections=sections,
            parse_error=f"SyntaxError line {exc.lineno}: {exc.msg}",
        )

    is_init = resolved.name == "__init__.py"
    file_doc = (ast.get_docstring(tree) or "").strip().split("\n\n")[0].strip()
    header_comment = _extract_header_comment(text)
    imports, module_imports = _collect_scope_imports(list(tree.body), module, is_init)
    import_paths = _collect_import_paths(tree)
    all_imports = {p.split(".", 1)[0] for p in import_paths if p} | {
        m.split(".", 1)[0] for m in module_imports if m
    }
    uses_airflow = "airflow" in all_imports
    (
        constants,
        list_constants,
        dict_constants,
        const_exprs,
        class_constants,
        class_const_exprs,
    ) = _extract_rich_constants(tree)
    module_cmd_refs = _extract_module_cmd_refs(
        tree, constants, uses_airflow, class_constants=class_constants
    )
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
    module_value_refs = _collect_module_value_refs(tree, top_stmts)
    module_var_aliases = _extract_module_var_aliases(top_stmts)
    airflow_var_accesses = _extract_airflow_variables(tree, rel_path, constants, uses_airflow)
    pip_packages = _extract_operator_pip_packages(
        tree, rel_path, constants, list_constants, dict_constants, class_constants, uses_airflow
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
        if cand.calls or cand.artifacts or cand.data_io_calls:
            script_candidate = cand

    if any(fn.trigger == "dag" for fn in functions) or any(
        ep.kind == "dag" for ep in entrypoints
    ):
        entrypoints = [ep for ep in entrypoints if ep.kind != "main"]

    return FileInfo(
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
        header_comment=header_comment,
        import_paths=import_paths,
        list_constants=list_constants,
        dict_constants=dict_constants,
        const_exprs=const_exprs,
        class_constants=class_constants,
        class_const_exprs=class_const_exprs,
        module_value_refs=module_value_refs,
        module_var_aliases=module_var_aliases,
        airflow_var_accesses=airflow_var_accesses,
        pip_packages=pip_packages,
    )
