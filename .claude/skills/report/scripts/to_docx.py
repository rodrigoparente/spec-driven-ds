#!/usr/bin/env python3
"""Convert Markdown report(s) to Word (.docx) documents using Pandoc.

Usage: uv run --no-sync python .claude/skills/report/scripts/to_docx.py docs/reports/<NN-name>.md [...]
Requires `pypandoc-binary` (installed via `uv sync --group docs`).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def convert_reports(paths: list[str]) -> int:
    try:
        import pypandoc
    except ImportError:
        print(
            "pypandoc-binary is not installed. Run `uv sync --group docs` first, then run "
            "`uv run --no-sync python .claude/skills/report/scripts/to_docx.py ...`.",
            file=sys.stderr,
        )
        return 1

    failed = False
    for arg in paths:
        md_path = Path(arg).resolve()
        if not md_path.is_file():
            print(f"File not found: {arg}", file=sys.stderr)
            failed = True
            continue
        if md_path.suffix.lower() != ".md":
            print(f"Expected a .md file, got: {arg}", file=sys.stderr)
            failed = True
            continue
        out_path = md_path.with_suffix(".docx")
        try:
            pypandoc.convert_file(
                str(md_path),
                "docx",
                outputfile=str(out_path),
                extra_args=[f"--resource-path={md_path.parent}"],
            )
        except (RuntimeError, OSError) as exc:
            print(f"Failed to convert {arg}: {exc}", file=sys.stderr)
            failed = True
            continue
        print(f"Exported: {out_path}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Convert Markdown report(s) to Word (.docx) using Pandoc."
    )
    parser.add_argument("paths", nargs="+", help="Markdown report path(s) (.md)")
    args = parser.parse_args(argv)
    sys.exit(convert_reports(args.paths))


if __name__ == "__main__":
    main()
