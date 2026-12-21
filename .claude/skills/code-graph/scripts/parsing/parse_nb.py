"""Safe `.ipynb` and `# %%` percent-script cell extraction (never reads outputs)."""

from __future__ import annotations

import io
import json
import re
import tokenize
from pathlib import Path

from core.model import NotebookCell

_MAGIC_RE = re.compile(r"^\s*(?:%%|%|!|\?)")
_CELL_MAGIC_RE = re.compile(r"^\s*%%([A-Za-z0-9_]+)")
_NON_PY_CELL_MAGICS = frozenset(
    {"bash", "sh", "sql", "html", "javascript", "js", "writefile", "latex", "markdown", "md"}
)
_PERCENT_RE = re.compile(r"^\s*#\s*(?:%%|COMMAND ----------)(.*)$")
_MD_HEAD_RE = re.compile(r"^\s*#+\s*(.+?)\s*$")
_COMMENT_PREFIX_RE = re.compile(r"^\s*# ?")
_FSTRING_START = getattr(tokenize, "FSTRING_START", None)
_FSTRING_END = getattr(tokenize, "FSTRING_END", None)
_FSTRING_MIDDLE = getattr(tokenize, "FSTRING_MIDDLE", None)


def _multiline_string_lines(source: str) -> set[int]:
    """Line numbers (1-indexed) inside multiline strings/f-strings (excluding start line)."""
    interior: set[int] = set()
    fstring_starts: list[int] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.STRING and tok.end[0] > tok.start[0]:
                interior.update(range(tok.start[0] + 1, tok.end[0] + 1))
            elif _FSTRING_START is not None and tok.type == _FSTRING_START:
                fstring_starts.append(tok.start[0])
            elif _FSTRING_MIDDLE is not None and tok.type == _FSTRING_MIDDLE:
                if fstring_starts and tok.end[0] > fstring_starts[-1]:
                    interior.update(
                        range(max(tok.start[0], fstring_starts[-1] + 1), tok.end[0] + 1)
                    )
            elif _FSTRING_END is not None and tok.type == _FSTRING_END and fstring_starts:
                start = fstring_starts.pop()
                if tok.end[0] > start:
                    interior.update(range(start + 1, tok.end[0] + 1))
    except (tokenize.TokenError, IndentationError):
        return set()
    return interior


def _strip_magics(source: str) -> str:
    lines = source.splitlines(keepends=True)
    if (
        lines
        and (m := _CELL_MAGIC_RE.match(lines[0]))
        and m.group(1).lower() in _NON_PY_CELL_MAGICS
    ):
        return "".join(
            f"# MAGIC {ln.rstrip()}" + ("\n" if ln.endswith("\n") else "") for ln in lines
        )
    interior = _multiline_string_lines(source)
    return "".join(
        f"# MAGIC {ln.rstrip()}" + ("\n" if ln.endswith("\n") else "")
        if idx not in interior and _MAGIC_RE.match(ln)
        else ln
        for idx, ln in enumerate(lines, start=1)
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
