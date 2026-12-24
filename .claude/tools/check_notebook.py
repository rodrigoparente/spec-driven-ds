#!/usr/bin/env python3
"""Format, check, and sync an experiment notebook (jupytext percent .py file).

Usage: uv run --no-sync python .claude/tools/check_notebook.py notebooks/py/<NN-name>.py [...]
Fails on ruff lint/format errors, missing opening markdown header, live single-hash
`# %pip install` lines, or jupytext sync errors. Prints non-blocking warnings for missing
`# # %pip install -q ...` entries, bare relative project paths, and DS AST checks (`.merge()`
without `validate=`, silent `except` handlers, `train_test_split()`/`sample()` without
`random_state=`, `savefig()` after `plt.show()`).
"""

from __future__ import annotations

import argparse
import ast
import importlib.metadata
import io
import os
import re
import sys
import tempfile
import tokenize
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path

_HOOKS_DIR = str(Path(__file__).resolve().parents[1] / "hooks")
if _HOOKS_DIR not in sys.path:
    sys.path.insert(0, _HOOKS_DIR)
from common import _detect_root, _join_streams, run_project_tool, run_ruff  # noqa: E402

ROOT = _detect_root({})

PIP_NAME = {
    "sklearn": "scikit-learn",
    "cv2": "opencv-python",
    "PIL": "pillow",
    "yaml": "pyyaml",
    "bs4": "beautifulsoup4",
    "skimage": "scikit-image",
    "dotenv": "python-dotenv",
    "pptx": "python-pptx",
    "docx": "python-docx",
    "dateutil": "python-dateutil",
    "fitz": "pymupdf",
    "psycopg2": "psycopg2-binary",
    "umap": "umap-learn",
    "imblearn": "imbalanced-learn",
    "git": "gitpython",
}
PROVIDED = {"IPython", "src"}
BARE_DIRS = {"models", "data", "docs/figures"}
LOG_CALLS = {"print", "warn", "debug", "info", "warning", "error"}
REL_PATH_PREFIXES = (
    "models/",
    "data/",
    "docs/figures/",
    "./models/",
    "./data/",
    "./docs/figures/",
    "../models/",
    "../data/",
    "../docs/figures/",
)
CELL_SPLIT_RE = re.compile(r"^#\s*%%", flags=re.M)
PIP_INSTALL_RE = re.compile(r"^\s*#(?:\s*#)?\s*[%!]pip install\b(.*)")
LIVE_PIP_RE = re.compile(r"^\s*#\s*[%!]pip install\b")
COMMENTED_PIP_RE = re.compile(r"^\s*#\s*#\s*[%!]pip install\b")
FLAGS_WITH_VALUE = {
    "-r",
    "--requirement",
    "-c",
    "--constraint",
    "-i",
    "--index-url",
    "--extra-index-url",
    "-f",
    "--find-links",
    "-e",
    "--editable",
}
_FSTRING_START = getattr(tokenize, "FSTRING_START", None)
_FSTRING_END = getattr(tokenize, "FSTRING_END", None)
_FSTRING_MIDDLE = getattr(tokenize, "FSTRING_MIDDLE", None)
_FIG_CREATE_CALLS = {
    "subplots",
    "subplot",
    "figure",
    "FacetGrid",
    "catplot",
    "relplot",
    "displot",
    "pairplot",
    "jointplot",
}


def _jupytext_env() -> dict[str, str] | None:
    """Return env with a user-scoped writable JUPYTER_DATA_DIR when default dir is read-only."""
    if os.environ.get("JUPYTER_DATA_DIR"):
        return None
    if sys.platform == "darwin":
        data_dir = Path.home() / "Library" / "Jupyter"
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = Path(xdg) if xdg else Path.home() / ".local" / "share"
        data_dir = base / "jupyter"
    probe = data_dir
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    if os.access(probe, os.W_OK):
        return None
    uid = os.getuid() if hasattr(os, "getuid") else "user"
    tmp_dir = Path(tempfile.gettempdir()) / f"jupyter-data-{uid}"
    tmp_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    return {**os.environ, "JUPYTER_DATA_DIR": str(tmp_dir)}


def parse_cells(text: str) -> list[tuple[str, list[str]]]:
    """Split a jupytext percent file into `[(kind, body_lines)]`."""
    parts = CELL_SPLIT_RE.split(text)
    cells: list[tuple[str, list[str]]] = []
    preamble = [ln for ln in parts[0].splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if preamble:
        cells.append(("preamble", preamble))
    for part in parts[1:]:
        header, _, body = part.partition("\n")
        low_hdr = header.lower()
        if "[markdown]" in low_hdr or "[md]" in low_hdr:
            kind = "md"
        elif "[raw]" in low_hdr:
            kind = "raw"
        else:
            kind = "code"
        cells.append((kind, [ln for ln in body.splitlines() if ln.strip()]))
    return cells


def _strip_multiline_strings(text: str) -> str:
    """Blank interior lines of multiline Python strings/f-strings (PEP 701 safe)."""
    try:
        interior: set[int] = set()
        fstring_start_lines: list[int] = []
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.STRING and tok.end[0] > tok.start[0]:
                interior.update(range(tok.start[0] + 1, tok.end[0] + 1))
            elif _FSTRING_START is not None and tok.type == _FSTRING_START:
                fstring_start_lines.append(tok.start[0])
            elif _FSTRING_MIDDLE is not None and tok.type == _FSTRING_MIDDLE:
                if fstring_start_lines and tok.end[0] > fstring_start_lines[-1]:
                    interior.update(
                        range(max(tok.start[0], fstring_start_lines[-1] + 1), tok.end[0] + 1)
                    )
            elif _FSTRING_END is not None and tok.type == _FSTRING_END and fstring_start_lines:
                start_line = fstring_start_lines.pop()
                if tok.end[0] > start_line:
                    interior.update(range(start_line + 1, tok.end[0] + 1))
    except (tokenize.TokenError, IndentationError):
        return text
    if not interior:
        return text
    return "\n".join(
        "" if idx in interior else line for idx, line in enumerate(text.splitlines(), 1)
    )


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


@lru_cache(maxsize=1)
def _dist_map() -> dict[str, list[str]]:
    return importlib.metadata.packages_distributions()


def _pip_candidates(name: str) -> list[str]:
    dists = _dist_map().get(name)
    return list(dists) if dists else [PIP_NAME.get(name, name)]


def installed_packages(lines: list[str]) -> set[str]:
    """Package names listed on `# # %pip install ...` or `# %pip install ...` lines."""
    pkgs: set[str] = set()
    for raw_line in lines:
        m = PIP_INSTALL_RE.match(raw_line)
        if not m:
            continue
        arg_text = m.group(1).split("#", 1)[0]
        tokens = arg_text.split()
        skip_next = False
        for raw_tok in tokens:
            if skip_next:
                skip_next = False
                continue
            tok = raw_tok.strip("\"'")
            if tok in FLAGS_WITH_VALUE:
                skip_next = True
                continue
            if tok.startswith("-") or "://" in tok or tok.startswith("git+"):
                continue
            name = re.match(r"[A-Za-z0-9_.-]+", tok)
            if name:
                pkgs.add(norm(name.group(0)))
    return pkgs


def _is_local_module(name: str, path: str, root: Path) -> bool:
    parent_dir = Path(path).parent
    if (parent_dir / f"{name}.py").is_file() or (parent_dir / name / "__init__.py").is_file():
        return True
    if (root / f"{name}.py").is_file():
        return True
    pkg_dir = root / name
    return pkg_dir.is_dir() and ((pkg_dir / "__init__.py").is_file() or any(pkg_dir.glob("*.py")))


def _is_external(name: str, path: str, root: Path) -> bool:
    return (
        name not in sys.stdlib_module_names
        and name not in PROVIDED
        and not _is_local_module(name, path, root)
    )


def missing_installs(external_roots: list[str], first_code: list[str] | None) -> list[str]:
    """Third-party packages the notebook imports that cell 1 does not list."""
    if not external_roots:
        return []
    have = installed_packages(first_code or [])
    missing: list[str] = []
    for name in external_roots:
        cands = _pip_candidates(name)
        if not any(norm(c) in have for c in cands) and cands[0] not in missing:
            missing.append(cands[0])
    return missing


def install_cell_problems(
    cells: list[tuple[str, list[str]]],
    raw_lines_before_first_cell: list[str],
    external_roots: list[str],
) -> tuple[list[str], list[str]]:
    """Return `(errors, warnings)` for cell-1 `# # %pip install -q ...` checks."""
    if any(LIVE_PIP_RE.match(ln) for ln in raw_lines_before_first_cell):
        return (
            [
                "Use double-hash `# # %pip install -q <packages>` in the first code cell so Jupytext keeps it "
                "commented inside `.ipynb` (single `#` runs live on every execution)."
            ],
            [],
        )
    for kind, lines in cells:
        if kind == "code" and any(LIVE_PIP_RE.match(ln) for ln in lines):
            return (
                [
                    "Use double-hash `# # %pip install -q <packages>` in the first code cell so Jupytext keeps it "
                    "commented inside `.ipynb` (single `#` runs live on every execution)."
                ],
                [],
            )
    first_code = next((lines for kind, lines in cells if kind == "code"), None)
    if first_code is None or not external_roots:
        return ([], [])
    has_install_line = any(COMMENTED_PIP_RE.match(ln) for ln in first_code)
    missing = missing_installs(external_roots, first_code)
    if missing:
        if has_install_line:
            return (
                [],
                [
                    f"Not in the install cell: {', '.join(missing)}. "
                    "Add to `# # %pip install -q ...`."
                ],
            )
        return (
            [],
            [
                f"First code cell is missing `# # %pip install -q {' '.join(missing)}` "
                "(recommended so the notebook can be shared standalone)."
            ],
        )
    return ([], [])


def _str_prefix(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr) and node.values:
        return _str_prefix(node.values[0])
    return None


def _call_name(node: ast.AST | None) -> str:
    if not isinstance(node, ast.Call):
        return ""
    if isinstance(node.func, ast.Name):
        return node.func.id
    return node.func.attr if isinstance(node.func, ast.Attribute) else ""


def _is_ignored_path_node(node: ast.AST, parent: ast.AST | None) -> bool:
    if isinstance(parent, ast.JoinedStr) or _call_name(parent) in LOG_CALLS:
        return True
    if isinstance(parent, ast.Expr) and isinstance(node, ast.Constant):
        return True
    if isinstance(parent, ast.Assert) and parent.msg is node:
        return True
    if _call_name(parent) == "joinpath":
        return True
    if (
        isinstance(parent, ast.Call)
        and _call_name(parent) in {"Path", "join"}
        and bool(parent.args)
        and parent.args[0] is not node
    ):
        return True
    return isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Div) and parent.right is node


def _rel_path_hit(node: ast.AST, parent: ast.AST | None) -> tuple[int, str] | None:
    if _is_ignored_path_node(node, parent):
        return None
    bad: str | None = None
    if (
        isinstance(node, ast.Call)
        and _call_name(node) in {"Path", "mkdir", "makedirs"}
        and node.args
        and (arg := _str_prefix(node.args[0])) in BARE_DIRS
    ):
        bad = arg
    elif (p := _str_prefix(node)) and p.startswith(REL_PATH_PREFIXES):
        bad = f"{p}..." if isinstance(node, ast.JoinedStr) else p
    if not bad:
        return None
    lineno = getattr(node, "lineno", 0)
    return (
        lineno,
        f"Relative path '{bad}' (line {lineno}) breaks when Jupyter runs from "
        "notebooks/. Use DATA, MODELS, or FIGURES (anchored to ROOT).",
    )


def _has_star_kwargs(call: ast.Call) -> bool:
    return any(kw.arg is None for kw in call.keywords)


def _has_kwarg(call: ast.Call, name: str) -> bool:
    return any(kw.arg == name for kw in call.keywords)


def _merge_without_validate_hit(node: ast.AST) -> tuple[int, str] | None:
    if not isinstance(node, ast.Call) or _call_name(node) != "merge":
        return None
    if _has_star_kwargs(node) or _has_kwarg(node, "validate"):
        return None
    lineno = getattr(node, "lineno", 0)
    return (
        lineno,
        f".merge() without validate= (line {lineno}): pass validate='1:1'|'m:1'|'1:m'|'m:m' "
        "to catch silent join fan-out.",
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
        f"Silent except handler (line {lineno}): handle or raise explicitly instead of swallowing errors.",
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
    cname = _call_name(node)
    if cname == "train_test_split":
        pass
    elif cname == "sample" and isinstance(node.func, ast.Attribute):
        if _is_random_module_sample(node):
            return None
    else:
        return None
    if _has_star_kwargs(node) or _has_kwarg(node, "random_state"):
        return None
    lineno = getattr(node, "lineno", 0)
    return (
        lineno,
        f"{cname}() without random_state= (line {lineno}): pass random_state=SEED for reproducibility.",
    )


def _is_plt_show(call: ast.Call) -> bool:
    return (
        isinstance(call.func, ast.Attribute)
        and call.func.attr == "show"
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "plt"
    )


def _show_before_savefig_warnings(tree: ast.AST, text: str) -> list[tuple[int, str]]:
    if not text:
        return []
    cell_starts = [text[: m.start()].count("\n") + 1 for m in CELL_SPLIT_RE.finditer(text)]
    calls = sorted(
        (n for n in ast.walk(tree) if isinstance(n, ast.Call) and hasattr(n, "lineno")),
        key=lambda n: (n.lineno, getattr(n, "col_offset", 0)),
    )
    shown_in_cell: dict[int, bool] = {}
    hits: list[tuple[int, str]] = []
    for call in calls:
        cid = bisect_right(cell_starts, call.lineno)
        cname = _call_name(call)
        if cname in _FIG_CREATE_CALLS:
            shown_in_cell[cid] = False
        elif _is_plt_show(call):
            shown_in_cell[cid] = True
        elif cname == "savefig" and shown_in_cell.get(cid, False):
            hits.append(
                (
                    call.lineno,
                    f"savefig() called after plt.show() in same cell (line {call.lineno}): "
                    "matplotlib clears the figure on show(), producing a blank image.",
                )
            )
            shown_in_cell[cid] = False
    return hits


def _analyze_ast(
    tree: ast.AST | None, path: str, root: Path, text: str = ""
) -> tuple[list[str], list[str]]:
    """Single AST pass returning `(external_roots, sorted_warnings)`."""
    if tree is None:
        return ([], [])
    imported: set[str] = set()
    hits: list[tuple[int, str]] = []
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module.split(".")[0])
        for candidate in (
            _rel_path_hit(node, parents.get(node)),
            _merge_without_validate_hit(node),
            _silent_except_hit(node),
            _unseeded_sample_hit(node),
        ):
            if candidate is not None:
                hits.append(candidate)
    hits.extend(_show_before_savefig_warnings(tree, text))
    external_roots = sorted(name for name in imported if _is_external(name, path, root))
    warnings = [msg for _, msg in sorted(hits, key=lambda item: item[0])]
    return external_roots, warnings


def problems_in(
    text: str, path: str = ".", root: Path | None = None
) -> tuple[list[str], list[str]]:
    """Validate notebook source text and return `(errors, warnings)`."""
    proj_root = root or ROOT
    try:
        tree: ast.AST | None = ast.parse(text)
    except SyntaxError:
        tree = None
    stripped = _strip_multiline_strings(text)
    raw_before_first = CELL_SPLIT_RE.split(stripped, maxsplit=1)[0].splitlines()
    cells = parse_cells(stripped)
    external_roots, ast_warnings = _analyze_ast(tree, path, proj_root, stripped)

    errors: list[str] = []
    if not cells or cells[0][0] != "md":
        errors.append("First cell must be markdown: title, overview/question, and spec link.")
    install_errors, install_warnings = install_cell_problems(
        cells, raw_before_first, external_roots
    )
    errors.extend(install_errors)
    return errors, [*ast_warnings, *install_warnings]


def _sync_ipynb(nb_path: Path, root: Path) -> list[str]:
    """Sync paired .ipynb via jupytext and return any sync errors."""
    try:
        rel = nb_path.relative_to(root / "notebooks" / "py")
    except ValueError:
        return [f"Expected notebook source under {root / 'notebooks' / 'py'}, got: {nb_path}"]
    expected_ipynb = root / "notebooks" / rel.with_suffix(".ipynb")
    expected_ipynb.parent.mkdir(parents=True, exist_ok=True)
    sync_res = run_project_tool(root, "jupytext", "--sync", str(nb_path), env=_jupytext_env())
    if sync_res is None:
        return ["jupytext is not installed or not found (run `uv sync`)."]
    if sync_res.returncode != 0:
        err = _join_streams(sync_res.stdout, sync_res.stderr)
        return [f"jupytext --sync failed:\n{err}"]
    if not expected_ipynb.exists():
        return [
            f"jupytext --sync completed but {expected_ipynb} was not generated. "
            "Check jupytext.toml pairing."
        ]
    return []


def _revalidate_after_sync(
    nb_path: Path, root: Path, after_sync: str
) -> tuple[list[str], list[str]]:
    post_fatal, post_ruff = run_ruff(root, str(nb_path))
    if post_fatal:
        return (post_ruff, [])
    try:
        formatted_text = nb_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return ([f"Failed to read {nb_path} after ruff: {exc}"], [])
    post_errs, post_warns = problems_in(formatted_text, str(nb_path), root=root)
    all_errs = post_ruff + post_errs
    if all_errs:
        return (all_errs, post_warns)
    if formatted_text != after_sync:
        resync_errs = _sync_ipynb(nb_path, root)
        if resync_errs:
            return (resync_errs, post_warns)
    return ([], post_warns)


def check_one_notebook(path: str, root: Path | None = None) -> tuple[list[str], list[str]]:
    """Format, lint, validate, and sync a single notebook .py file. Return `(errors, warnings)`."""
    proj_root = root or ROOT
    nb_path = Path(path).resolve()
    if not nb_path.is_file():
        return ([f"File not found: {path}"], [])
    fatal, ruff_errors = run_ruff(proj_root, str(nb_path))
    if fatal:
        return (ruff_errors, [])
    try:
        source_text = nb_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return ([f"Failed to read {path}: {exc}"], [])

    nb_errors, warnings = problems_in(source_text, str(nb_path), root=proj_root)
    errors = ruff_errors + nb_errors
    if errors:
        return (errors, warnings)

    before_sync = source_text
    sync_errors = _sync_ipynb(nb_path, proj_root)
    if sync_errors:
        return (sync_errors, warnings)

    # Re-validate if jupytext --sync pulled newer content from .ipynb into .py.
    try:
        after_sync = nb_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        after_sync = before_sync
    if after_sync != before_sync:
        return _revalidate_after_sync(nb_path, proj_root, after_sync)
    return ([], warnings)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Format, lint, validate, and sync jupytext percent notebooks."
    )
    parser.add_argument("notebooks", nargs="+", help="Paths to notebooks/py/<NN-name>.py files")
    args = parser.parse_args(argv)
    failed = False
    for path in args.notebooks:
        errors, warnings = check_one_notebook(path)
        for item in warnings:
            print(f"WARNING: {item}")
        if errors:
            failed = True
            print(f"{path} failed notebook checks:", file=sys.stderr)
            for item in errors:
                print(f"- {item}", file=sys.stderr)
        elif warnings:
            print(f"{path}: ok (with warnings)")
        else:
            print(f"{path}: ok")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
