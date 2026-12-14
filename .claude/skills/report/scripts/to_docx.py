#!/usr/bin/env python3
"""Convert a Markdown report to a Word (.docx) document using Pandoc.

Usage: uv run --no-sync python .claude/skills/report/scripts/to_docx.py docs/reports/<NN-name>.md
Requires `pypandoc-binary` (installed via `uv sync --group docs`).
"""

import sys
from pathlib import Path


def main(paths: list[str]) -> None:
    try:
        import pypandoc
    except ImportError:
        sys.exit(
            "pypandoc-binary is not installed. Run `uv sync --group docs` first, then run "
            "`uv run --no-sync python .claude/skills/report/scripts/to_docx.py ...`."
        )

    for arg in paths:
        md_path = Path(arg).resolve()
        if not md_path.exists():
            sys.exit(f"File not found: {arg}")
        out_path = md_path.with_suffix(".docx")
        pypandoc.convert_file(
            str(md_path),
            "docx",
            outputfile=str(out_path),
            extra_args=[f"--resource-path={md_path.parent}"],
        )
        print(f"Exported: {out_path}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
