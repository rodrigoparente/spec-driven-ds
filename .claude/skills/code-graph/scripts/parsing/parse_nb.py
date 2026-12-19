"""Safe `.ipynb` and `# %%` percent-script cell extraction (never reads outputs)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from core.model import NotebookCell

_MAGIC_RE = re.compile(r"^\s*(?:%%|%|!|\?)")
_PERCENT_RE = re.compile(r"^\s*#\s*(?:%%|COMMAND ----------)(.*)$")
_MD_HEAD_RE = re.compile(r"^\s*#+\s*(.+?)\s*$")
_COMMENT_PREFIX_RE = re.compile(r"^\s*# ?")


def _strip_magics(source: str) -> str:
    return "".join(
        f"# MAGIC {ln.rstrip()}" + ("\n" if ln.endswith("\n") else "")
        if _MAGIC_RE.match(ln)
        else ln
        for ln in source.splitlines(keepends=True)
    )


def _md_heading(text: str) -> str:
    for line in text.splitlines():
        if m := _MD_HEAD_RE.match(line):
            return m.group(1).strip()
    return ""


def parse_ipynb_source(abs_path: Path) -> tuple[str, list[NotebookCell]] | None:
    """Read ONLY code cell sources and markdown headings from `.ipynb`, never outputs."""
    data = json.loads(abs_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("cells"), list):
        return None
    parts: list[str] = []
    cells: list[NotebookCell] = []
    cursor, heading, idx = 1, "", 0
    for cell in data["cells"]:
        if not isinstance(cell, dict):
            continue
        ctype, raw = cell.get("cell_type"), cell.get("source", "")
        text = "".join(raw) if isinstance(raw, list) else str(raw)
        if ctype == "markdown":
            heading = _md_heading(text) or heading
        elif ctype == "code":
            idx += 1
            body = _strip_magics(text).rstrip("\n")
            end = cursor + body.count("\n")
            cells.append(NotebookCell(idx, heading or f"Cell {idx}", cursor, end))
            heading = ""
            parts.append(body + "\n")
            cursor = end + 1
    return "".join(parts), cells


def extract_percent_cells(source: str) -> list[NotebookCell]:
    """Detect `# %%` / `# COMMAND ----------` cells in a Python script."""
    lines = source.splitlines()
    markers: list[tuple[int, bool, str]] = []
    for idx, line in enumerate(lines, start=1):
        if m := _PERCENT_RE.match(line):
            meta = m.group(1).strip()
            is_md = "[markdown]" in meta.lower() or meta.lower().startswith("md")
            markers.append((idx, is_md, re.sub(r"\[markdown\]", "", meta, flags=re.I).strip()))
    if not markers:
        return []
    cells: list[NotebookCell] = []
    heading, cidx = "", 0
    for i, (start, is_md, title) in enumerate(markers):
        end = (markers[i + 1][0] - 1) if i + 1 < len(markers) else len(lines)
        if is_md:
            # Jupytext comments out markdown lines with one `# ` prefix: `# ## Heading`.
            md_text = "\n".join(_COMMENT_PREFIX_RE.sub("", ln) for ln in lines[start:end])
            heading = _md_heading(md_text) or title or heading
        else:
            cidx += 1
            cells.append(NotebookCell(cidx, heading or title or f"Cell {cidx}", start, end))
            heading = ""
    return cells
