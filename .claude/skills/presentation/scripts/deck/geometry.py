"""Shared pure-Python layout geometry, schema constants, and sizing helpers.

Imported by both `renderers.py` and `validate.py` so `check()` and `build()` never drift.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .metrics import (
    ParaSpec,
    count_wrapped_lines,
    estimate_paras_h,
    fit_block_scale,
    fit_single_line,
    fit_wrapped_size,
    measure_line_in,
    tokenize_inline,
)
from .themes import SlideContext

# --- Canvas geometry (16:9 widescreen, inches) ---
W, H = 13.333, 7.5
LEFT = 0.78
WIDTH = W - 2 * LEFT
FOOTER_LINE_Y = 6.90
BODY_BOTTOM = 6.66
FOOTNOTE_BOTTOM = FOOTER_LINE_Y - 0.11  # 6.79"
FOOTNOTE_BODY_GAP = 0.16
FOOTNOTE_MAX_H = 0.62
CALLOUT_PANEL_W = 5.95
CALLOUT_RIGHT_X = CALLOUT_PANEL_W + 0.45
CALLOUT_CONTENT_W = W - CALLOUT_RIGHT_X - LEFT
SPLIT_LEFT_W = 3.45
SPLIT_PANEL_W = SPLIT_LEFT_W + 0.80
SPLIT_TITLE_W = SPLIT_LEFT_W - 0.30
SPLIT_RIGHT_X = SPLIT_PANEL_W + 0.55
SPLIT_RIGHT_W = W - SPLIT_RIGHT_X - LEFT
SPLIT_BODY_Y = 1.05
STATEMENT_FIT_W = WIDTH - 0.70 - 0.55
NUMBERED_W = WIDTH - 0.40
TEXT_PLAIN_W = WIDTH - 0.40
COMBO_IMAGE_COMPANION_W = 4.45
COMBO_CODE_W = 6.95
COMBO_CODE_GAP = 0.33
COMBO_CODE_COMPANION_W = WIDTH - COMBO_CODE_W - COMBO_CODE_GAP
GRID_TEXT_H_PAD = 0.16

VALID_TYPES = frozenset({"summary", "tldr", "agenda", "section", "content", "conclusion", "thanks"})
TAKEAWAY_TYPES = frozenset({"summary", "tldr", "conclusion"})
TAKEAWAY_EVIDENCE = frozenset({"bullets", "numbered", "text"})
TITLES = {
    "summary": "Summary",
    "tldr": "TL;DR",
    "conclusion": "Conclusion",
    "agenda": "Agenda",
    "thanks": "Thank you",
}
NUMERIC_RE = re.compile(r"^[+\-~$€£]?\d[\d,.\s]*(?:%|x|k|m|b|ms|s|pts?)?$", re.I)
SECTION_NUM_RE = re.compile(r"^(?:section\s+\d+[:.\)\-]?|\d{1,2}[:.\)])\s+", re.I)
ALLOWED_COMBOS = (
    {"image", "bullets"},
    {"code", "bullets"},
    {"stats", "bullets"},
    {"table", "bullets"},
    {"image", "text"},
    {"code", "text"},
    {"stats", "text"},
    {"table", "text"},
)
LIMITS: dict[str, tuple[int, str]] = {
    "stats": (4, "stats"),
    "flow": (5, "steps"),
    "compare": (3, "columns"),
    "numbered": (6, "numbered items"),
    "bars": (8, "bars"),
    "table": (6, "table rows"),
}
MIN_LIMITS: dict[str, tuple[int, str]] = {
    "stats": (2, "stats"),
    "flow": (3, "steps"),
    "compare": (2, "columns"),
}
EVIDENCE_KEYS = (
    "statement",
    "text",
    "bullets",
    "numbered",
    "stats",
    "bars",
    "compare",
    "flow",
    "grid",
    "table",
    "image",
    "images",
    "code",
)


def content_header_metrics(
    kicker: str, title: str, subtitle: str, ctx: SlideContext
) -> tuple[float, float, float, float, float]:
    """Return `(title_sz, title_h, sub_sz, sub_h, body_top_y)` for a content slide header."""
    y = 0.42
    if kicker:
        y += 0.30
    t_sz, _, t_h = fit_wrapped_size(
        title,
        WIDTH,
        max_h=0.92,
        max_sz=26.0,
        min_sz=19.0,
        bold=True,
        serif=ctx.theme.heading_serif,
        line_spacing=1.12,
        rich=False,
        max_lines=2,
    )
    y += t_h + 0.10
    sub_sz, sub_h = 0.0, 0.0
    if subtitle:
        sub_sz, _, sub_h = fit_wrapped_size(
            subtitle,
            WIDTH,
            max_h=0.58,
            max_sz=14.0,
            min_sz=11.0,
            line_spacing=1.30,
            rich=True,
        )
        y += sub_h + 0.14
    return t_sz, t_h, sub_sz, sub_h, y + 0.24


def callout_header_metrics(
    kicker: str, title: str, ctx: SlideContext
) -> tuple[float, float, float]:
    """Return `(title_sz, title_h, body_top_y)` for a split callout slide's right pane."""
    y = 0.72
    if kicker:
        y += 0.30
    t_sz, t_h = 0.0, 0.0
    if title:
        t_sz, _, t_h = fit_wrapped_size(
            title,
            CALLOUT_CONTENT_W,
            max_h=1.10,
            max_sz=26.0,
            min_sz=19.0,
            bold=True,
            serif=ctx.theme.heading_serif,
        )
        y += t_h + 0.24
    return t_sz, t_h, y


def resolve_kicker(d: dict[str, Any], kind: str, section_count: int, current_section: str) -> str:
    if "kicker" in d:
        return str(d["kicker"])
    if kind in {"summary", "tldr"}:
        return "SUMMARY"
    if kind == "conclusion":
        return "CONCLUSION"
    if current_section:
        return f"{section_count:02d} · {current_section}"
    return ""


def normalize_footnotes(raw: Any) -> list[str]:
    if isinstance(raw, str):
        return [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if isinstance(raw, list):
        return [str(it).strip() for it in raw if str(it).strip()]
    return []


def fit_footnote_paras(
    lines: list[str], width_in: float, ctx: SlideContext
) -> tuple[list[ParaSpec], float, bool]:
    def _build(sz: float, ls: float, sp: float) -> list[ParaSpec]:
        return [
            ParaSpec(
                text=ln,
                size=sz,
                color=ctx.pal.muted,
                font=ctx.theme.body_font,
                line_spacing=ls,
                space_after=sp,
                rich=True,
                bold_color=ctx.pal.ink,
                code_color=ctx.pal.accent_dark,
            )
            for ln in lines
        ]

    last_paras: list[ParaSpec] = []
    last_h = 0.0
    for sz, ls, sp in ((10.0, 1.24, 2.5), (9.5, 1.22, 2.0), (9.0, 1.20, 1.5)):
        paras = _build(sz, ls, sp)
        est_h = estimate_paras_h(paras, width_in)
        last_paras, last_h = paras, est_h
        if est_h <= FOOTNOTE_MAX_H * 0.98:
            return paras, est_h, True
    return last_paras, last_h, False


def footnote_layout(
    raw: Any, width_in: float, ctx: SlideContext
) -> tuple[list[ParaSpec], float, float, float, bool]:
    lines = normalize_footnotes(raw)
    if not lines:
        return [], 0.0, FOOTNOTE_BOTTOM, BODY_BOTTOM, True
    paras, est_h, ok = fit_footnote_paras(lines, width_in, ctx)
    fn_h = max(0.20, min(FOOTNOTE_MAX_H, est_h + 0.03))
    fn_y = FOOTNOTE_BOTTOM - fn_h
    body_bottom = min(BODY_BOTTOM, fn_y - FOOTNOTE_BODY_GAP)
    return paras, fn_h, fn_y, body_bottom, ok


def flatten_bullet_items(items: list[Any]) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for it in items:
        if isinstance(it, dict):
            out.append((str(it.get("text", "")), 0))
            for sub in it.get("sub", []):
                out.append((str(sub), 1))
        else:
            out.append((str(it), 0))
    return out


def fit_bullet_list_paras(
    items: list[Any],
    w: float,
    h: float,
    ctx: SlideContext,
    max_sz: float = 16.5,
    space: float = 12.0,
    lead: str = "",
) -> tuple[list[ParaSpec], bool]:
    flat = flatten_bullet_items(items)
    if not flat and not lead:
        return [], True
    total = len(flat)
    size = max_sz - (1.0 if total >= 6 else 0.0)
    sp = space * (0.85 if total >= 6 else 1.0)
    body_font = ctx.theme.body_font
    pal = ctx.pal

    def _build(sc: float) -> list[ParaSpec]:
        paras: list[ParaSpec] = []
        if lead:
            paras.append(
                ParaSpec(
                    text=lead,
                    size=max(12.0, round((size + 1.0) * sc, 1)),
                    color=pal.ink,
                    bold=True,
                    font=body_font,
                    line_spacing=1.22,
                    space_after=max(6.0, round(sp * 1.15 * sc, 1)),
                    rich=True,
                    bold_color=pal.accent_dark,
                    code_color=pal.accent_dark,
                )
            )
        for text, level in flat:
            b_sz = max(11.0 if level == 0 else 10.5, round((size - level * 2.0) * sc, 1))
            paras.append(
                ParaSpec(
                    text=text,
                    size=b_sz,
                    color=pal.text if level == 0 else pal.muted,
                    font=body_font,
                    line_spacing=1.26,
                    space_after=max(4.0, round((sp if level == 0 else sp * 0.55) * sc, 1)),
                    rich=True,
                    bold_color=pal.ink,
                    code_color=pal.accent_dark,
                    bullet_color=pal.accent if level == 0 else pal.border_strong,
                    indent_in=0.24 if level == 0 else 0.50,
                    bullet_char="•" if level == 0 else "–",
                    bullet_level=level,
                )
            )
        return paras

    paras, _, ok = fit_block_scale(_build, w, h, (1.0, 0.94, 0.88, 0.82, 0.76, 0.70, 0.65))
    return paras, ok


def fit_indexed_rows(
    items: list[Any], w: float, h: float
) -> tuple[float, float, list[float], bool]:
    n = max(1, len(items))
    gap = 0.22
    num_w = 0.52
    txt_w = max(0.50, w - num_w - 0.14)
    base_sz = 16.5 if n <= 3 else (15.5 if n == 4 else 14.5)
    last: tuple[float, float, list[float]] = (base_sz, 0.5, [])
    for sc in (1.0, 0.94, 0.88, 0.82, 0.76, 0.70):
        sz = max(11.5, round(base_sz * sc, 1))
        heights = [
            count_wrapped_lines(str(it), txt_w, sz, rich=True) * (sz / 72.0) * 1.28 + 0.08
            for it in items
        ]
        row_gap = gap * sc
        total_h = sum(heights) + row_gap * (n - 1)
        last = (sz, row_gap, heights)
        if total_h <= h * 0.98:
            return sz, row_gap, heights, True
    return last[0], last[1], last[2], False


def statement_parts(raw: Any) -> tuple[str, str, str]:
    if isinstance(raw, dict):
        return (
            str(raw.get("text", "")),
            str(raw.get("subtext", "")),
            str(raw.get("attribution", "")),
        )
    return str(raw), "", ""


def fit_statement_paras(
    raw: Any, w: float, h: float, ctx: SlideContext
) -> tuple[list[ParaSpec], float, bool]:
    text, subtext, attr = statement_parts(raw)
    theme, pal = ctx.theme, ctx.pal
    q_max = 31.0 if len(text) < 100 else (26.0 if len(text) < 180 else 22.0)

    def _build(sc: float) -> list[ParaSpec]:
        q_sz = max(16.0, round(q_max * sc, 1))
        paras = [
            ParaSpec(
                text=text,
                size=q_sz,
                color=pal.ink,
                bold=True,
                font=theme.heading_font,
                serif=theme.heading_serif,
                line_spacing=1.22,
                space_after=14.0 if (subtext or attr) else 0.0,
                rich=True,
                bold_color=pal.accent_dark,
                code_color=pal.accent_dark,
            )
        ]
        if subtext:
            paras.append(
                ParaSpec(
                    text=subtext,
                    size=max(12.5, round(15.5 * sc, 1)),
                    color=pal.muted,
                    font=theme.body_font,
                    line_spacing=1.34,
                    space_after=10.0 if attr else 0.0,
                    rich=True,
                    bold_color=pal.ink,
                    code_color=pal.accent_dark,
                )
            )
        if attr:
            paras.append(
                ParaSpec(
                    text=f"— {attr}",
                    size=max(11.0, round(12.5 * sc, 1)),
                    color=pal.accent_dark,
                    font=theme.body_font,
                    line_spacing=1.2,
                    rich=False,
                )
            )
        return paras

    return fit_block_scale(_build, w, h, (1.0, 0.92, 0.85, 0.78, 0.72, 0.66))


def normalize_text_blocks(raw: Any) -> list[tuple[str, str]]:
    if isinstance(raw, str):
        return [("", p.strip()) for p in raw.split("\n\n") if p.strip()]
    if isinstance(raw, list):
        out: list[tuple[str, str]] = []
        for it in raw:
            if isinstance(it, dict):
                out.append((str(it.get("title", "")).strip(), str(it.get("text", "")).strip()))
            elif str(it).strip():
                out.append(("", str(it).strip()))
        return out
    return []


def fit_text_blocks_paras(
    blocks: list[tuple[str, str]],
    w: float,
    h: float,
    ctx: SlideContext,
    base_sz: float | None = None,
) -> tuple[list[ParaSpec], float, bool]:
    n = max(1, len(blocks))
    sz = base_sz if base_sz is not None else (17.0 if n == 1 else (15.5 if n == 2 else 14.5))
    body_font = ctx.theme.body_font
    pal = ctx.pal

    def _build(sc: float) -> list[ParaSpec]:
        p_sz = max(11.5, round(sz * sc, 1))
        return [
            ParaSpec(
                text=body,
                size=p_sz,
                color=pal.text,
                font=body_font,
                line_spacing=1.34,
                space_after=max(8.0, round(14.0 * sc, 1)) if idx < n - 1 else 0.0,
                rich=True,
                bold_color=pal.ink,
                code_color=pal.accent_dark,
            )
            for idx, (_, body) in enumerate(blocks)
        ]

    return fit_block_scale(_build, w, h, (1.0, 0.94, 0.88, 0.82, 0.76, 0.70))


def build_labeled_block_paras(
    blocks: list[tuple[str, str]],
    ctx: SlideContext,
    t_sz: float,
    b_sz: float,
    b_sp: float,
) -> list[ParaSpec]:
    theme, pal = ctx.theme, ctx.pal
    paras: list[ParaSpec] = []
    for idx, (title, body) in enumerate(blocks):
        if title:
            paras.append(
                ParaSpec(
                    text=title,
                    size=t_sz,
                    color=pal.ink,
                    bold=True,
                    font=theme.heading_font,
                    serif=theme.heading_serif,
                    line_spacing=1.16,
                    space_after=3.5 if body else (b_sp if idx < len(blocks) - 1 else 0.0),
                    rich=False,
                )
            )
        if body:
            paras.append(
                ParaSpec(
                    text=body,
                    size=b_sz,
                    color=pal.text,
                    font=theme.body_font,
                    line_spacing=1.30,
                    space_after=b_sp if idx < len(blocks) - 1 else 0.0,
                    rich=True,
                    bold_color=pal.ink,
                    code_color=pal.accent_dark,
                )
            )
    return paras


def fit_labeled_text_layout(
    blocks: list[tuple[str, str]],
    w: float,
    h: float,
    ctx: SlideContext,
    title_base: float = 17.0,
    body_base: float = 15.0,
) -> tuple[float, float, float, bool]:
    gap = 0.24 if len(blocks) <= 2 else 0.20
    last = (title_base, body_base, gap)
    for sc in (1.0, 0.94, 0.88, 0.82, 0.76, 0.70):
        t_sz = max(12.5, round(title_base * sc, 1))
        b_sz = max(11.0, round(body_base * sc, 1))
        row_gap = gap * sc
        total_h = sum(
            estimate_paras_h(build_labeled_block_paras([blk], ctx, t_sz, b_sz, 0.0), w)
            for blk in blocks
        ) + row_gap * max(0, len(blocks) - 1)
        last = (t_sz, b_sz, row_gap)
        if total_h <= h * 0.98:
            return t_sz, b_sz, row_gap, True
    return last[0], last[1], last[2], False


def fit_title_and_text_paras(
    title: str,
    text: str,
    w: float,
    h: float,
    ctx: SlideContext,
    t_sz: float,
    b_sz: float,
    tag: str = "",
) -> tuple[list[ParaSpec], bool]:
    theme, pal = ctx.theme, ctx.pal

    def _build(sc: float) -> list[ParaSpec]:
        paras: list[ParaSpec] = []
        if tag:
            paras.append(
                ParaSpec(
                    text=tag.upper(),
                    size=max(8.5, round(9.5 * sc, 1)),
                    color=pal.accent_dark,
                    bold=True,
                    font=theme.body_font,
                    line_spacing=1.1,
                    space_after=4.0,
                    tracking=1.0,
                    rich=False,
                )
            )
        paras.append(
            ParaSpec(
                text=title,
                size=max(12.0, round(t_sz * sc, 1)),
                color=pal.ink,
                bold=True,
                font=theme.heading_font,
                serif=theme.heading_serif,
                line_spacing=1.16,
                space_after=6.0 if text else 0.0,
                rich=False,
            )
        )
        if text:
            paras.append(
                ParaSpec(
                    text=text,
                    size=max(10.5, round(b_sz * sc, 1)),
                    color=pal.text,
                    font=theme.body_font,
                    line_spacing=1.28,
                    rich=True,
                    bold_color=pal.ink,
                    code_color=pal.accent_dark,
                )
            )
        return paras

    paras, _, ok = fit_block_scale(_build, w, h, (1.0, 0.94, 0.88, 0.82, 0.76, 0.70))
    return paras, ok


def compare_geom(n: int, total_w: float) -> tuple[float, float, float, float]:
    gap = 0.42 if n <= 2 else 0.30
    cw = (total_w - gap * (n - 1)) / max(1, n)
    base_sz = 15.5 if n <= 2 else 14.0
    space = 12.0 if n <= 2 else 10.0
    return gap, cw, base_sz, space


def measure_compare_header_h(
    col: dict[str, Any], w: float, serif: bool, base_sz: float = 19.0
) -> tuple[float, float, float]:
    t_sz, _, title_h = fit_wrapped_size(
        str(col.get("title", "")),
        w,
        max_h=0.80,
        max_sz=base_sz,
        min_sz=14.0,
        bold=True,
        serif=serif,
        line_spacing=1.12,
        rich=False,
        max_lines=2,
    )
    sub = str(col.get("subtitle", "")).strip()
    if sub:
        sub_h = count_wrapped_lines(sub, w, 12.0, rich=True) * (12.0 / 72.0) * 1.18
        return title_h + 0.08 + sub_h + 0.24, t_sz, title_h
    return title_h + 0.24, t_sz, title_h


def fit_compare_col_paras(
    col: dict[str, Any], w: float, h: float, ctx: SlideContext, base_sz: float, space: float
) -> tuple[list[ParaSpec], bool]:
    if col.get("text"):
        blocks = normalize_text_blocks(col["text"])
        if any(t for t, _ in blocks):
            t_sz, b_sz, gap, ok = fit_labeled_text_layout(
                blocks, w, h, ctx, title_base=base_sz + 0.5, body_base=base_sz
            )
            return build_labeled_block_paras(blocks, ctx, t_sz, b_sz, gap * 72.0), ok
        paras, _, ok = fit_text_blocks_paras(blocks, w, h, ctx, base_sz=base_sz)
        return paras, ok
    return fit_bullet_list_paras(col.get("bullets", []), w, h, ctx, max_sz=base_sz, space=space)


def stats_band_h(items: list[dict[str, Any]], w: float, h: float, ctx: SlideContext) -> float:
    n = max(1, len(items))
    gap = 0.42
    cw = (w - gap * (n - 1)) / n
    max_h = 0.0
    for it in items:
        v_sz = fit_single_line(
            str(it.get("value", "")),
            cw,
            40.0 if n <= 3 else 34.0,
            22.0,
            bold=True,
            serif=ctx.theme.heading_serif,
        )
        lbl_h = (
            count_wrapped_lines(str(it.get("label", "")), cw, 13.0, rich=True)
            * (13.0 / 72.0)
            * 1.25
        )
        delta_h = 0.28 if it.get("delta") else 0.0
        max_h = max(max_h, v_sz / 72.0 * 1.08 + 0.14 + lbl_h + delta_h + 0.16)
    return min(max(1.35, max_h), min(2.25, h * 0.44))


def grid_geom(n: int, w: float, h: float) -> tuple[int, int, float, float, float, float]:
    cols = {2: 2, 3: 3, 4: 2, 6: 3}.get(n, 2)
    rows = max(1, (n + cols - 1) // cols)
    gx = 0.42 if cols == 2 else 0.34
    gy = 0.34 if rows == 2 else 0.28
    cw = (w - gx * (cols - 1)) / cols
    ch = (h - gy * (rows - 1)) / rows
    return cols, rows, gx, gy, cw, ch


def plain_text(value: Any) -> str:
    return "".join(seg for seg, _, _ in tokenize_inline(str(value), rich=True))


def is_numeric_col(rows: list[list[Any]], c: int) -> bool:
    vals = [str(r[c]).strip() for r in rows[1:] if c < len(r) and str(r[c]).strip()]
    if not vals:
        return False
    hits = sum(1 for v in vals if NUMERIC_RE.match(v))
    return hits >= max(1, int(round(len(vals) * 0.7)))


def table_col_widths(rows: list[list[Any]], cols: int, total_w: float) -> list[float]:
    raw_w: list[float] = []
    for c in range(cols):
        mx = 0.70
        for r_idx, row in enumerate(rows):
            if c < len(row):
                txt = plain_text(row[c])
                sz = 12.0 if r_idx == 0 else 13.0
                mx = max(mx, measure_line_in(txt, sz, bold=(r_idx == 0), rich=False) + 0.32)
        raw_w.append(mx)
    total_raw = sum(raw_w) or 1.0
    if total_raw <= total_w:
        extra = (total_w - total_raw) / cols
        return [w + extra for w in raw_w]
    return [w * total_w / total_raw for w in raw_w]


def fit_table_layout(
    rows: list[list[Any]], col_widths: list[float], max_h: float
) -> tuple[float, list[float], float, bool]:
    n_rows = len(rows)
    last = (11.0, [0.36] * n_rows, 0.36 * n_rows)
    for sz in (13.0, 12.5, 12.0, 11.5, 11.0, 10.0, 9.5):
        h_sz = max(9.5, sz - 0.5)
        heights: list[float] = []
        for r_idx, row in enumerate(rows):
            is_hdr = r_idx == 0
            font_sz = h_sz if is_hdr else sz
            max_lines = 1
            for c_idx, cell in enumerate(row):
                cw = col_widths[c_idx] - 0.22 if c_idx < len(col_widths) else 1.0
                max_lines = max(
                    max_lines,
                    count_wrapped_lines(
                        str(cell), max(0.35, cw), font_sz, bold=is_hdr, rich=not is_hdr
                    ),
                )
            pad = 0.16 if is_hdr else 0.14
            heights.append(max(0.36 if is_hdr else 0.38, max_lines * (font_sz / 72.0) * 1.24 + pad))
        total_h = sum(heights)
        last = (sz, heights, total_h)
        if total_h <= max_h * 0.98:
            return sz, heights, total_h, True
    return last[0], last[1], last[2], False


def table_band_h(rows: list[list[Any]], total_w: float, max_h: float) -> float:
    if not rows:
        return 0.0
    cols = max(len(r) for r in rows)
    cw = table_col_widths(rows, cols, total_w)
    _, _, total_h, _ = fit_table_layout(rows, cw, max_h)
    return min(max_h, total_h)


def image_parts(spec: Any) -> tuple[str, str]:
    if isinstance(spec, str):
        return spec.strip(), ""
    if isinstance(spec, dict):
        return str(spec.get("path", "")).strip(), str(spec.get("caption", "")).strip()
    return "", ""


def resolve_image(base: Path, rel: str) -> Path | None:
    if not rel:
        return None
    p = Path(rel)
    if p.is_absolute():
        return p
    cand = base / p
    if cand.is_file():
        return cand
    for parent in base.parents:
        alt = parent / p
        if alt.is_file():
            return alt
    return cand


def code_lines(block: dict[str, Any]) -> list[str]:
    if "lines" in block and isinstance(block["lines"], list):
        return [str(ln) for ln in block["lines"]]
    return str(block.get("snippet", "")).splitlines()


def code_usable_width(has_side: bool, num_blocks: int) -> float:
    w = 6.95 if has_side else ((WIDTH - 0.34) / 2 if num_blocks > 1 else WIDTH)
    return max(0.80, w - 0.24 - 0.48 - 0.18)


def code_header_h(block: dict[str, Any]) -> float:
    return 0.44 if (block.get("title") or block.get("tone") or block.get("badge")) else 0.0


def fit_code_layout(lines: list[str], inner_w: float, code_h: float) -> tuple[float, float, bool]:
    if not lines:
        return 10.5, 0.22, True
    n = len(lines)
    max_len_line = max(lines, key=len)
    last = (8.5, max(0.18, code_h / n))
    for sz in (11.5, 11.0, 10.5, 10.0, 9.5, 9.0, 8.5):
        rhs = max(0.18, (sz / 72.0) * 1.42)
        fits_w = measure_line_in(max_len_line, sz, mono=True, rich=False) <= inner_w
        fits_h = rhs * n <= code_h * 0.98
        last = (sz, rhs)
        if fits_w and fits_h:
            return sz, rhs, True
    fits_w = measure_line_in(max_len_line, 8.5, mono=True, rich=False) <= inner_w
    fits_h = last[1] * n <= code_h * 0.98
    return last[0], last[1], fits_w and fits_h
