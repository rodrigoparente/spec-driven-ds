#!/usr/bin/env python3
"""code-graph CLI: discover -> parse -> resolve -> adapters -> render.

Read-only static analysis: project code is parsed with `ast`, never imported or run.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from adapters import run_adapters  # noqa: E402
from core.model import ParsedFile, ProjectGraph  # noqa: E402
from core.resolve import build_context, is_init_file  # noqa: E402
from parsing.discover import discover_files  # noqa: E402
from parsing.parse import parse_file  # noqa: E402
from render import render_html, render_markdown  # noqa: E402

_NAME_RE = re.compile(r"^[a-z0-9._-]+$")


def default_name(raw_root: str) -> str:
    """Safe lowercase output stem derived from `--root`."""
    seg = Path(raw_root).name or Path(raw_root).resolve().name
    return re.sub(r"[^a-z0-9._-]+", "-", seg.lower()).strip(".-") or "project"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="code-graph", description="Map Python DAGs, notebooks, APIs, and scripts."
    )
    p.add_argument("paths", nargs="*", help="Optional files or directories to scan.")
    p.add_argument("--root", default=".", help="Project root directory (default: .).")
    p.add_argument("--out-dir", help="Output directory (default: <root>/docs/code-graph).")
    p.add_argument("--name", help="Output stem matching ^[a-z0-9._-]+$ (default: root name).")
    p.add_argument("--exclude", action="append", default=[], help="Glob to exclude (repeatable).")
    p.add_argument("--max-depth", type=int, default=4, help="Max call expansion depth (>=1).")
    p.add_argument("--include-tests", action="store_true", help="Include test files/directories.")
    p.add_argument(
        "--no-notebooks", action="store_true", help="Skip .ipynb and # %% percent notebooks."
    )
    p.add_argument("--no-md", action="store_true", help="Write HTML output only.")
    return p


def _count_call_sites(files: list[ParsedFile]) -> int:
    return len(
        {
            (c.owner_id, c.file, c.line, c.col)
            for pf in files
            for c in [*pf.module_calls, *(c for s in pf.symbols for c in s.calls)]
        }
    )


def _write_outputs(outputs: dict[Path, str]) -> None:
    """Write all outputs, refusing up front if any destination is a symlink."""
    if any(path.is_symlink() for path in outputs):
        raise RuntimeError("Refusing to write to a symlink output destination.")
    for path, text in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def run_pipeline(args: argparse.Namespace, cwd: Path | None = None) -> ProjectGraph:
    """Analyze the project and write `<name>.html` (and `<name>.md`)."""
    cwd = cwd or Path.cwd()
    root = cwd / args.root  # an absolute --root replaces cwd
    name = args.name if args.name is not None else default_name(str(root))
    if not _NAME_RE.match(name):
        raise ValueError(f"Invalid --name '{name}'; must match ^[a-z0-9._-]+$")
    if args.max_depth < 1:
        raise ValueError(f"Invalid --max-depth {args.max_depth}; must be >= 1")
    out_dir = cwd / args.out_dir if args.out_dir else root / "docs" / "code-graph"

    discovered = discover_files(
        args.paths, root, cwd, args.exclude, args.include_tests, args.no_notebooks
    )
    parsed = [pf for item in discovered if (pf := parse_file(item)) is not None]
    skipped = len(discovered) - len(parsed)
    if args.no_notebooks:
        parsed = [pf for pf in parsed if pf.kind != "percent"]
    ctx = build_context(parsed, args.max_depth)
    flows = run_adapters(parsed, ctx)
    referenced = {fl.file for fl in flows} | ctx.referenced_script_files
    shown_files = [
        pf
        for pf in parsed
        if not (
            is_init_file(pf.path)
            and not pf.symbols
            and pf.path not in referenced
            and not pf.explicit
        )
    ]
    counts = {
        "files": len(shown_files),
        "flows": len(flows),
        "symbols": len(ctx.symbols),
        "calls": _count_call_sites(shown_files),
        "skipped": skipped,
    }
    adapters = sorted({f.adapter for f in flows})
    graph = ProjectGraph(name, counts, args.max_depth, adapters, shown_files, ctx.symbols, flows)

    outputs = {out_dir / f"{name}.html": render_html(graph)}
    if not args.no_md:
        outputs[out_dir / f"{name}.md"] = render_markdown(graph)
    _write_outputs(outputs)
    return graph


def main(argv: list[str] | None = None) -> int:
    try:
        graph = run_pipeline(build_parser().parse_args(argv))
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(graph.summary_line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
