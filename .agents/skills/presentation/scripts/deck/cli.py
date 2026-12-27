"""Command-line interface for deck validation and .pptx generation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .validate import check


def default_output_path(spec_path: Path) -> Path:
    if spec_path.parent.name == "json":
        return spec_path.parent.parent / f"{spec_path.stem}.pptx"
    return spec_path.with_suffix(".pptx")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deck.py",
        description="Validate a deck JSON spec and build an editable .pptx presentation.",
    )
    parser.add_argument("spec", help="Path to the deck JSON specification file")
    parser.add_argument(
        "output",
        nargs="?",
        help="Optional output .pptx path (default: ../<name>.pptx from json/ or <name>.pptx)",
    )
    parser.add_argument("-o", "--out", dest="out_opt", help="Override output .pptx path")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate the JSON spec only (does not require python-pptx)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any validation warning is emitted",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    spec_path = Path(args.spec).resolve()
    if not spec_path.is_file():
        print(f"Error: spec file not found: {args.spec}", file=sys.stderr)
        return 1
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(f"Error reading {args.spec}: {exc}", file=sys.stderr)
        return 1
    if not isinstance(spec, dict):
        print(f"Error: expected top-level JSON object in {args.spec}", file=sys.stderr)
        return 1

    warnings = check(spec, spec_path.parent, emit=True)
    if args.check:
        if not warnings:
            print(f"{spec_path}: ok")
        return 1 if (args.strict and warnings) else 0
    if args.strict and warnings:
        return 1

    out_arg = args.out_opt or args.output
    out_path = Path(out_arg) if out_arg else default_output_path(spec_path)
    try:
        from .renderers import build_presentation
    except ImportError as exc:
        print(
            f"python-pptx/lxml is not installed ({exc}). Run `uv sync --group docs` first.",
            file=sys.stderr,
        )
        return 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    build_presentation(spec, spec_path.parent).save(out_path)
    print(f"Saved {out_path}")
    return 0
