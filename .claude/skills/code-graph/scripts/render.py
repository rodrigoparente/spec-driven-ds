#!/usr/bin/env python3
"""Render standalone interactive HTML and Mermaid code-graph artifacts.

    python3 render.py [paths...] [--root PATH] [--name NAME] [--out-dir PATH]
                      [--html PATH] [--mmd PATH] [--include-tests]

Read-only with respect to project source files. The same codebase always yields
byte-identical HTML and Mermaid outputs.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import model  # noqa: E402  (path setup must precede the import)

PLACEHOLDER = "%%GRAPH_DATA%%"
DEFAULT_TEMPLATE = pathlib.Path(__file__).resolve().parent / "graph-template.html"


def encode_payload(payload: dict) -> str:
    """Serialize JSON safely for embedding inside a `<script type="application/json">` tag."""
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_html(template: str, payload: dict) -> str:
    count = template.count(PLACEHOLDER)
    if count != 1:
        raise SystemExit(f"template must contain {PLACEHOLDER} exactly once (found {count})")
    return template.replace(PLACEHOLDER, encode_payload(payload), 1)


def _sanitize_name(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-")
    return cleaned or "project"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Render code-graph HTML and Mermaid artifacts.")
    parser.add_argument(
        "paths",
        nargs="*",
        help="Files or directories to scan (default: standard project dirs such as src/, dags/, app/, notebooks/py/, or root fallback)",
    )
    parser.add_argument("--root", default=".", help="Project root directory (default: .)")
    parser.add_argument(
        "--name", help="Output base filename (default: sanitized root directory name)"
    )
    parser.add_argument("--out-dir", help="Output directory (default: <root>/docs/code-graph)")
    parser.add_argument("--html", help="Explicit output HTML path")
    parser.add_argument("--mmd", help="Explicit output Mermaid path")
    parser.add_argument("--include-tests", action="store_true", help="Include test files in scan")
    parser.add_argument("--template", default=str(DEFAULT_TEMPLATE), help="HTML template path")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    root = pathlib.Path(args.root).resolve()
    if not root.is_dir():
        raise SystemExit(f"project root not found: {root}")

    graph = model.build(args.paths, root=str(root), include_tests=args.include_tests)
    if not graph.files:
        raise SystemExit(f"no Python files found under {root}")

    base_name = _sanitize_name(args.name or root.name)
    out_dir = pathlib.Path(args.out_dir) if args.out_dir else root / "docs" / "code-graph"
    html_path = pathlib.Path(args.html) if args.html else out_dir / f"{base_name}.html"
    mmd_path = pathlib.Path(args.mmd) if args.mmd else out_dir / f"{base_name}.mmd"

    template_path = pathlib.Path(args.template)
    if not template_path.is_file():
        raise SystemExit(f"template not found: {template_path}")

    payload = model.to_payload(graph, title=base_name)
    html_text = render_html(template_path.read_text(encoding="utf-8"), payload)
    mmd_text = model.to_mermaid(graph)

    html_path.parent.mkdir(parents=True, exist_ok=True)
    mmd_path.parent.mkdir(parents=True, exist_ok=True)
    html_path.write_text(html_text, encoding="utf-8")
    mmd_path.write_text(mmd_text, encoding="utf-8")

    m = payload["meta"]
    print(
        f"files={m['files']} entrypoints={m['entrypoints']} notebooks={m['notebooks']} "
        f"functions={m['functions']} calls={m['calls']} parallel={m['parallelCalls']} "
        f"artifacts={m['artifacts']} stepFlows={len(graph.step_flows)} "
        f"unused={m['unused']} unresolved={m['unresolved']}"
    )
    print(f"wrote {html_path}")
    print(f"wrote {mmd_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
