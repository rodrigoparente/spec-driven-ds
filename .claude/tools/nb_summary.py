#!/usr/bin/env python3
"""Print a run notebook as readable text: markdown, code (first line, or all with --code), outputs.

Usage: uv run --no-sync python .claude/tools/nb_summary.py notebooks/x.ipynb [--code] [--max 1500]
Outputs are truncated to --max characters each; images and rich media are listed, not dumped.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")

RICH_MIME_LABELS = (
    ("image/png", "[image output]"),
    ("image/jpeg", "[image output]"),
    ("image/svg+xml", "[svg output]"),
    ("application/vnd.plotly.v1+json", "[plotly output]"),
    ("application/vnd.jupyter.widget-view+json", "[widget output]"),
    ("text/html", "[html output]"),
)


@dataclass
class CellSummary:
    lines: list[str]
    exec_count: int | None
    was_run: bool


def text(x: Any) -> str:
    if x is None:
        return ""
    return "".join(str(item) for item in x) if isinstance(x, list) else str(x)


def clip(s: str, limit: int) -> str:
    return s if len(s) <= limit else s[:limit] + f"\n... [truncated, {len(s)} chars]"


def strip_ansi(s: str) -> str:
    return ANSI_RE.sub("", s)


def _format_output(out: dict[str, Any], limit: int) -> list[str]:
    """Format a single notebook cell output into readable summary lines."""
    kind = out.get("output_type", "")
    if kind == "stream":
        return [clip(strip_ansi(text(out.get("text", ""))), limit)]
    if kind == "error":
        ename = out.get("ename", "Error")
        evalue = clip(strip_ansi(text(out.get("evalue", ""))), limit)
        lines = [f"ERROR {ename}: {evalue}"]
        tb = [strip_ansi(str(line)) for line in (out.get("traceback") or [])]
        if tb:
            lines.append(clip("\n".join(tb[-5:]), limit))
        return lines

    lines: list[str] = []
    data = out.get("data") or {}
    if not isinstance(data, dict):
        return lines
    if "text/plain" in data:
        lines.append(clip(strip_ansi(text(data["text/plain"])), limit))
    for mime, label in RICH_MIME_LABELS:
        if mime in data and (mime != "text/html" or "text/plain" not in data):
            lines.append(label)
    return lines


def _execution_footer(executed: int, total: int, counts: list[int]) -> str:
    if total == 0:
        return "\n[Execution summary: 0 code cells]"
    if executed == 0:
        return (
            "\nNO OUTPUTS: this notebook has not been run yet "
            "(or was run in JupyterLab without saving via Ctrl+S)."
        )
    summary = f"\n[Execution summary: {executed}/{total} code cells run]"
    if counts != sorted(counts) or len(set(counts)) != len(counts):
        summary += " — WARNING: cells were executed out of order; consider Restart & Run All."
    if executed < total:
        summary += (
            " — NOTE: if you already ran all cells in JupyterLab, "
            "save (Ctrl+S) so disk outputs update."
        )
    return summary


def _format_code_cell(idx: int, cell: dict[str, Any], show_code: bool, limit: int) -> CellSummary:
    src = text(cell.get("source", ""))
    ec = cell.get("execution_count")
    cell_outputs = cell.get("outputs") or []
    was_run = ec is not None or bool(cell_outputs)
    tag = f" (exec #{ec})" if ec is not None else (" [UNRUN]" if not cell_outputs else "")
    stripped = src.strip()
    if show_code:
        header = f"\n[code {idx}{tag}]\n{src}"
    elif stripped:
        header = f"\n[code {idx}{tag}] {stripped.splitlines()[0]} ..."
    else:
        header = f"\n[code {idx}{tag}]"
    lines = [header]
    for out in cell_outputs:
        if isinstance(out, dict):
            lines.extend(_format_output(out, limit))
    return CellSummary(lines=lines, exec_count=ec if isinstance(ec, int) else None, was_run=was_run)


def summarize_notebook(path: str, show_code: bool = False, limit: int = 1500) -> str:
    nb_path = Path(path)
    with nb_path.open(encoding="utf-8") as f:
        nb = json.load(f)
    if not isinstance(nb, dict):
        raise ValueError("Invalid notebook JSON: expected top-level object.")

    out_lines: list[str] = []
    total_code_cells = 0
    executed_code_cells = 0
    exec_counts: list[int] = []

    for i, cell in enumerate(nb.get("cells") or []):
        if not isinstance(cell, dict):
            continue
        ctype = cell.get("cell_type")
        if ctype == "markdown":
            out_lines.append(f"\n[md {i}]\n{text(cell.get('source', ''))}")
            continue
        if ctype != "code":
            continue
        total_code_cells += 1
        summary = _format_code_cell(i, cell, show_code, limit)
        out_lines.extend(summary.lines)
        executed_code_cells += int(summary.was_run)
        if summary.exec_count is not None:
            exec_counts.append(summary.exec_count)

    out_lines.append(_execution_footer(executed_code_cells, total_code_cells, exec_counts))
    return "\n".join(out_lines)


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notebook", help="Path to the .ipynb file")
    parser.add_argument("--code", action="store_true", help="Print full cell code")
    parser.add_argument(
        "--max", type=_positive_int, default=1500, help="Max characters per text output"
    )
    args = parser.parse_args(argv)
    if not args.notebook.lower().endswith(".ipynb"):
        parser.error(f"Expected a .ipynb file, got: {args.notebook}")
    try:
        print(summarize_notebook(args.notebook, show_code=args.code, limit=args.max))
    except (OSError, json.JSONDecodeError, ValueError, UnicodeDecodeError) as exc:
        print(f"Error reading {args.notebook}: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
