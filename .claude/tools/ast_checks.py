"""Shared stdlib-only AST checks for DS notebooks and production Python modules.

CLI usage:
  uv run --no-sync python .claude/tools/ast_checks.py <path> [...] [--no-src-checks] [--strict]

Add `# ast-checks: ignore` on a line to suppress a heuristic warning on non-pandas objects
or intentional wall-clock logging/audit timestamps.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

IGNORE_MARKER = "ast-checks: ignore"
_SKIP_DIRS = {"__pycache__", ".venv", "venv"}


def call_name(node: ast.AST | None) -> str:
    """Return the bare function or attribute name of an `ast.Call`, or empty string."""
    if not isinstance(node, ast.Call):
        return ""
    if isinstance(node.func, ast.Name):
        return node.func.id
    return node.func.attr if isinstance(node.func, ast.Attribute) else ""


def has_star_kwargs(call: ast.Call) -> bool:
    """Return True if `call` unpacks `**kwargs`."""
    return any(kw.arg is None for kw in call.keywords)


def _kwarg_value(call: ast.Call, name: str) -> tuple[bool, ast.expr | None]:
    for kw in call.keywords:
        if kw.arg == name:
            return True, kw.value
    return False, None


def _is_none_constant(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _merge_without_validate_hit(node: ast.AST) -> tuple[int, str] | None:
    if not isinstance(node, ast.Call) or call_name(node) != "merge" or has_star_kwargs(node):
        return None
    found, val = _kwarg_value(node, "validate")
    if found and not _is_none_constant(val):
        return None
    lineno = getattr(node, "lineno", 0)
    return (
        lineno,
        f".merge() without validate= (line {lineno}): pass validate='1:1'|'m:1'|'1:m'|'m:m' "
        "to catch silent join fan-out.",
    )


def _merge_asof_hit(node: ast.AST) -> tuple[int, str] | None:
    if not isinstance(node, ast.Call) or call_name(node) != "merge_asof" or has_star_kwargs(node):
        return None
    _, val = _kwarg_value(node, "direction")
    if isinstance(val, ast.Constant) and val.value == "backward":
        return None
    if val is not None and not isinstance(val, ast.Constant):
        return None
    lineno = getattr(node, "lineno", 0)
    return (
        lineno,
        f'merge_asof() without direction="backward" (line {lineno}): pass '
        'direction="backward" to prevent future-row lookahead.',
    )


def _is_broad_exception_type(exc_type: ast.AST | None) -> bool:
    if exc_type is None:
        return True
    if isinstance(exc_type, ast.Name):
        return exc_type.id in {"Exception", "BaseException"}
    if isinstance(exc_type, ast.Tuple):
        return any(
            isinstance(elt, ast.Name) and elt.id in {"Exception", "BaseException"}
            for elt in exc_type.elts
        )
    return False


def _is_noop_body(body: list[ast.stmt]) -> bool:
    if len(body) != 1:
        return False
    stmt = body[0]
    return isinstance(stmt, ast.Pass) or (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and stmt.value.value is Ellipsis
    )


def _silent_except_hit(node: ast.AST) -> tuple[int, str] | None:
    if not isinstance(node, ast.ExceptHandler):
        return None
    if not (_is_broad_exception_type(node.type) and _is_noop_body(node.body)):
        return None
    lineno = getattr(node, "lineno", 0)
    return (
        lineno,
        f"Silent except handler (line {lineno}): handle or raise explicitly instead of "
        "swallowing errors.",
    )


def _is_random_module_sample(call: ast.Call) -> bool:
    if not isinstance(call.func, ast.Attribute):
        return False
    val = call.func.value
    return (isinstance(val, ast.Name) and val.id == "random") or (
        isinstance(val, ast.Attribute) and val.attr == "random"
    )


def _unseeded_sample_hit(node: ast.AST) -> tuple[int, str] | None:
    if not isinstance(node, ast.Call):
        return None
    cname = call_name(node)
    if cname == "train_test_split":
        pass
    elif cname == "sample" and isinstance(node.func, ast.Attribute):
        if _is_random_module_sample(node):
            return None
    else:
        return None
    found, val = _kwarg_value(node, "random_state")
    if has_star_kwargs(node) or (found and not _is_none_constant(val)):
        return None
    lineno = getattr(node, "lineno", 0)
    return (
        lineno,
        f"{cname}() without random_state= (line {lineno}): pass random_state=SEED for "
        "reproducibility.",
    )


def _collect_clock_aliases(tree: ast.AST) -> tuple[set[str], set[str]]:
    """Return `(datetime_names, date_names)` including local import aliases."""
    dt_names = {"datetime", "Timestamp"}
    date_names = {"date"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "datetime":
            for alias in node.names:
                local = alias.asname or alias.name
                if alias.name == "datetime":
                    dt_names.add(local)
                elif alias.name == "date":
                    date_names.add(local)
        elif isinstance(node, ast.ImportFrom) and node.module == "pandas":
            for alias in node.names:
                if alias.name == "Timestamp":
                    dt_names.add(alias.asname or alias.name)
    return dt_names, date_names


def _wall_clock_hit(
    node: ast.AST, dt_names: set[str], date_names: set[str]
) -> tuple[int, str] | None:
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return None
    method = node.func.attr
    owner = node.func.value
    owner_name = (
        owner.id
        if isinstance(owner, ast.Name)
        else (owner.attr if isinstance(owner, ast.Attribute) else "")
    )
    is_dt_clock = owner_name in dt_names and method in {"now", "utcnow", "today"}
    is_date_clock = owner_name in date_names and method == "today"
    if not (is_dt_clock or is_date_clock):
        return None
    lineno = getattr(node, "lineno", 0)
    return (
        lineno,
        f"{owner_name}.{method}() (line {lineno}): parameterize by logical run date "
        "for reproducible retries and backfills.",
    )


def _is_ignored_line(lineno: int, source_lines: list[str] | None) -> bool:
    if not source_lines or lineno < 1 or lineno > len(source_lines):
        return False
    return IGNORE_MARKER in source_lines[lineno - 1]


def collect_ast_warnings(
    tree: ast.AST,
    *,
    include_src_checks: bool = False,
    source_text: str = "",
) -> list[tuple[int, str]]:
    """Walk `tree` and return `(lineno, message)` warnings for DS and optional `src/` checks."""
    checkers = (
        _merge_without_validate_hit,
        _merge_asof_hit,
        _silent_except_hit,
        _unseeded_sample_hit,
    )
    dt_names, date_names = _collect_clock_aliases(tree) if include_src_checks else (set(), set())
    source_lines = source_text.splitlines() if source_text else None
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        for checker in checkers:
            if (hit := checker(node)) is not None and not _is_ignored_line(hit[0], source_lines):
                hits.append(hit)
        if (
            include_src_checks
            and (clock_hit := _wall_clock_hit(node, dt_names, date_names)) is not None
            and not _is_ignored_line(clock_hit[0], source_lines)
        ):
            hits.append(clock_hit)
    return hits


def check_python_source(text: str, *, include_src_checks: bool = False) -> list[str]:
    """Parse Python source and return line-sorted AST warning strings (`[]` on SyntaxError)."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    hits = collect_ast_warnings(tree, include_src_checks=include_src_checks, source_text=text)
    return [msg for _, msg in sorted(hits, key=lambda item: item[0])]


def iter_python_files(paths: list[str]) -> tuple[list[Path], list[str]]:
    """Expand file/directory arguments into deduplicated `.py` paths and error messages."""
    files: list[Path] = []
    seen: set[Path] = set()
    errors: list[str] = []
    for raw in paths:
        target = Path(raw)
        if not target.exists():
            errors.append(f"Path not found: {raw}")
            continue
        if target.is_file():
            if target.suffix != ".py":
                errors.append(f"Expected a Python file or directory, got: {raw}")
                continue
            resolved = target.resolve()
            if resolved not in seen:
                seen.add(resolved)
                files.append(target)
            continue
        if target.is_dir():
            for child in sorted(target.rglob("*.py")):
                rel_parts = child.relative_to(target).parts
                if any(part in _SKIP_DIRS for part in rel_parts):
                    continue
                resolved = child.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    files.append(child)
    return files, errors


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Run shared DS/MLE AST heuristic checks on Python files or directories."
    )
    parser.add_argument("paths", nargs="+", help="Python file(s) or directory(ies) to scan")
    parser.add_argument(
        "--no-src-checks",
        action="store_true",
        help="Skip src/-only wall-clock checks (datetime.now/utcnow/today, date.today)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any AST warnings are found",
    )
    args = parser.parse_args(argv)
    files, errors = iter_python_files(args.paths)
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)

    include_src = not args.no_src_checks
    warning_count = 0
    files_with_warnings = 0
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"Failed to read {path}: {exc}")
            print(f"ERROR: Failed to read {path}: {exc}", file=sys.stderr)
            continue
        warnings = check_python_source(text, include_src_checks=include_src)
        if warnings:
            files_with_warnings += 1
            warning_count += len(warnings)
            label = _display_path(path)
            for msg in warnings:
                print(f"WARNING: {label}: {msg}")

    if warning_count:
        print(
            f"ast_checks: {warning_count} warning(s) across "
            f"{files_with_warnings}/{len(files)} file(s)"
        )
    elif not errors:
        print(f"ast_checks: ok ({len(files)} file(s) checked)")

    if errors or (args.strict and warning_count):
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
