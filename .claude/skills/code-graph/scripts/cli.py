"""CLI entrypoint wiring discover -> parse -> resolve -> adapters -> render."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from adapters import DEFAULT_ADAPTERS, run_adapters  # noqa: E402
from discover import discover_files  # noqa: E402
from model import ProjectGraph  # noqa: E402
from parse import parse_file  # noqa: E402
from render_html import render_html  # noqa: E402
from render_md import render_markdown  # noqa: E402
from resolve import build_context  # noqa: E402

_VALID_NAME_RE = re.compile(r"^[a-z0-9._-]+$")


def sanitize_project_name(raw_root: str) -> str:
    """Derive a safe lowercase output name from the `--root` argument."""
    seg = Path(raw_root).name or Path(raw_root).resolve().name
    return re.sub(r"[^a-z0-9._-]+", "-", seg.lower()).strip(".-") or "project"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="code-graph", description="Map Python DAGs, notebooks, APIs, and scripts."
    )
    p.add_argument("paths", nargs="*", help="Optional files or directories to scan.")
    p.add_argument("--root", default=".", help="Project root directory (default: .).")
    p.add_argument(
        "--out-dir", default=None, help="Output directory (default: <root>/docs/code-graph)."
    )
    p.add_argument("--name", default=None, help="Output stem matching ^[a-z0-9._-]+$.")
    p.add_argument("--exclude", action="append", default=[], help="Glob pattern to exclude.")
    p.add_argument(
        "--max-depth", type=int, default=4, help="Max internal call expansion depth (>=1)."
    )
    p.add_argument(
        "--include-tests", action="store_true", help="Include test files and directories."
    )
    p.add_argument("--no-notebooks", action="store_true", help="Skip .ipynb notebook discovery.")
    p.add_argument("--no-md", action="store_true", help="Write HTML output only.")
    return p


def run_pipeline(args: argparse.Namespace, cwd: Path | None = None) -> ProjectGraph:
    """Execute the full static analysis and serialization pipeline."""
    work_cwd = cwd or Path.cwd()
    root = Path(args.root) if Path(args.root).is_absolute() else (work_cwd / args.root)
    name = args.name if args.name is not None else sanitize_project_name(args.root)
    if not _VALID_NAME_RE.match(name):
        raise ValueError(f"Invalid --name '{name}'; must match ^[a-z0-9._-]+$")
    if args.max_depth < 1:
        raise ValueError(f"Invalid --max-depth {args.max_depth}; must be >= 1")
    out_dir = Path(args.out_dir) if args.out_dir else (root / "docs" / "code-graph")
    if not out_dir.is_absolute():
        out_dir = work_cwd / out_dir

    discovered = discover_files(
        list(args.paths),
        root,
        work_cwd,
        list(args.exclude),
        bool(args.include_tests),
        bool(args.no_notebooks),
    )
    parsed = [pf for item in discovered if (pf := parse_file(item)) is not None]
    ctx = build_context(parsed, max_depth=args.max_depth)
    flows = run_adapters(parsed, ctx, DEFAULT_ADAPTERS)
    calls_n = len(
        {
            (c.owner_id, c.file, c.line, c.col)
            for pf in parsed
            for c in [*pf.module_calls, *(cl for s in pf.symbols for cl in s.calls)]
        }
    )
    counts = {
        "files": len(parsed),
        "flows": len(flows),
        "symbols": len(ctx.symbols),
        "calls": calls_n,
        "skipped": len(discovered) - len(parsed),
    }
    graph = ProjectGraph(
        name, counts, args.max_depth, sorted({f.adapter for f in flows}), parsed, ctx.symbols, flows
    )

    html_out, md_out = out_dir / f"{name}.html", out_dir / f"{name}.md"
    if html_out.is_symlink() or (not args.no_md and md_out.is_symlink()):
        raise RuntimeError("Refusing to write to a symlink output destination.")
    render_html(graph, html_out)
    if not args.no_md:
        render_markdown(graph, md_out)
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
