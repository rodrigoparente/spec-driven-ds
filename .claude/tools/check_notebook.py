#!/usr/bin/env python3
"""Format, check, and sync an experiment notebook (jupytext percent .py file).

Usage: uv run --no-sync python .claude/tools/check_notebook.py notebooks/py/<NN-name>.py [...]
Fails on ruff lint/format errors, missing opening markdown header, live single-hash
`# %pip install` lines, or jupytext sync errors. Prints non-blocking warnings for missing
`# # %pip install -q ...` entries and bare relative project paths.
"""

from __future__ import annotations

import ast
import importlib.metadata
import io
import os
import re
import sys
import tempfile
import tokenize
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".claude" / "hooks"))
from common import run_project_tool, run_ruff  # noqa: E402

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
    "./models",
    "./data",
    "./docs/figures",
    "../models",
    "../data",
    "../docs/figures",
)
LIVE_PIP_RE = re.compile(r"^\s*#\s*[%!]pip install\b")
COMMENTED_PIP_RE = re.compile(r"^\s*#\s*#\s*[%!]pip install\b")


def _jupytext_env() -> dict[str, str] | None:
    """Return env with writable JUPYTER_DATA_DIR when default dir is read-only."""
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
    return {**os.environ, "JUPYTER_DATA_DIR": str(Path(tempfile.gettempdir()) / "jupyter-data")}


def parse_cells(text: str) -> list[tuple[str, list[str]]]:
    """Split a jupytext percent file into [(kind, body_lines)]."""
    cells = []
    for part in re.split(r"^# %%", text, flags=re.M)[1:]:
        header, _, body = part.partition("\n")
        kind = "md" if "[markdown]" in header else "code"
        cells.append((kind, [ln for ln in body.splitlines() if ln.strip()]))
    return cells


def _strip_multiline_strings(text: str) -> str:
    """Blank interior lines of multiline Python strings so `# %%` inside them is ignored."""
    try:
        interior: set[int] = set()
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.STRING and tok.end[0] > tok.start[0]:
                interior.update(range(tok.start[0] + 1, tok.end[0] + 1))
    except tokenize.TokenError:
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


def installed_packages(text: str) -> set[str]:
    """Package names listed on `# # %pip install ...` or `# %pip install ...` lines."""
    pkgs = set()
    for line in text.splitlines():
        m = re.match(r"\s*#(?:\s*#)?\s*[%!]pip install(.*)", line)
        for tok in m.group(1).split() if m else []:
            tok = tok.strip("\"'")
            name = re.match(r"[A-Za-z0-9_.-]+", tok)
            if not tok.startswith("-") and name:
                pkgs.add(norm(name.group(0)))
    return pkgs


def _imported_roots(tree) -> set[str]:
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


def _is_local_module(name: str, path: str) -> bool:
    here = [
        Path(path).parent / f"{name}.py",
        ROOT / name,
        ROOT / "src" / f"{name}.py",
        ROOT / "src" / name,
    ]
    return any(p.exists() for p in here)


def _is_external(name: str, path: str) -> bool:
    return (
        name not in getattr(sys, "stdlib_module_names", frozenset())
        and name not in PROVIDED
        and not _is_local_module(name, path)
    )


def missing_installs(tree, text: str, path: str) -> list[str]:
    """Third-party packages the notebook needs that the install cell does not list."""
    if tree is None:
        return []
    have = installed_packages(text)
    missing: list[str] = []
    for name in sorted(_imported_roots(tree)):
        if not _is_external(name, path):
            continue
        cands = _pip_candidates(name)
        if not any(norm(c) in have for c in cands) and cands[0] not in missing:
            missing.append(cands[0])
    return missing


def install_cell_problems(
    cells: list[tuple[str, list[str]]], has_external: bool = True
) -> tuple[list[str], list[str]]:
    """Return `(errors, warnings)` for the cell-1 `# # %pip install -q ...` check."""
    for kind, lines in cells:
        if kind == "code" and any(LIVE_PIP_RE.match(ln) for ln in lines):
            return (
                [
                    "Use double-hash `# # %pip install -q <packages>` in cell 1 so Jupytext keeps it "
                    "commented inside `.ipynb` (single `#` runs live on every execution)."
                ],
                [],
            )
    first_code = next((lines for kind, lines in cells if kind == "code"), None)
    if first_code is None or not has_external:
        return ([], [])
    if any(COMMENTED_PIP_RE.match(ln) for ln in first_code):
        return ([], [])
    return (
        [],
        [
            "The first code cell does not list packages via `# # %pip install -q <packages>` "
            "(recommended so the notebook can be shared standalone)."
        ],
    )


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
    if isinstance(parent, (ast.JoinedStr, ast.Expr)) or _call_name(parent) in LOG_CALLS:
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


def _rel_path_msg(node: ast.AST, parent: ast.AST | None) -> str | None:
    if _is_ignored_path_node(node, parent):
        return None
    bad: str | None = None
    if (
        _call_name(node) in {"Path", "mkdir", "makedirs"}
        and node.args
        and (arg := _str_prefix(node.args[0])) in BARE_DIRS
    ):
        bad = arg
    elif (p := _str_prefix(node)) and p.startswith(REL_PATH_PREFIXES):
        bad = f"{p}..." if isinstance(node, ast.JoinedStr) else p
    if not bad:
        return None
    return (
        f"Relative path '{bad}' (line {node.lineno}) breaks when Jupyter runs from "
        "notebooks/. Use DATA, MODELS, or FIGURES (anchored to ROOT)."
    )


def relative_path_problems(tree) -> list[str]:
    """Flag bare project-relative paths that break when Jupyter executes from notebooks/."""
    if tree is None:
        return []
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    return [msg for n in ast.walk(tree) if (msg := _rel_path_msg(n, parents.get(n)))]


def problems_in(text: str, path: str = ".") -> tuple[list[str], list[str]]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        tree = None  # ruff reports syntax errors
    cells = parse_cells(_strip_multiline_strings(text))
    has_external = tree is not None and any(_is_external(n, path) for n in _imported_roots(tree))
    errors: list[str] = []
    warnings: list[str] = []
    if not cells or cells[0][0] != "md":
        errors.append("First cell must be markdown: title, overview/question, and spec link.")
    install_errors, install_warnings = install_cell_problems(cells, has_external)
    errors.extend(install_errors)
    if missing := missing_installs(tree, text, path):
        warnings.append(
            f"Not in the install cell: {', '.join(missing)}. Add to `# # %pip install -q ...`."
        )
    warnings.extend(relative_path_problems(tree))
    warnings.extend(install_warnings)
    return errors, warnings


def _sync_ipynb(nb_path: Path) -> list[str]:
    """Sync paired .ipynb via jupytext and return any sync errors."""
    try:
        rel = nb_path.relative_to(ROOT / "notebooks" / "py")
        expected_ipynb = ROOT / "notebooks" / rel.with_suffix(".ipynb")
    except ValueError:
        expected_ipynb = ROOT / "notebooks" / f"{nb_path.stem}.ipynb"
    expected_ipynb.parent.mkdir(parents=True, exist_ok=True)
    sync_res = run_project_tool(ROOT, "jupytext", "--sync", str(nb_path), env=_jupytext_env())
    if sync_res is None:
        return ["jupytext is not installed or not found (run `uv sync`)."]
    if sync_res.returncode != 0:
        err = (sync_res.stdout or sync_res.stderr).strip()
        return [f"jupytext --sync failed:\n{err}"]
    if not expected_ipynb.exists():
        return [
            f"jupytext --sync completed but {expected_ipynb} was not generated. "
            "Check jupytext.toml pairing."
        ]
    return []


def check_one_notebook(path: str) -> tuple[list[str], list[str]]:
    """Format, lint, validate, and sync a single notebook .py file. Return `(errors, warnings)`."""
    nb_path = Path(path).resolve()
    if not nb_path.is_file():
        return ([f"File not found: {path}"], [])
    fatal, ruff_errors = run_ruff(ROOT, str(nb_path))
    if fatal:
        return (ruff_errors, [])

    nb_errors, warnings = problems_in(nb_path.read_text(encoding="utf-8"), str(nb_path))
    errors = ruff_errors + nb_errors
    if errors:
        return (errors, warnings)
    return (_sync_ipynb(nb_path), warnings)


def main(paths: list[str]) -> None:
    failed = False
    for path in paths:
        errors, warnings = check_one_notebook(path)
        for item in warnings:
            print(f"WARNING: {item}")
        if errors:
            failed = True
            print(f"{path} failed notebook checks:")
            for item in errors:
                print(f"- {item}")
        elif warnings:
            print(f"{path}: ok (with warnings)")
        else:
            print(f"{path}: ok")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
