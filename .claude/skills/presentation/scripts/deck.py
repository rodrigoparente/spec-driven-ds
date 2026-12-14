#!/usr/bin/env python3
"""Build an editorial presentation deck (.pptx) from a JSON specification.

Themes: ``paper`` (default), ``swiss``, and ``forest``, with optional custom
``accent`` hex override and per-slide ``emphasis`` (``default``, ``soft``,
``accent``).

Usage:
  uv run --no-sync python .claude/skills/presentation/scripts/deck.py \
    docs/presentations/json/<name>.json [out.pptx]
Requires `python-pptx` (installed via `uv sync --group docs`).
"""

from __future__ import annotations

import json
import math
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

try:
    from lxml import etree
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.util import Inches, Pt
except ImportError:
    if __name__ == "__main__":
        sys.exit(
            "python-pptx is not installed. Run `uv sync --group docs` first, then run "
            "`uv run --no-sync python .claude/skills/presentation/scripts/deck.py ...`."
        )
    raise

# --- Geometry & constants ---
W, H = 13.333, 7.5  # 16:9 widescreen, inches
LEFT = 0.78
WIDTH = W - 2 * LEFT
FOOTER_LINE_Y = 6.90
BODY_BOTTOM = 6.66
FOOTNOTE_BOTTOM = FOOTER_LINE_Y - 0.11  # 6.79" (0.11" above footer hairline)
FOOTNOTE_BODY_GAP = 0.16  # gap between body bottom and footnote top
FOOTNOTE_MAX_H = 0.62  # up to ~3 lines at 10pt / 4 lines at 9pt
LEFT_, CENTER, RIGHT_ = PP_ALIGN.LEFT, PP_ALIGN.CENTER, PP_ALIGN.RIGHT

CODE_FONT = "Consolas"
VALID_THEMES = {"paper", "swiss", "forest"}
VALID_EMPHASIS = {"default", "soft", "accent"}
VALID_TYPES = {"summary", "tldr", "agenda", "section", "content", "conclusion", "thanks"}
TITLES = {
    "summary": "Summary",
    "tldr": "TL;DR",
    "conclusion": "Conclusion",
    "agenda": "Agenda",
    "thanks": "Thank you",
}

HEX_RE = re.compile(r"^#?[0-9A-Fa-f]{6}$")
INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")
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
LIMITS = {
    "stats": (4, "stats"),
    "flow": (5, "steps"),
    "compare": (3, "columns"),
    "numbered": (6, "numbered items"),
    "bars": (8, "bars"),
    "table": (6, "table rows"),
}


# --- Theme & color engine ---
@dataclass(frozen=True)
class Palette:
    bg: RGBColor
    surface: RGBColor
    tint: RGBColor
    soft_bg: RGBColor
    ink: RGBColor
    text: RGBColor
    muted: RGBColor
    subtle: RGBColor
    border: RGBColor
    border_strong: RGBColor
    accent: RGBColor
    accent_dark: RGBColor
    accent_soft: RGBColor
    accent_border: RGBColor


@dataclass(frozen=True)
class Theme:
    name: str
    heading_font: str
    body_font: str
    heading_serif: bool
    cover_style: str
    section_style: str
    palette: Palette


@dataclass(frozen=True)
class SlideContext:
    theme: Theme
    pal: Palette
    is_accent: bool = False


def _rgb(hex_str: str) -> RGBColor:
    return RGBColor.from_string(hex_str.lstrip("#"))


WHITE = _rgb("FFFFFF")
BLACK = _rgb("000000")

CODE_BG = _rgb("0F172A")
CODE_BORDER = _rgb("334155")
CODE_FG = _rgb("E2E8F0")
CODE_NUM = _rgb("64748B")
CODE_TONES = {
    "info": (_rgb("60A5FA"), _rgb("172554"), _rgb("93C5FD")),
    "bug": (_rgb("FB7185"), _rgb("4C0519"), _rgb("FDA4AF")),
    "fix": (_rgb("34D399"), _rgb("064E3B"), _rgb("6EE7B7")),
}


def _pal(**kw: str) -> Palette:
    return Palette(**{k: _rgb(v) for k, v in kw.items()})


def _blend(c1: RGBColor, c2: RGBColor, t: float) -> RGBColor:
    r = int(round(c1[0] * (1.0 - t) + c2[0] * t))
    g = int(round(c1[1] * (1.0 - t) + c2[1] * t))
    b = int(round(c1[2] * (1.0 - t) + c2[2] * t))
    return RGBColor(max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))


THEMES: dict[str, Theme] = {
    "paper": Theme(
        name="paper",
        heading_font="Georgia",
        body_font="Calibri",
        heading_serif=True,
        cover_style="editorial_bar",
        section_style="editorial_tint",
        palette=_pal(
            bg="FAF8F5",
            surface="FFFFFF",
            tint="F1EBE1",
            soft_bg="F6ECE4",
            ink="18181B",
            text="3F3F46",
            muted="71717A",
            subtle="A1A1AA",
            border="E4DFD7",
            border_strong="CCC4B8",
            accent="B84A24",
            accent_dark="8F3618",
            accent_soft="FBF0E9",
            accent_border="EBC6B3",
        ),
    ),
    "swiss": Theme(
        name="swiss",
        heading_font="Arial",
        body_font="Arial",
        heading_serif=False,
        cover_style="swiss_top",
        section_style="swiss_watermark",
        palette=_pal(
            bg="FFFFFF",
            surface="FFFFFF",
            tint="F2F5FA",
            soft_bg="EDF2FA",
            ink="0F172A",
            text="334155",
            muted="64748B",
            subtle="94A3B8",
            border="E2E8F0",
            border_strong="CBD5E1",
            accent="234E9E",
            accent_dark="1B3D7D",
            accent_soft="EEF3FB",
            accent_border="C2D4F0",
        ),
    ),
    "forest": Theme(
        name="forest",
        heading_font="Georgia",
        body_font="Arial",
        heading_serif=True,
        cover_style="split_band",
        section_style="soft_band",
        palette=_pal(
            bg="F7F9F7",
            surface="FFFFFF",
            tint="E8F0EB",
            soft_bg="EBF3EE",
            ink="13261D",
            text="2E4036",
            muted="5A6E63",
            subtle="8FA196",
            border="D6E0DA",
            border_strong="B8C8BF",
            accent="1E6B4B",
            accent_dark="155138",
            accent_soft="E7F3EC",
            accent_border="B3D6C3",
        ),
    ),
}


def _apply_accent_override(pal: Palette, accent_hex: str) -> Palette:
    base = _rgb(accent_hex)
    return replace(
        pal,
        soft_bg=_blend(pal.bg, base, 0.08),
        accent=base,
        accent_dark=_blend(base, BLACK, 0.22),
        accent_soft=_blend(pal.bg, base, 0.09),
        accent_border=_blend(pal.bg, base, 0.32),
    )


def _resolve_theme(spec: dict[str, Any]) -> Theme:
    raw = str(spec.get("theme") or "paper").lower()
    theme = THEMES.get(raw, THEMES["paper"])
    accent = spec.get("accent")
    if isinstance(accent, str) and HEX_RE.match(accent.strip()):
        return replace(theme, palette=_apply_accent_override(theme.palette, accent.strip()))
    return theme


def _slide_ctx(theme: Theme, emphasis: str = "default") -> SlideContext:
    emp = emphasis if emphasis in VALID_EMPHASIS else "default"
    base = theme.palette
    if emp == "soft":
        pal = replace(base, bg=base.tint, tint=_blend(base.tint, base.ink, 0.04))
        return SlideContext(theme=theme, pal=pal)
    if emp == "accent":
        pal = replace(base, bg=base.soft_bg, tint=_blend(base.soft_bg, base.accent, 0.06))
        return SlideContext(theme=theme, pal=pal, is_accent=True)
    return SlideContext(theme=theme, pal=base)


# --- Text measurement, wrapping & auto-fit ---
@dataclass(frozen=True)
class ParaSpec:
    text: str
    size: float
    color: RGBColor
    bold: bool = False
    font: str = "Calibri"
    serif: bool = False
    align: Any = LEFT_
    line_spacing: float = 1.25
    space_before: float = 0.0
    space_after: float = 0.0
    tracking: float | None = None
    rich: bool = True
    bold_color: RGBColor | None = None
    code_color: RGBColor | None = None
    bullet_color: RGBColor | None = None
    indent_in: float = 0.0
    bullet_char: str = "•"
    bullet_level: int = 0


def _strip_inline(value: str, rich: bool = True) -> list[tuple[str, bool, bool]]:
    if not rich:
        return [(value, False, False)]
    parts: list[tuple[str, bool, bool]] = []
    for seg in INLINE_RE.split(value):
        if not seg:
            continue
        if seg.startswith("**") and seg.endswith("**") and len(seg) > 4:
            parts.append((seg[2:-2], True, False))
        elif seg.startswith("`") and seg.endswith("`") and len(seg) > 2:
            parts.append((seg[1:-1], False, True))
        else:
            parts.append((seg, False, False))
    return parts or [(value, False, False)]


def _char_em(ch: str, mono: bool = False) -> float:
    if mono:
        return 0.63
    if ch in "ilI1!|.,:;'\"`":
        return 0.34
    if ch in " -()[]/tfrj\\":
        return 0.43
    if ch in "MWmw@%&GOQDHNU":
        return 0.83
    if ch.isupper():
        return 0.71
    if ch.isdigit():
        return 0.61
    return 0.52


def _measure_seg_in(
    seg: str,
    size_pt: float,
    bold: bool,
    serif: bool,
    mono: bool,
    tracking_pt: float,
) -> float:
    if not seg:
        return 0.0
    em_sum = sum(_char_em(ch, mono=mono) for ch in seg)
    bold_k = 1.08 if (bold and not mono) else 1.0
    serif_k = 1.05 if (serif and not mono) else 1.0
    safety = 1.03
    track_w = max(0, len(seg) - 1) * tracking_pt / 72.0
    return em_sum * (size_pt / 72.0) * bold_k * serif_k * safety + track_w


def _measure_line_in(
    text: str,
    size_pt: float,
    bold: bool = False,
    serif: bool = False,
    mono: bool = False,
    tracking_pt: float = 0.0,
    rich: bool = True,
) -> float:
    total = 0.0
    for seg, is_b, is_c in _strip_inline(text, rich=rich):
        seg_sz = max(9.0, size_pt - 1.5) if is_c else size_pt
        total += _measure_seg_in(
            seg,
            seg_sz,
            bold=bold or is_b,
            serif=serif and not is_c,
            mono=mono or is_c,
            tracking_pt=tracking_pt,
        )
    return total


def _count_wrapped_lines(
    text: str,
    width_in: float,
    size_pt: float,
    bold: bool = False,
    serif: bool = False,
    mono: bool = False,
    tracking_pt: float = 0.0,
    rich: bool = True,
) -> int:
    if not text:
        return 1
    eff_w = max(0.20, width_in * 0.97)
    lines = 0
    for raw_line in text.split("\n"):
        plain_words = raw_line.split(" ")
        if not raw_line.strip():
            lines += 1
            continue
        cur_w = 0.0
        space_w = _measure_seg_in(" ", size_pt, bold, serif, mono, tracking_pt)
        lines += 1
        for idx, word in enumerate(plain_words):
            ww = _measure_line_in(
                word,
                size_pt,
                bold=bold,
                serif=serif,
                mono=mono,
                tracking_pt=tracking_pt,
                rich=rich,
            )
            if idx == 0:
                if ww > eff_w:
                    extra = math.ceil(ww / eff_w) - 1
                    lines += extra
                    cur_w = ww - extra * eff_w
                else:
                    cur_w = ww
            elif cur_w + space_w + ww <= eff_w:
                cur_w += space_w + ww
            elif ww > eff_w:
                lines += math.ceil(ww / eff_w)
                cur_w = ww % eff_w
            else:
                lines += 1
                cur_w = ww
    return max(1, lines)


def _estimate_paras_h(paras: list[ParaSpec], width_in: float) -> float:
    total = 0.0
    for i, p in enumerate(paras):
        eff_w = max(0.25, width_in - p.indent_in)
        n_lines = _count_wrapped_lines(
            p.text,
            eff_w,
            p.size,
            bold=p.bold,
            serif=p.serif,
            mono=(p.font == CODE_FONT),
            tracking_pt=p.tracking or 0.0,
            rich=p.rich,
        )
        total += n_lines * (p.size / 72.0) * p.line_spacing
        if i > 0:
            total += (paras[i - 1].space_after + p.space_before) / 72.0
    return total


def _fit_single_line(
    text: str,
    width_in: float,
    max_sz: float,
    min_sz: float,
    bold: bool = False,
    serif: bool = False,
    mono: bool = False,
    tracking_pt: float = 0.0,
    rich: bool = False,
) -> float:
    sz = max_sz
    while sz >= min_sz - 1e-6:
        if (
            _measure_line_in(
                text,
                sz,
                bold=bold,
                serif=serif,
                mono=mono,
                tracking_pt=tracking_pt,
                rich=rich,
            )
            <= width_in * 0.96
        ):
            return sz
        sz = round(sz - 0.5, 1)
    return min_sz


def _fit_wrapped_size(
    text: str,
    width_in: float,
    max_h: float,
    max_sz: float,
    min_sz: float,
    bold: bool = False,
    serif: bool = False,
    line_spacing: float = 1.12,
    tracking_pt: float = 0.0,
    rich: bool = False,
    max_lines: int | None = None,
) -> tuple[float, int, float]:
    sz = max_sz
    while sz >= min_sz - 1e-6:
        n_lines = _count_wrapped_lines(
            text,
            width_in,
            sz,
            bold=bold,
            serif=serif,
            tracking_pt=tracking_pt,
            rich=rich,
        )
        est_h = n_lines * (sz / 72.0) * line_spacing
        if est_h <= max_h * 0.98 and (max_lines is None or n_lines <= max_lines):
            return sz, n_lines, est_h
        sz = round(sz - 0.5, 1)
    n_lines = _count_wrapped_lines(
        text,
        width_in,
        min_sz,
        bold=bold,
        serif=serif,
        tracking_pt=tracking_pt,
        rich=rich,
    )
    return min_sz, n_lines, n_lines * (min_sz / 72.0) * line_spacing


def _fit_block_scale(
    build_fn: Any,
    width_in: float,
    max_h_in: float,
    scales: tuple[float, ...] = (1.0, 0.95, 0.90, 0.85, 0.80, 0.75, 0.70),
) -> tuple[list[ParaSpec], float, bool]:
    last_paras: list[ParaSpec] = []
    last_h = 0.0
    for sc in scales:
        paras = build_fn(sc)
        est_h = _estimate_paras_h(paras, width_in)
        last_paras, last_h = paras, est_h
        if est_h <= max_h_in * 0.98:
            return paras, est_h, True
    return last_paras, last_h, False


# --- Low-level OOXML & shape primitives ---
def _set_bg(s: Any, color: RGBColor) -> None:
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = color


def _zero_margins(tf: Any) -> None:
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0


def _tokenize_inline(
    value: str,
    size: float,
    color: RGBColor,
    bold: bool,
    font: str,
    bold_color: RGBColor | None,
    code_color: RGBColor | None,
    rich: bool,
) -> list[tuple[str, float, RGBColor, bool, str]]:
    if not rich:
        return [(value, size, color, bold, font)]
    tokens: list[tuple[str, float, RGBColor, bool, str]] = []
    for part in INLINE_RE.split(value):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            tokens.append((part[2:-2], size, bold_color or color, True, font))
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            tokens.append((part[1:-1], max(9.0, size - 1.5), code_color or color, False, CODE_FONT))
        else:
            tokens.append((part, size, color, bold, font))
    return tokens or [(value, size, color, bold, font)]


def _add_runs(
    p: Any,
    value: str,
    size: float,
    color: RGBColor,
    bold: bool = False,
    font: str = "Calibri",
    tracking: float | None = None,
    bold_color: RGBColor | None = None,
    code_color: RGBColor | None = None,
    rich: bool = True,
) -> None:
    for text, r_size, r_color, r_bold, r_font in _tokenize_inline(
        value, size, color, bold, font, bold_color, code_color, rich
    ):
        r = p.add_run()
        r.text = text
        if r_font == CODE_FONT or text != text.strip():
            r._r.t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        r.font.size = Pt(r_size)
        r.font.bold = r_bold
        r.font.name = r_font
        r.font.color.rgb = r_color
        if tracking is not None:
            r._r.get_or_add_rPr().set("spc", str(int(round(tracking * 100))))


def fill_text(
    tf: Any,
    value: str,
    size: float,
    color: RGBColor,
    bold: bool = False,
    align: Any = LEFT_,
    font: str = "Calibri",
    line_spacing: float | None = None,
    tracking: float | None = None,
    bold_color: RGBColor | None = None,
    code_color: RGBColor | None = None,
    rich: bool = True,
) -> None:
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align
    if line_spacing is not None:
        p.line_spacing = line_spacing
    _add_runs(p, value, size, color, bold, font, tracking, bold_color, code_color, rich)


def _apply_bullet_xml(
    p: Any,
    indent_in: float,
    bullet_color: RGBColor,
    char: str = "•",
    level: int = 0,
) -> None:
    ppr = p._p.get_or_add_pPr()
    ppr.set("marL", str(Inches(indent_in)))
    hanging = 0.20 if level > 0 else indent_in
    ppr.set("indent", str(-Inches(hanging)))
    etree.SubElement(etree.SubElement(ppr, qn("a:buClr")), qn("a:srgbClr"), val=str(bullet_color))
    etree.SubElement(ppr, qn("a:buSzPct"), val="85000")
    etree.SubElement(ppr, qn("a:buChar"), char=char)


def add_paragraphs_box(
    s: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    paras: list[ParaSpec],
    anchor: Any = MSO_ANCHOR.TOP,
) -> Any:
    tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(max(0.10, h)))
    tf = tb.text_frame
    tf.vertical_anchor = anchor
    tf.word_wrap = True
    _zero_margins(tf)
    for i, spec in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = spec.align
        p.line_spacing = spec.line_spacing
        if spec.space_before > 0:
            p.space_before = Pt(spec.space_before)
        if spec.space_after > 0 and i < len(paras) - 1:
            p.space_after = Pt(spec.space_after)
        _add_runs(
            p,
            spec.text,
            spec.size,
            spec.color,
            bold=spec.bold,
            font=spec.font,
            tracking=spec.tracking,
            bold_color=spec.bold_color,
            code_color=spec.code_color,
            rich=spec.rich,
        )
        if spec.bullet_color is not None and spec.indent_in > 0:
            _apply_bullet_xml(
                p,
                spec.indent_in,
                spec.bullet_color,
                char=spec.bullet_char,
                level=spec.bullet_level,
            )
    return tb


def textbox(
    s: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    value: str,
    size: float = 16,
    color: RGBColor | None = None,
    bold: bool = False,
    font: str = "Calibri",
    align: Any = LEFT_,
    anchor: Any = None,
    line_spacing: float | None = None,
    tracking: float | None = None,
    bold_color: RGBColor | None = None,
    code_color: RGBColor | None = None,
    rich: bool = True,
) -> Any:
    tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(max(0.08, h)))
    tb.text_frame.vertical_anchor = anchor or MSO_ANCHOR.TOP
    _zero_margins(tb.text_frame)
    fill_text(
        tb.text_frame,
        value,
        size,
        color or WHITE,
        bold=bold,
        align=align,
        font=font,
        line_spacing=line_spacing,
        tracking=tracking,
        bold_color=bold_color,
        code_color=code_color,
        rich=rich,
    )
    return tb


def box(
    s: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    fill: RGBColor,
    shape: Any = MSO_SHAPE.RECTANGLE,
    border: RGBColor | None = None,
    border_pt: float = 0.75,
) -> Any:
    b = s.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if (style := b._element.find(qn("p:style"))) is not None:
        b._element.remove(style)
    b.fill.solid()
    b.fill.fore_color.rgb = fill
    if border is None:
        b.line.fill.background()
    else:
        b.line.color.rgb = border
        b.line.width = Pt(border_pt)
    return b


def rounded_box(
    s: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    fill: RGBColor,
    border: RGBColor | None = None,
    border_pt: float = 0.75,
    radius: float = 0.06,
) -> Any:
    b = box(s, x, y, w, h, fill, MSO_SHAPE.ROUNDED_RECTANGLE, border=border, border_pt=border_pt)
    if min(w, h) > 0:
        b.adjustments[0] = min(0.5, radius / min(w, h))
    return b


def hairline(s: Any, x: float, y: float, w: float, h: float, color: RGBColor) -> Any:
    return box(s, x, y, w, h, color)


def _add_plain_table(
    s: Any, n_rows: int, n_cols: int, x: float, y: float, w: float, h: float
) -> Any:
    t = s.shapes.add_table(n_rows, n_cols, Inches(x), Inches(y), Inches(w), Inches(h)).table
    t.first_row = t.horz_banding = t.vert_banding = False
    if (style_id := t._tbl.tblPr.find(qn("a:tableStyleId"))) is not None:
        t._tbl.tblPr.remove(style_id)
    return t


def _set_cell_borders(
    cell: Any,
    top: tuple[RGBColor, float] | None = None,
    bottom: tuple[RGBColor, float] | None = None,
    left: tuple[RGBColor, float] | None = None,
    right: tuple[RGBColor, float] | None = None,
) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for tag in ("a:lnL", "a:lnR", "a:lnT", "a:lnB"):
        if (old := tc_pr.find(qn(tag))) is not None:
            tc_pr.remove(old)
    # Borders (<a:ln*>) must precede <a:solidFill> in <a:tcPr> per OOXML schema
    for tag, spec in (("a:lnL", left), ("a:lnR", right), ("a:lnT", top), ("a:lnB", bottom)):
        if spec is None:
            ln = etree.SubElement(tc_pr, qn(tag), w="0")
            etree.SubElement(ln, qn("a:noFill"))
        else:
            color, width_pt = spec
            ln = etree.SubElement(tc_pr, qn(tag), w=str(int(round(width_pt * 12700))))
            etree.SubElement(
                etree.SubElement(ln, qn("a:solidFill")), qn("a:srgbClr"), val=str(color)
            )


# --- Slide framing & chrome ---
def new_slide(
    prs: Any,
    title: str,
    x: float,
    y: float,
    w: float,
    h: float,
    size: float,
    ctx: SlideContext,
    anchor: Any = None,
    tracking: float = -0.25,
    line_spacing: float = 1.12,
) -> Any:
    s = prs.slides.add_slide(prs.slide_layouts[5])  # Title Only keeps title in Outline View
    _set_bg(s, ctx.pal.bg)
    t = s.shapes.title
    t.left, t.top, t.width, t.height = (Inches(v) for v in (x, y, w, h))
    t.text_frame.vertical_anchor = anchor or MSO_ANCHOR.TOP
    _zero_margins(t.text_frame)
    fill_text(
        t.text_frame,
        title,
        size,
        ctx.pal.ink,
        bold=True,
        font=ctx.theme.heading_font,
        line_spacing=line_spacing,
        tracking=tracking,
        rich=False,
    )
    return s


def _add_slide_number(
    s: Any, slide_num: int, color: RGBColor, font: str, x: float, y: float
) -> None:
    tb = textbox(s, x, y, 0.80, 0.28, "", 9.5, color, font=font, align=RIGHT_)
    p = tb.text_frame.paragraphs[0]
    fld = etree.SubElement(
        p._p, qn("a:fld"), id="{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}", type="slidenum"
    )
    rpr = etree.SubElement(fld, qn("a:rPr"), lang="en-US", sz="950", b="1")
    etree.SubElement(etree.SubElement(rpr, qn("a:solidFill")), qn("a:srgbClr"), val=str(color))
    etree.SubElement(rpr, qn("a:latin"), typeface=font)
    etree.SubElement(fld, qn("a:t")).text = str(slide_num)


def _add_content_header(
    prs: Any,
    title: str,
    subtitle: str,
    kicker: str,
    ctx: SlideContext,
    x: float = LEFT,
    w: float = WIDTH,
    body_bottom: float = BODY_BOTTOM,
) -> tuple[Any, float, float]:
    t_sz, _, t_est = _fit_wrapped_size(
        title,
        w,
        max_h=0.98,
        max_sz=26.0,
        min_sz=19.0,
        bold=True,
        serif=ctx.theme.heading_serif,
        line_spacing=1.12,
        tracking_pt=-0.25,
        max_lines=2,
    )
    title_h = max(0.46, t_est)
    s = new_slide(
        prs,
        title,
        x=x,
        y=0.68,
        w=w,
        h=title_h,
        size=t_sz,
        ctx=ctx,
        tracking=-0.25,
        line_spacing=1.12,
    )
    if kicker:
        textbox(
            s,
            x,
            0.40,
            w,
            0.24,
            kicker.upper(),
            size=9.5,
            color=ctx.pal.accent,
            bold=True,
            font=ctx.theme.body_font,
            tracking=1.2,
            rich=False,
        )
    header_bottom = 0.68 + title_h
    if subtitle:
        sub_sz, _, sub_h = _fit_wrapped_size(
            subtitle,
            w,
            max_h=0.52,
            max_sz=13.5,
            min_sz=11.0,
            line_spacing=1.24,
            rich=True,
            max_lines=2,
        )
        sub_y = header_bottom + 0.05
        textbox(
            s,
            x,
            sub_y,
            w,
            sub_h + 0.04,
            subtitle,
            size=sub_sz,
            color=ctx.pal.muted,
            font=ctx.theme.body_font,
            line_spacing=1.24,
            bold_color=ctx.pal.ink,
            code_color=ctx.pal.accent_dark,
        )
        header_bottom = sub_y + sub_h
    rule_y = header_bottom + 0.14
    hairline(s, x, rule_y, w, 0.012, ctx.pal.border)
    if ctx.theme.name == "swiss":
        hairline(s, x, rule_y - 0.008, 0.44, 0.028, ctx.pal.accent)
    if ctx.is_accent:
        box(s, 0, 0, W, 0.06, ctx.pal.accent)
    body_top = rule_y + 0.24
    return s, body_top, body_bottom - body_top


def _normalize_footnotes(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        return [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if item is not None and str(item).strip()]
    text = str(raw).strip()
    return [text] if text else []


def _fit_footnote_paras(
    raw: Any, w: float, ctx: SlideContext
) -> tuple[list[ParaSpec], float, bool]:
    items = _normalize_footnotes(raw)
    if not items:
        return [], 0.0, True
    last_paras: list[ParaSpec] = []
    last_h = 0.0
    for sz in (10.0, 9.5, 9.0):
        paras = [
            ParaSpec(
                text=item,
                size=sz,
                color=ctx.pal.muted,
                font=ctx.theme.body_font,
                line_spacing=1.22,
                space_after=2.5,
                bold_color=ctx.pal.ink,
                code_color=ctx.pal.accent_dark,
                rich=True,
            )
            for item in items
        ]
        est_h = _estimate_paras_h(paras, w)
        last_paras, last_h = paras, est_h
        if est_h <= FOOTNOTE_MAX_H:
            return paras, est_h, True
    return last_paras, last_h, False


def _footnote_layout(
    raw: Any, w: float, ctx: SlideContext
) -> tuple[list[ParaSpec], float, float, float, bool]:
    paras, est_h, ok = _fit_footnote_paras(raw, w, ctx)
    if not paras:
        return [], 0.0, 0.0, BODY_BOTTOM, True
    box_h = min(FOOTNOTE_MAX_H, est_h) + 0.03
    fn_y = FOOTNOTE_BOTTOM - box_h
    body_bottom = min(BODY_BOTTOM, fn_y - FOOTNOTE_BODY_GAP)
    return paras, fn_y, box_h, body_bottom, ok


def _add_footnote(s: Any, paras: list[ParaSpec], x: float, y: float, w: float, h: float) -> None:
    if paras:
        add_paragraphs_box(s, x, y, w, h, paras, anchor=MSO_ANCHOR.BOTTOM)


def _add_footer(
    s: Any,
    slide_num: int,
    source: str,
    deck_title: str,
    ctx: SlideContext,
    x: float = LEFT,
    w: float = WIDTH,
    show_line: bool = True,
) -> None:
    if show_line:
        hairline(s, x, FOOTER_LINE_Y, w, 0.010, ctx.pal.border)
        footer_text = source or deck_title
        if footer_text:
            textbox(
                s,
                x,
                6.98,
                max(1.0, w - 0.90),
                0.28,
                footer_text,
                size=9.5,
                color=ctx.pal.muted if source else ctx.pal.subtle,
                font=ctx.theme.body_font,
                rich=False,
            )
    _add_slide_number(s, slide_num, ctx.pal.subtle, ctx.theme.body_font, x + w - 0.80, 6.98)


# --- Cover, section & thanks slides ---
def _format_meta(spec: dict[str, Any]) -> str:
    author, date = spec.get("author"), spec.get("date")
    if author and date:
        return f"**{author}**  ·  {date}"
    return f"**{author}**" if author else (date or "")


def _render_cover_core(
    prs: Any,
    spec: dict[str, Any],
    ctx: SlideContext,
    tx: float,
    ty: float,
    tw: float,
    sub_w: float,
    kicker_y: float,
    meta_y: float,
    meta_w: float,
    max_sz: float = 44.0,
) -> Any:
    title = spec.get("title", "")
    t_sz, _, t_est = _fit_wrapped_size(
        title,
        tw,
        max_h=2.55,
        max_sz=max_sz,
        min_sz=28.0,
        bold=True,
        serif=ctx.theme.heading_serif,
        line_spacing=1.10,
        tracking_pt=-0.4,
    )
    title_h = max(0.70, t_est)
    s = new_slide(
        prs,
        title,
        x=tx,
        y=ty,
        w=tw,
        h=title_h,
        size=t_sz,
        ctx=ctx,
        tracking=-0.4,
        line_spacing=1.10,
    )
    if kicker := spec.get("kicker"):
        textbox(
            s,
            tx,
            kicker_y,
            tw,
            0.26,
            kicker.upper(),
            size=10.0,
            color=ctx.pal.accent,
            bold=True,
            font=ctx.theme.body_font,
            tracking=1.2,
            rich=False,
        )
    else:
        hairline(s, tx, kicker_y + 0.08, 0.56, 0.045, ctx.pal.accent)
    if sub := spec.get("subtitle"):
        sub_y = ty + title_h + 0.32
        avail_sub_h = max(0.50, meta_y - sub_y - 0.30)
        sub_sz, _, sub_h = _fit_wrapped_size(
            sub, sub_w, avail_sub_h, max_sz=19.0, min_sz=14.0, line_spacing=1.32, rich=True
        )
        textbox(
            s,
            tx,
            sub_y,
            sub_w,
            sub_h + 0.06,
            sub,
            size=sub_sz,
            color=ctx.pal.muted,
            font=ctx.theme.body_font,
            line_spacing=1.32,
            bold_color=ctx.pal.ink,
            code_color=ctx.pal.accent_dark,
        )
    if meta_w > 0:
        hairline(s, tx, meta_y - 0.18, meta_w, 0.012, ctx.pal.border)
        if meta := _format_meta(spec):
            textbox(
                s,
                tx,
                meta_y,
                meta_w,
                0.40,
                meta,
                size=12.5,
                color=ctx.pal.muted,
                font=ctx.theme.body_font,
                bold_color=ctx.pal.ink,
                code_color=ctx.pal.accent_dark,
            )
    return s


def _add_title_slide(prs: Any, spec: dict[str, Any], theme: Theme) -> None:
    style = theme.cover_style
    ctx = _slide_ctx(theme)
    if style == "split_band":
        title = spec.get("title", "")
        t_sz, _, t_est = _fit_wrapped_size(
            title,
            8.15,
            max_h=2.55,
            max_sz=42.0,
            min_sz=28.0,
            bold=True,
            serif=ctx.theme.heading_serif,
            line_spacing=1.10,
        )
        title_h = max(0.70, t_est)
        s = new_slide(
            prs,
            title,
            x=4.35,
            y=1.72,
            w=8.15,
            h=title_h,
            size=t_sz,
            ctx=ctx,
            tracking=-0.4,
            line_spacing=1.10,
        )
        band = box(s, 0, 0, 3.65, H, ctx.pal.tint)
        band._element.getparent().remove(band._element)
        s.shapes._spTree.insert(2, band._element)
        hairline(s, 3.65, 0, 0.012, H, ctx.pal.border)
        if kicker := spec.get("kicker"):
            textbox(
                s,
                0.55,
                1.08,
                2.55,
                0.28,
                kicker.upper(),
                size=10.0,
                color=ctx.pal.accent,
                bold=True,
                font=theme.body_font,
                tracking=1.2,
                rich=False,
            )
        hairline(s, 0.55, 1.48, 0.56, 0.040, ctx.pal.accent)
        if sub := spec.get("subtitle"):
            sub_y = 1.72 + title_h + 0.34
            sub_sz, _, sub_h = _fit_wrapped_size(
                sub, 7.90, 1.60, 19.0, 14.0, line_spacing=1.32, rich=True
            )
            textbox(
                s,
                4.35,
                sub_y,
                7.90,
                sub_h + 0.06,
                sub,
                size=sub_sz,
                color=ctx.pal.muted,
                font=theme.body_font,
                line_spacing=1.32,
                bold_color=ctx.pal.ink,
                code_color=ctx.pal.accent_dark,
            )
        if meta := _format_meta(spec):
            textbox(
                s,
                0.55,
                5.75,
                2.55,
                0.95,
                meta,
                size=12.5,
                color=ctx.pal.muted,
                font=theme.body_font,
                line_spacing=1.35,
                bold_color=ctx.pal.ink,
                code_color=ctx.pal.accent_dark,
            )
    elif style == "swiss_top":
        s = _render_cover_core(
            prs,
            spec,
            ctx,
            tx=0.85,
            ty=1.70,
            tw=10.2,
            sub_w=9.8,
            kicker_y=1.28,
            meta_y=6.24,
            meta_w=10.2,
        )
        box(s, 0, 0, W, 0.08, ctx.pal.accent)
        hairline(s, 11.75, 0.72, 0.014, 5.95, ctx.pal.border)
    else:  # editorial_bar (paper)
        s = _render_cover_core(
            prs,
            spec,
            ctx,
            tx=0.92,
            ty=1.72,
            tw=10.6,
            sub_w=10.0,
            kicker_y=1.30,
            meta_y=6.24,
            meta_w=11.4,
        )
        box(s, 0, 0, 0.08, H, ctx.pal.accent)
    if isinstance(spec.get("notes"), str) and spec["notes"].strip():
        s.notes_slide.notes_text_frame.text = spec["notes"]


def _render_section_ticks(
    s: Any, x: float, y: float, count: int, total: int, on_col: RGBColor, off_col: RGBColor
) -> None:
    if total <= 1:
        return
    gap = 0.07
    tick_w = min(0.24, max(0.08, (2.40 - gap * (total - 1)) / total))
    for i in range(total):
        box(s, x + i * (tick_w + gap), y, tick_w, 0.045, on_col if i + 1 == count else off_col)


def _render_section_two_col(
    prs: Any,
    d: dict[str, Any],
    count: int,
    total: int,
    ctx: SlideContext,
    left_x: float,
    div_x: float | None,
    right_x: float,
    right_w: float,
    num_color: RGBColor,
    kicker_color: RGBColor,
    tick_off: RGBColor,
) -> Any:
    title = d.get("title", "")
    t_sz, _, t_est = _fit_wrapped_size(
        title,
        right_w,
        max_h=2.05,
        max_sz=38.0,
        min_sz=26.0,
        bold=True,
        serif=ctx.theme.heading_serif,
        line_spacing=1.12,
        tracking_pt=-0.35,
    )
    title_h = max(0.60, t_est)
    s = new_slide(
        prs,
        title,
        x=right_x,
        y=2.24,
        w=right_w,
        h=title_h,
        size=t_sz,
        ctx=ctx,
        tracking=-0.35,
        line_spacing=1.12,
    )
    if lbl := d.get("kicker", "SECTION"):
        textbox(
            s,
            left_x,
            2.16,
            2.50,
            0.26,
            lbl.upper(),
            size=9.5,
            color=kicker_color,
            bold=True,
            font=ctx.theme.body_font,
            tracking=1.2,
            rich=False,
        )
    textbox(
        s,
        left_x,
        2.44,
        2.50,
        1.15,
        f"{count:02d}",
        size=68,
        color=num_color,
        bold=True,
        font=ctx.theme.heading_font,
        tracking=-0.6,
        rich=False,
    )
    _render_section_ticks(s, left_x, 3.74, count, total, num_color, tick_off)
    if div_x is not None:
        hairline(s, div_x, 1.65, 0.014, 4.20, ctx.pal.border)
    if sub := d.get("subtitle"):
        sub_y = 2.24 + title_h + 0.24
        sub_sz, _, sub_h = _fit_wrapped_size(
            sub, right_w, max_h=1.40, max_sz=19.0, min_sz=14.0, line_spacing=1.35, rich=True
        )
        textbox(
            s,
            right_x,
            sub_y,
            right_w,
            sub_h + 0.06,
            sub,
            size=sub_sz,
            color=ctx.pal.muted,
            font=ctx.theme.body_font,
            line_spacing=1.35,
            bold_color=ctx.pal.ink,
            code_color=ctx.pal.accent_dark,
        )
    return s


def _add_section_slide(
    prs: Any, d: dict[str, Any], count: int, total: int, slide_num: int, theme: Theme
) -> Any:
    emp = str(d.get("emphasis", "default"))
    style = theme.section_style
    if style == "swiss_watermark" and emp == "default":
        ctx = _slide_ctx(theme)
        title = d.get("title", "")
        t_sz, _, t_est = _fit_wrapped_size(
            title, 7.60, max_h=2.05, max_sz=38.0, min_sz=26.0, bold=True, line_spacing=1.10
        )
        title_h = max(0.60, t_est)
        s = new_slide(prs, title, x=0.85, y=2.26, w=7.60, h=title_h, size=t_sz, ctx=ctx)
        wm_color = _blend(ctx.pal.bg, ctx.pal.ink, 0.10)
        textbox(
            s,
            8.75,
            1.35,
            3.80,
            2.20,
            f"{count:02d}",
            size=132,
            color=wm_color,
            bold=True,
            font=theme.heading_font,
            align=RIGHT_,
            tracking=-2.0,
            rich=False,
        )
        if lbl := d.get("kicker", "SECTION"):
            textbox(
                s,
                0.85,
                1.56,
                6.0,
                0.26,
                lbl.upper(),
                size=9.5,
                color=ctx.pal.accent,
                bold=True,
                tracking=1.2,
                rich=False,
            )
        hairline(s, 0.85, 1.96, 0.65, 0.035, ctx.pal.accent)
        if sub := d.get("subtitle"):
            sub_y = 2.26 + title_h + 0.26
            sub_sz, _, sub_h = _fit_wrapped_size(sub, 7.60, 1.40, 19.0, 14.0, line_spacing=1.35)
            textbox(s, 0.85, sub_y, 7.60, sub_h + 0.06, sub, size=sub_sz, color=ctx.pal.muted)
        _render_section_ticks(s, 0.85, 5.55, count, total, ctx.pal.accent, ctx.pal.border_strong)
    elif style == "soft_band" and emp == "default":
        ctx = _slide_ctx(theme)
        s = _render_section_two_col(
            prs,
            d,
            count,
            total,
            ctx,
            left_x=0.75,
            div_x=None,
            right_x=4.65,
            right_w=7.90,
            num_color=ctx.pal.accent,
            kicker_color=ctx.pal.muted,
            tick_off=ctx.pal.border_strong,
        )
        band = box(s, 0, 0, 3.95, H, ctx.pal.tint)
        band._element.getparent().remove(band._element)
        s.shapes._spTree.insert(2, band._element)
        hairline(s, 3.95, 0, 0.012, H, ctx.pal.border)
    elif style == "editorial_tint" and emp == "default":
        ctx = _slide_ctx(theme, "soft")
        s = _render_section_two_col(
            prs,
            d,
            count,
            total,
            ctx,
            left_x=0.85,
            div_x=3.55,
            right_x=4.10,
            right_w=8.35,
            num_color=ctx.pal.accent,
            kicker_color=ctx.pal.muted,
            tick_off=ctx.pal.border_strong,
        )
    else:
        ctx = _slide_ctx(theme, emp)
        s = _render_section_two_col(
            prs,
            d,
            count,
            total,
            ctx,
            left_x=0.85,
            div_x=3.55,
            right_x=4.10,
            right_w=8.35,
            num_color=ctx.pal.accent,
            kicker_color=ctx.pal.muted,
            tick_off=ctx.pal.border_strong,
        )
        if ctx.is_accent:
            box(s, 0, 0, W, 0.06, ctx.pal.accent)
    _add_footer(s, slide_num, "", "", ctx, show_line=False)
    return s


def _add_thanks_slide(prs: Any, d: dict[str, Any], spec: dict[str, Any], theme: Theme) -> Any:
    emp = str(d.get("emphasis", "default"))
    ctx = _slide_ctx(theme, emp)
    title = d.get("title", TITLES["thanks"])
    is_split = theme.cover_style == "split_band" and emp == "default"
    tx = 4.35 if is_split else 0.92
    tw = 8.15 if is_split else 9.60
    t_sz, _, t_est = _fit_wrapped_size(
        title,
        tw,
        max_h=1.80,
        max_sz=48.0,
        min_sz=30.0,
        bold=True,
        serif=theme.heading_serif,
        line_spacing=1.08,
        tracking_pt=-0.5,
    )
    title_h = max(0.70, t_est)
    s = new_slide(
        prs,
        title,
        x=tx,
        y=2.25,
        w=tw,
        h=title_h,
        size=t_sz,
        ctx=ctx,
        tracking=-0.5,
        line_spacing=1.08,
    )
    hairline(s, tx, 1.98, 0.56, 0.045, ctx.pal.accent)
    if sub := d.get("subtitle"):
        sub_y = 2.25 + title_h + 0.26
        sub_sz, _, sub_h = _fit_wrapped_size(sub, tw, 1.15, 20.0, 14.0, line_spacing=1.32)
        textbox(
            s,
            tx,
            sub_y,
            tw,
            sub_h + 0.06,
            sub,
            size=sub_sz,
            color=ctx.pal.muted,
            font=theme.body_font,
            line_spacing=1.32,
            bold_color=ctx.pal.ink,
            code_color=ctx.pal.accent_dark,
        )
    if is_split:
        band = box(s, 0, 0, 3.65, H, ctx.pal.tint)
        band._element.getparent().remove(band._element)
        s.shapes._spTree.insert(2, band._element)
        hairline(s, 3.65, 0, 0.012, H, ctx.pal.border)
        if meta := d.get("contact") or _format_meta(spec):
            textbox(
                s,
                0.55,
                5.75,
                2.55,
                0.95,
                meta,
                size=12.5,
                color=ctx.pal.muted,
                font=theme.body_font,
                line_spacing=1.35,
                bold_color=ctx.pal.ink,
                code_color=ctx.pal.accent_dark,
            )
    else:
        if theme.cover_style == "editorial_bar":
            box(s, 0, 0, 0.08, H, ctx.pal.accent)
        elif theme.cover_style == "swiss_top":
            box(s, 0, 0, W, 0.08, ctx.pal.accent)
        hairline(s, tx, 5.62, 7.60, 0.012, ctx.pal.border)
        if meta := d.get("contact") or _format_meta(spec):
            textbox(
                s,
                tx,
                5.86,
                7.60,
                0.45,
                meta,
                size=13.0,
                color=ctx.pal.muted,
                font=theme.body_font,
                bold_color=ctx.pal.ink,
                code_color=ctx.pal.accent_dark,
            )
    return s


# --- Open-canvas evidence renderers ---
def _flatten_bullet_items(items: list[Any]) -> list[tuple[str, int]]:
    flat: list[tuple[str, int]] = []
    for item in items:
        if isinstance(item, dict):
            if txt := str(item.get("text", "")).strip():
                flat.append((txt, 0))
            for sub in item.get("sub", []):
                if sub_txt := str(sub).strip():
                    flat.append((sub_txt, 1))
        elif txt := str(item).strip():
            flat.append((txt, 0))
    return flat


def _fit_bullet_list_paras(
    items: list[Any],
    w: float,
    h: float,
    ctx: SlideContext,
    max_sz: float = 16.0,
    min_sz: float = 11.0,
    space: float = 12.0,
    indent: float = 0.24,
    lead: str = "",
) -> tuple[list[ParaSpec], bool]:
    flat = _flatten_bullet_items(items)
    lead_txt = lead.strip() if isinstance(lead, str) else ""

    def _build(sc: float) -> list[ParaSpec]:
        sz = max(min_sz, round(max_sz * sc, 1))
        sub_sz = max(min_sz - 0.5, round(sz * 0.90, 1))
        sp = max(4.0, space * sc)
        paras: list[ParaSpec] = []
        if lead_txt:
            paras.append(
                ParaSpec(
                    text=lead_txt,
                    size=sz,
                    color=ctx.pal.ink,
                    font=ctx.theme.body_font,
                    line_spacing=1.32,
                    space_after=max(8.0, (space + 4.0) * sc),
                    bold_color=ctx.pal.ink,
                    code_color=ctx.pal.accent_dark,
                )
            )
        for idx, (text, level) in enumerate(flat):
            next_lvl = flat[idx + 1][1] if idx + 1 < len(flat) else 0
            is_sub = level > 0
            paras.append(
                ParaSpec(
                    text=text,
                    size=sub_sz if is_sub else sz,
                    color=ctx.pal.muted if is_sub else ctx.pal.text,
                    font=ctx.theme.body_font,
                    line_spacing=1.30,
                    space_after=sp * 0.45 if next_lvl == 1 else sp,
                    bold_color=ctx.pal.ink,
                    code_color=ctx.pal.accent_dark,
                    bullet_color=ctx.pal.muted if is_sub else ctx.pal.accent,
                    indent_in=indent + 0.30 if is_sub else indent,
                    bullet_char="–" if is_sub else "•",
                    bullet_level=level,
                )
            )
        return paras

    paras, _, ok = _fit_block_scale(_build, w, h, (1.0, 0.94, 0.88, 0.82, 0.76, 0.70, 0.65))
    return paras, ok


def bullets_list(
    s: Any,
    items: list[Any],
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
    max_sz: float = 16.0,
    space: float = 12.0,
    bullet_color: RGBColor | None = None,
    anchor: Any = MSO_ANCHOR.TOP,
    lead: str = "",
) -> bool:
    if not items and not (isinstance(lead, str) and lead.strip()):
        return True
    paras, ok = _fit_bullet_list_paras(items, w, h, ctx, max_sz=max_sz, space=space, lead=lead)
    if bullet_color is not None:
        paras = [replace(p, bullet_color=bullet_color) for p in paras]
    add_paragraphs_box(s, x, y, w, h, paras, anchor=anchor)
    return ok


def _fit_indexed_rows(
    items: list[str], w: float, h: float, ctx: SlideContext, max_sz: float = 16.5
) -> tuple[float, list[float], float, bool]:
    n = len(items)
    gap = 0.14 if n <= 4 else 0.10
    text_w = max(1.0, w - 0.62)
    sizes = tuple(round(max_sz - i * 0.8, 1) for i in range(8) if max_sz - i * 0.8 >= 11.0)
    last_rh: list[float] = []
    last_sz = sizes[-1]
    for sz in sizes:
        rhs = [
            max(
                0.48,
                _estimate_paras_h(
                    [
                        ParaSpec(
                            it,
                            sz,
                            ctx.pal.text,
                            font=ctx.theme.body_font,
                            line_spacing=1.30,
                            bold_color=ctx.pal.ink,
                            code_color=ctx.pal.accent_dark,
                        )
                    ],
                    text_w,
                )
                + 0.24,
            )
            for it in items
        ]
        last_rh, last_sz = rhs, sz
        if sum(rhs) + gap * max(0, n - 1) <= h * 0.98:
            return sz, rhs, gap, True
    return last_sz, last_rh, gap, False


def _render_indexed_rows(
    s: Any,
    items: list[str],
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
    max_sz: float,
) -> bool:
    if not items:
        return True
    sz, rhs, gap, ok = _fit_indexed_rows(items, w, h, ctx, max_sz=max_sz)
    total_h = sum(rhs) + gap * max(0, len(items) - 1)
    cy = y + max(0.0, (h - total_h) / 2)
    num_sz = min(20.0, sz + 3.0)
    for i, (item, rh) in enumerate(zip(items, rhs, strict=True)):
        textbox(
            s,
            x,
            cy + 0.08,
            0.50,
            0.38,
            f"{i + 1:02d}",
            size=num_sz,
            color=ctx.pal.accent,
            bold=True,
            font=ctx.theme.heading_font,
            rich=False,
        )
        add_paragraphs_box(
            s,
            x + 0.60,
            cy + 0.08,
            w - 0.62,
            rh - 0.16,
            [
                ParaSpec(
                    text=item,
                    size=sz,
                    color=ctx.pal.text,
                    font=ctx.theme.body_font,
                    line_spacing=1.30,
                    bold_color=ctx.pal.ink,
                    code_color=ctx.pal.accent_dark,
                )
            ],
        )
        if i < len(items) - 1:
            hairline(s, x, cy + rh + gap / 2, w, 0.010, ctx.pal.border)
        cy += rh + gap
    return ok


def _render_split_takeaways(
    prs: Any, d: dict[str, Any], slide_num: int, kicker: str, deck_title: str, ctx: SlideContext
) -> Any:
    title = d.get("title", TITLES.get(d.get("type", ""), ""))
    lw = 3.45
    t_sz, _, t_est = _fit_wrapped_size(
        title,
        lw,
        max_h=1.45,
        max_sz=34.0,
        min_sz=22.0,
        bold=True,
        serif=ctx.theme.heading_serif,
        line_spacing=1.10,
        max_lines=3,
    )
    title_h = max(0.56, t_est)
    sub = d.get("subtitle")
    sub_sz, sub_h = (0.0, 0.0)
    if sub:
        sub_sz, _, sub_h = _fit_wrapped_size(sub, lw, 1.80, 14.5, 11.5, line_spacing=1.32)
    fn_paras, fn_y, fn_h, body_bottom, _ = _footnote_layout(d.get("footnote"), WIDTH, ctx)
    kicker_off = 0.36 if kicker else 0.0
    left_h = kicker_off + title_h + (0.44 + sub_h + 0.05 if sub else 0.265)
    left_top = 1.05 + max(0.0, (body_bottom - 1.05 - left_h) / 2)
    title_y = left_top + kicker_off
    s = new_slide(
        prs, title, x=LEFT, y=title_y, w=lw, h=title_h, size=t_sz, ctx=ctx, line_spacing=1.10
    )
    if kicker:
        textbox(
            s,
            LEFT,
            left_top,
            lw,
            0.24,
            kicker.upper(),
            size=9.5,
            color=ctx.pal.accent,
            bold=True,
            font=ctx.theme.body_font,
            tracking=1.2,
            rich=False,
        )
    hairline(s, LEFT, title_y + title_h + 0.22, 0.56, 0.045, ctx.pal.accent)
    if sub:
        textbox(
            s,
            LEFT,
            title_y + title_h + 0.44,
            lw,
            sub_h + 0.05,
            sub,
            size=sub_sz,
            color=ctx.pal.muted,
        )
    div_h = min(5.45, max(1.0, body_bottom - 1.05))
    hairline(s, LEFT + 3.82, 1.05, 0.012, div_h, ctx.pal.border)
    if ctx.is_accent:
        box(s, 0, 0, W, 0.06, ctx.pal.accent)
    if "numbered" in d:
        _render_indexed_rows(
            s,
            d["numbered"],
            LEFT + 4.20,
            1.05,
            WIDTH - 4.20,
            body_bottom - 1.05,
            ctx,
            max_sz=16.5,
        )
    elif "text" in d:
        text_blocks(
            s,
            d["text"],
            LEFT + 4.20,
            1.05,
            WIDTH - 4.20,
            body_bottom - 1.05,
            ctx,
            max_sz=16.5,
            anchor=MSO_ANCHOR.MIDDLE,
        )
    else:
        bullets_list(
            s,
            d.get("bullets", []),
            LEFT + 4.20,
            1.05,
            WIDTH - 4.20,
            body_bottom - 1.05,
            ctx,
            max_sz=16.5,
            space=13.0,
            anchor=MSO_ANCHOR.MIDDLE,
            lead=d.get("lead", ""),
        )
    _add_footnote(s, fn_paras, LEFT, fn_y, WIDTH, fn_h)
    _add_footer(s, slide_num, d.get("source", ""), deck_title, ctx)
    return s


def _statement_parts(raw: Any) -> tuple[str, str, str]:
    if isinstance(raw, str):
        return raw, "", ""
    return raw.get("text", ""), raw.get("subtext", ""), raw.get("attribution", "")


def _fit_statement_paras(
    raw: Any, w: float, h: float, ctx: SlideContext
) -> tuple[list[ParaSpec], float, bool]:
    text, subtext, attr = _statement_parts(raw)
    base_sz = 32.0 if len(text) <= 120 else 28.0

    def _build(sc: float) -> list[ParaSpec]:
        paras = [
            ParaSpec(
                text=text,
                size=max(18.0, round(base_sz * sc, 1)),
                color=ctx.pal.ink,
                bold=True,
                font=ctx.theme.heading_font,
                serif=ctx.theme.heading_serif,
                line_spacing=1.20,
                tracking=-0.3,
                bold_color=ctx.pal.accent,
                code_color=ctx.pal.accent_dark,
                space_after=16.0 if (subtext or attr) else 0.0,
            )
        ]
        if subtext:
            paras.append(
                ParaSpec(
                    text=subtext,
                    size=max(12.0, round(16.0 * sc, 1)),
                    color=ctx.pal.muted,
                    font=ctx.theme.body_font,
                    line_spacing=1.35,
                    bold_color=ctx.pal.ink,
                    code_color=ctx.pal.accent_dark,
                    space_after=14.0 if attr else 0.0,
                )
            )
        if attr:
            paras.append(
                ParaSpec(
                    text=attr.upper(),
                    size=10.5,
                    color=ctx.pal.accent,
                    bold=True,
                    font=ctx.theme.body_font,
                    tracking=1.0,
                    rich=False,
                )
            )
        return paras

    return _fit_block_scale(_build, w, h, (1.0, 0.92, 0.84, 0.76, 0.68, 0.62))


def statement(s: Any, raw: Any, x: float, y: float, w: float, h: float, ctx: SlideContext) -> None:
    sx, sw = x + 0.45, w - 0.90
    paras, est_h, _ = _fit_statement_paras(raw, sw, h, ctx)
    block_h = min(h, est_h + 0.06)
    top_y = y + max(0.0, (h - block_h) / 2)
    box(s, x + 0.14, top_y + 0.04, 0.07, max(0.36, block_h - 0.20), ctx.pal.accent)
    add_paragraphs_box(s, sx, top_y, sw, block_h + 0.06, paras, anchor=MSO_ANCHOR.TOP)


def _render_callout_slide(
    prs: Any, d: dict[str, Any], slide_num: int, kicker: str, deck_title: str, ctx: SlideContext
) -> Any:
    item = d["callout"]
    left_w = 5.35
    right_x = 5.95
    right_w = W - right_x - LEFT

    left_pal = replace(ctx.pal, bg=ctx.pal.tint)

    fn_paras, fn_y, fn_h, body_bottom, _ = _footnote_layout(d.get("footnote"), right_w, ctx)

    s, body_top, body_h = _add_content_header(
        prs,
        d.get("title", ""),
        d.get("subtitle", ""),
        "",
        ctx,
        x=right_x,
        w=right_w,
        body_bottom=body_bottom,
    )
    panel = box(s, 0, 0, left_w, H, left_pal.bg)
    panel._element.getparent().remove(panel._element)
    s.shapes._spTree.insert(2, panel._element)
    hairline(s, left_w, 0, 0.012, H, ctx.pal.border)

    if kicker:
        textbox(
            s,
            0.75,
            0.48,
            left_w - 1.30,
            0.24,
            kicker.upper(),
            size=9.5,
            color=left_pal.accent,
            bold=True,
            font=ctx.theme.body_font,
            tracking=1.2,
            rich=False,
        )

    lw = left_w - 1.40
    val_str = str(item["value"])
    lbl_str = item.get("label", "")
    val_sz = _fit_single_line(
        val_str, lw, max_sz=64.0, min_sz=28.0, bold=True, serif=ctx.theme.heading_serif
    )

    def _build_left(sc: float) -> list[ParaSpec]:
        ps = [
            ParaSpec(
                text=val_str,
                size=max(26.0, round(val_sz * min(1.0, sc + 0.08), 1)),
                color=left_pal.accent,
                bold=True,
                font=ctx.theme.heading_font,
                serif=ctx.theme.heading_serif,
                line_spacing=1.06,
                tracking=-0.6,
                rich=False,
                space_after=14.0 if lbl_str else 0.0,
            )
        ]
        if lbl_str:
            ps.append(
                ParaSpec(
                    text=lbl_str,
                    size=max(12.0, round(17.5 * sc, 1)),
                    color=left_pal.text,
                    font=ctx.theme.body_font,
                    line_spacing=1.32,
                    bold_color=left_pal.ink,
                    code_color=left_pal.accent,
                )
            )
        return ps

    left_paras, _, _ = _fit_block_scale(_build_left, lw, 5.40)
    add_paragraphs_box(s, 0.75, 1.05, lw, 5.40, left_paras, anchor=MSO_ANCHOR.MIDDLE)

    if raw_text := item.get("text"):
        text_blocks(
            s,
            raw_text,
            right_x,
            body_top,
            right_w,
            body_h,
            ctx,
            max_sz=15.5,
            anchor=MSO_ANCHOR.MIDDLE,
        )
    elif items := item.get("bullets", []):
        bullets_list(
            s,
            items,
            right_x,
            body_top,
            right_w,
            body_h,
            ctx,
            max_sz=15.5,
            space=12.0,
            anchor=MSO_ANCHOR.MIDDLE,
        )
    _add_footnote(s, fn_paras, right_x, fn_y, right_w, fn_h)
    _add_footer(s, slide_num, d.get("source", ""), deck_title, ctx, x=right_x, w=right_w)
    return s


def _build_stat_paras(
    item: dict[str, Any],
    val_sz: float,
    lbl_base: float,
    delta_base: float,
    inner_w: float,
    max_h: float,
    ctx: SlideContext,
) -> tuple[list[ParaSpec], float]:
    lbl = item.get("label", "")
    delta = item.get("delta", "")
    delta_col = ctx.pal.accent_dark

    def _build(sc: float) -> list[ParaSpec]:
        ps = [
            ParaSpec(
                text=str(item["value"]),
                size=max(20.0, round(val_sz * min(1.0, sc + 0.06), 1)),
                color=ctx.pal.ink,
                bold=True,
                font=ctx.theme.heading_font,
                serif=ctx.theme.heading_serif,
                line_spacing=1.05,
                tracking=-0.6,
                rich=False,
                space_after=10.0 if lbl else (12.0 if delta else 0.0),
            )
        ]
        if lbl:
            ps.append(
                ParaSpec(
                    text=lbl,
                    size=max(11.0, round(lbl_base * sc, 1)),
                    color=ctx.pal.text,
                    font=ctx.theme.body_font,
                    line_spacing=1.28,
                    bold_color=ctx.pal.ink,
                    code_color=ctx.pal.accent_dark,
                    space_after=12.0 if delta else 0.0,
                )
            )
        if delta:
            ps.append(
                ParaSpec(
                    text=delta,
                    size=max(10.0, round(delta_base * sc, 1)),
                    color=delta_col,
                    bold=True,
                    font=ctx.theme.body_font,
                    line_spacing=1.20,
                    rich=False,
                )
            )
        return ps

    paras, est_h, _ = _fit_block_scale(_build, inner_w, max_h)
    return paras, est_h


def _fit_stats_items(
    items: list[dict[str, Any]], w: float, h: float, ctx: SlideContext
) -> tuple[float, float, float, list[tuple[list[ParaSpec], float]]]:
    n = len(items)
    gap = 0.36
    cw = (w - gap * (n - 1)) / n
    inner_w = cw - 0.32
    max_val_sz = 58.0 if n <= 3 else 46.0
    lbl_base = 14.5 if n <= 3 else 13.0
    delta_base = 12.0 if n <= 3 else 11.0
    fit_sizes = [
        _fit_single_line(str(it["value"]), inner_w, max_val_sz, 22.0, True, ctx.theme.heading_serif)
        for it in items
    ]
    common_sz = min(fit_sizes)
    use_common = max(fit_sizes) - common_sz <= 10.0

    fitted = [
        _build_stat_paras(
            item,
            common_sz if use_common else fit_sizes[i],
            lbl_base,
            delta_base,
            inner_w,
            max(0.40, h - 0.40),
            ctx,
        )
        for i, item in enumerate(items)
    ]
    return gap, cw, inner_w, fitted


def _stats_band_h(items: list[dict[str, Any]], w: float, max_h: float, ctx: SlideContext) -> float:
    if not items:
        return 0.0
    _, _, _, fitted = _fit_stats_items(items, w, max_h, ctx)
    return min(max_h, max(est_h for _, est_h in fitted) * 1.04 + 0.44)


def stats(
    s: Any, items: list[dict[str, Any]], x: float, y: float, w: float, h: float, ctx: SlideContext
) -> None:
    if not items:
        return
    gap, cw, inner_w, fitted = _fit_stats_items(items, w, h, ctx)
    max_h = min(h - 0.20, max(est_h for _, est_h in fitted))
    top_y = y + max(0.0, (h - max_h) / 2)
    div_y = max(y + 0.20, top_y - 0.18)
    div_h = min(y + h - div_y - 0.15, max_h + 0.36)

    for i, (paras, _) in enumerate(fitted):
        cx = x + i * (cw + gap)
        if i > 0:
            hairline(s, cx - gap / 2, div_y, 0.012, max(0.80, div_h), ctx.pal.border)
        add_paragraphs_box(s, cx + 0.16, top_y, inner_w, max_h + 0.12, paras, anchor=MSO_ANCHOR.TOP)


def bars(
    s: Any, items: list[dict[str, Any]], x: float, y: float, w: float, h: float, ctx: SlideContext
) -> None:
    if not items:
        return
    step = min(0.76, h / len(items))
    sz = 14.0
    for cand in (14.0, 13.0, 12.0, 11.0, 10.5):
        max_lbl = max(_measure_line_in(it["label"], cand, rich=False) for it in items)
        max_val = max(
            _measure_line_in(it.get("display", str(it["value"])), cand, bold=True, rich=False)
            for it in items
        )
        lw = max(2.0, min(4.3, max_lbl + 0.18))
        vw = max(0.85, min(2.1, max_val + 0.18))
        if w - lw - vw - 0.52 >= 4.0 and max_lbl <= lw:
            sz = cand
            break
    else:
        sz = 10.5
        max_lbl = max(_measure_line_in(it["label"], sz, rich=False) for it in items)
        max_val = max(
            _measure_line_in(it.get("display", str(it["value"])), sz, bold=True, rich=False)
            for it in items
        )
        lw = max(2.0, min(4.2, max_lbl + 0.18))
        vw = max(0.85, min(2.1, max_val + 0.18))

    track_x = x + lw + 0.22
    track_w = w - lw - vw - 0.52
    total_h = step * len(items)
    top_y = y + max(0.0, (h - total_h) / 2)
    bh = min(0.30, step * 0.44)
    max_val_num = max((abs(float(it["value"])) for it in items), default=1.0) or 1.0
    any_hi = any(it.get("highlight") for it in items)

    hairline(s, track_x, top_y + 0.05, 0.015, max(0.20, total_h - 0.10), ctx.pal.border_strong)
    for i, it in enumerate(items):
        ry = top_y + i * step + (step - bh) / 2
        hi = bool(it.get("highlight"))
        if any_hi:
            lbl_c = ctx.pal.ink if hi else ctx.pal.text
            bar_c = ctx.pal.accent if hi else ctx.pal.border_strong
            val_c = ctx.pal.accent if hi else ctx.pal.muted
            is_b = hi
        else:
            lbl_c, bar_c, val_c, is_b = ctx.pal.ink, ctx.pal.accent, ctx.pal.ink, False

        textbox(
            s,
            x,
            top_y + i * step + 0.03,
            lw,
            max(bh + 0.12, step - 0.06),
            it["label"],
            size=sz,
            color=lbl_c,
            bold=is_b,
            font=ctx.theme.body_font,
            align=RIGHT_,
            anchor=MSO_ANCHOR.MIDDLE,
            rich=False,
        )
        bw = max(0.04, track_w * abs(float(it["value"])) / max_val_num)
        rounded_box(s, track_x, ry, bw, bh, bar_c, radius=0.03)
        disp = it.get("display", str(it["value"]))
        tip_x = track_x + bw + 0.14
        textbox(
            s,
            tip_x,
            ry - 0.06,
            max(vw, x + w - tip_x),
            bh + 0.12,
            disp,
            size=sz,
            color=val_c,
            bold=is_b or not any_hi,
            font=ctx.theme.body_font,
            align=LEFT_,
            anchor=MSO_ANCHOR.MIDDLE,
            rich=False,
        )


def _compare_col_header(
    s: Any,
    col: dict[str, Any],
    cx: float,
    y: float,
    cw: float,
    pad: float,
    n: int,
    ctx: SlideContext,
) -> float:
    inner_w = cw - 2 * pad
    cur_y = y + 0.08
    if sub := col.get("subtitle", ""):
        textbox(
            s,
            cx + pad,
            cur_y,
            inner_w,
            0.22,
            sub.upper(),
            size=9.5,
            color=ctx.pal.accent,
            bold=True,
            font=ctx.theme.body_font,
            tracking=0.9,
            rich=False,
        )
        cur_y += 0.26
    t_max = 19.5 if n <= 2 else 17.5
    t_sz, _, t_est = _fit_wrapped_size(
        col["title"],
        inner_w,
        0.72,
        t_max,
        13.5,
        bold=True,
        serif=ctx.theme.heading_serif,
        line_spacing=1.15,
        max_lines=2,
    )
    title_h = max(0.36, t_est)
    textbox(
        s,
        cx + pad,
        cur_y,
        inner_w,
        title_h + 0.04,
        col["title"],
        size=t_sz,
        color=ctx.pal.ink,
        bold=True,
        font=ctx.theme.heading_font,
        line_spacing=1.15,
        rich=False,
    )
    div_y = cur_y + title_h + 0.14
    hairline(s, cx + pad, div_y, inner_w, 0.012, ctx.pal.border)
    return div_y + 0.18


def _measure_compare_header_h(
    col: dict[str, Any], inner_w: float, n: int, ctx: SlideContext
) -> tuple[float, float, float]:
    t_max = 19.5 if n <= 2 else 17.5
    t_sz, _, t_est = _fit_wrapped_size(
        col["title"],
        inner_w,
        0.72,
        t_max,
        13.5,
        bold=True,
        serif=ctx.theme.heading_serif,
        line_spacing=1.15,
        max_lines=2,
    )
    title_h = max(0.36, t_est)
    sub_off = 0.26 if col.get("subtitle", "") else 0.0
    return 0.08 + sub_off + title_h + 0.14 + 0.18, t_sz, title_h


def _fit_compare_col_paras(
    col: dict[str, Any],
    inner_w: float,
    avail_h: float,
    ctx: SlideContext,
    base_sz: float,
    space: float,
) -> tuple[list[ParaSpec], bool]:
    if raw_text := col.get("text"):
        blocks = _normalize_text_blocks(raw_text)
        if not blocks:
            return [], True
        paras, _, ok = _fit_text_blocks_paras(blocks, inner_w, avail_h, ctx, base_sz=base_sz)
        return paras, ok
    return _fit_bullet_list_paras(
        col.get("bullets", []), inner_w, avail_h, ctx, max_sz=base_sz, space=space
    )


def compare(
    s: Any, cols: list[dict[str, Any]], x: float, y: float, w: float, h: float, ctx: SlideContext
) -> None:
    if not cols:
        return
    n = len(cols)
    gap = 0.42 if n <= 2 else 0.30
    cw = (w - gap * (n - 1)) / n
    base_sz = 15.5 if n <= 2 else 14.0
    space = 12.0 if n <= 2 else 10.0
    pad = 0.06
    inner_w = cw - 2 * pad

    col_data = []
    for col in cols:
        hdr_off, _, _ = _measure_compare_header_h(col, inner_w, n, ctx)
        avail_h = max(0.50, h - hdr_off - 0.14)
        paras, _ = _fit_compare_col_paras(col, inner_w, avail_h, ctx, base_sz, space)
        b_h = _estimate_paras_h(paras, inner_w) if paras else 0.0
        col_data.append((paras, hdr_off + b_h + 0.20))

    panel_h = min(h, max(1.80, max(total_h for _, total_h in col_data)))
    top_y = y + max(0.0, (h - panel_h) / 2)
    for i, (col, (paras, _)) in enumerate(zip(cols, col_data, strict=True)):
        cx = x + i * (cw + gap)
        if i > 0:
            hairline(s, cx - gap / 2, top_y + 0.06, 0.012, panel_h - 0.12, ctx.pal.border)
        body_y = _compare_col_header(s, col, cx, top_y, cw, pad, n, ctx)
        if paras:
            add_paragraphs_box(
                s, cx + pad, body_y, inner_w, max(0.40, panel_h - (body_y - top_y) - 0.10), paras
            )


def _fit_title_and_text_paras(
    title: str,
    text: str,
    w: float,
    h: float,
    ctx: SlideContext,
    title_sz: float,
    text_sz: float,
    tag: str = "",
    tag_color: RGBColor | None = None,
) -> tuple[list[ParaSpec], bool]:
    def _build(sc: float) -> list[ParaSpec]:
        ps: list[ParaSpec] = []
        if tag:
            ps.append(
                ParaSpec(
                    text=tag.upper(),
                    size=9.0,
                    color=tag_color or ctx.pal.muted,
                    bold=True,
                    font=ctx.theme.body_font,
                    line_spacing=1.15,
                    tracking=0.8,
                    rich=False,
                    space_after=5.0,
                )
            )
        ps.append(
            ParaSpec(
                text=title,
                size=max(11.5, round(title_sz * sc, 1)),
                color=ctx.pal.ink,
                bold=True,
                font=ctx.theme.heading_font,
                serif=ctx.theme.heading_serif,
                line_spacing=1.18,
                rich=False,
                space_after=6.0 if text else 0.0,
            )
        )
        if text:
            ps.append(
                ParaSpec(
                    text=text,
                    size=max(10.0, round(text_sz * sc, 1)),
                    color=ctx.pal.text,
                    font=ctx.theme.body_font,
                    line_spacing=1.30,
                    bold_color=ctx.pal.ink,
                    code_color=ctx.pal.accent_dark,
                )
            )
        return ps

    paras, _, ok = _fit_block_scale(_build, w, h)
    return paras, ok


def _normalize_text_blocks(raw: Any) -> list[tuple[str, str]]:
    if isinstance(raw, str):
        txt = raw.strip()
        return [("", txt)] if txt else []
    if isinstance(raw, list):
        blocks: list[tuple[str, str]] = []
        for item in raw:
            if isinstance(item, dict):
                t, b = str(item.get("title", "")).strip(), str(item.get("text", "")).strip()
            else:
                t, b = "", str(item).strip()
            if t or b:
                blocks.append((t, b))
        return blocks
    return []


def _fit_text_blocks_paras(
    blocks: list[tuple[str, str]],
    w: float,
    h: float,
    ctx: SlideContext,
    base_sz: float | None = None,
) -> tuple[list[ParaSpec], float, bool]:
    start_sz = base_sz if base_sz is not None else (18.0 if len(blocks) == 1 else 16.5)
    compact = start_sz <= 15.5
    line_sp = 1.34 if compact else 1.38
    sp_base = 11.0 if compact else 14.0
    min_sz = 11.0 if compact else 11.5

    def _build(sc: float) -> list[ParaSpec]:
        sz = max(min_sz, round(start_sz * sc, 1))
        sp = max(6.0, sp_base * sc)
        return [
            ParaSpec(
                text=body or title,
                size=sz,
                color=ctx.pal.text,
                font=ctx.theme.body_font,
                line_spacing=line_sp,
                space_after=sp,
                bold_color=ctx.pal.ink,
                code_color=ctx.pal.accent_dark,
            )
            for title, body in blocks
        ]

    return _fit_block_scale(_build, w, h, (1.0, 0.94, 0.88, 0.82, 0.76, 0.70, 0.65))


def _build_labeled_block_paras(
    title: str, body: str, t_sz: float, b_sz: float, ctx: SlideContext
) -> list[ParaSpec]:
    ps: list[ParaSpec] = []
    if title:
        ps.append(
            ParaSpec(
                text=title,
                size=t_sz,
                color=ctx.pal.ink,
                bold=True,
                font=ctx.theme.heading_font,
                serif=ctx.theme.heading_serif,
                line_spacing=1.18,
                rich=False,
                space_after=5.0 if body else 0.0,
            )
        )
    if body:
        ps.append(
            ParaSpec(
                text=body,
                size=b_sz,
                color=ctx.pal.text,
                font=ctx.theme.body_font,
                line_spacing=1.34,
                bold_color=ctx.pal.ink,
                code_color=ctx.pal.accent_dark,
            )
        )
    return ps


def _fit_labeled_text_layout(
    blocks: list[tuple[str, str]],
    w: float,
    h: float,
    ctx: SlideContext,
    title_base: float = 17.0,
    body_base: float = 15.0,
) -> tuple[list[list[ParaSpec]], list[float], float, bool]:
    gap = 0.22 if len(blocks) <= 2 else 0.16
    text_w = max(1.0, w - 0.28)
    last_groups: list[list[ParaSpec]] = []
    last_bhs: list[float] = []
    for sc in (1.0, 0.94, 0.88, 0.82, 0.76, 0.70, 0.65):
        t_sz = max(11.5, round(title_base * sc, 1))
        b_sz = max(10.5, round(body_base * sc, 1))
        groups = [
            _build_labeled_block_paras(title, body, t_sz, b_sz, ctx) for title, body in blocks
        ]
        bhs = [max(0.42, _estimate_paras_h(gp, text_w) + 0.10) for gp in groups]
        last_groups, last_bhs = groups, bhs
        if sum(bhs) + gap * max(0, len(blocks) - 1) <= h * 0.98:
            return groups, bhs, gap, True
    return last_groups, last_bhs, gap, False


def text_blocks(
    s: Any,
    raw: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
    max_sz: float | None = None,
    anchor: Any = MSO_ANCHOR.MIDDLE,
) -> None:
    blocks = _normalize_text_blocks(raw)
    if not blocks:
        return
    if any(title for title, _ in blocks):
        t_base = (max_sz + 1.0) if max_sz is not None else 17.0
        b_base = max_sz if max_sz is not None else 15.0
        groups, bhs, gap, _ = _fit_labeled_text_layout(
            blocks, w, h, ctx, title_base=t_base, body_base=b_base
        )
        total_h = sum(bhs) + gap * max(0, len(blocks) - 1)
        cy = y if anchor == MSO_ANCHOR.TOP else y + max(0.0, (h - total_h) / 2)
        for i, (gp, bh) in enumerate(zip(groups, bhs, strict=True)):
            box(s, x, cy + 0.06, 0.05, max(0.28, bh - 0.16), ctx.pal.accent)
            add_paragraphs_box(s, x + 0.24, cy + 0.04, w - 0.28, bh - 0.08, gp)
            if i < len(blocks) - 1:
                hairline(s, x, cy + bh + gap / 2, w, 0.010, ctx.pal.border)
            cy += bh + gap
        return
    paras, _, _ = _fit_text_blocks_paras(blocks, w, h, ctx, base_sz=max_sz)
    add_paragraphs_box(s, x, y, w, h, paras, anchor=anchor)


def flow(
    s: Any, steps: list[dict[str, Any]], x: float, y: float, w: float, h: float, ctx: SlideContext
) -> None:
    if not steps:
        return
    n = len(steps)
    gap, title_sz, body_sz = (0.36, 16.5, 14.0) if n <= 4 else (0.26, 14.5, 12.5)
    sw = (w - gap * (n - 1)) / n
    has_phase = any(st.get("phase") for st in steps)
    header_h = (0.28 if has_phase else 0.0) + 0.46 + 0.16
    avail_body_h = max(0.80, h - header_h - 0.24)
    pad = 0.04
    inner_w = sw - 2 * pad
    fitted = [
        _fit_title_and_text_paras(
            st.get("title") or st.get("label", ""),
            st.get("text", ""),
            inner_w,
            avail_body_h,
            ctx,
            title_sz,
            body_sz,
        )[0]
        for st in steps
    ]
    body_h = min(avail_body_h, max(_estimate_paras_h(ps, inner_w) for ps in fitted) + 0.12)
    total_h = header_h + body_h
    top_y = y + max(0.0, (h - total_h) / 2)
    num_y = top_y + (0.28 if has_phase else 0.0)
    div_y = num_y + 0.46
    body_y = div_y + 0.16

    for i, (step, paras) in enumerate(zip(steps, fitted, strict=True)):
        sx = x + i * (sw + gap)
        if phase := step.get("phase"):
            textbox(
                s,
                sx + pad,
                top_y,
                inner_w,
                0.24,
                str(phase).upper(),
                size=9.5,
                color=ctx.pal.muted,
                bold=True,
                font=ctx.theme.body_font,
                tracking=0.8,
                rich=False,
            )
        if i < n - 1:
            textbox(
                s,
                sx + sw,
                num_y + 0.02,
                gap,
                0.38,
                "→",
                size=15,
                color=ctx.pal.accent,
                bold=True,
                font=ctx.theme.body_font,
                align=CENTER,
                anchor=MSO_ANCHOR.MIDDLE,
                rich=False,
            )
        textbox(
            s,
            sx + pad,
            num_y,
            inner_w,
            0.40,
            f"{i + 1:02d}",
            size=22,
            color=ctx.pal.accent,
            bold=True,
            font=ctx.theme.heading_font,
            rich=False,
        )
        hairline(s, sx, div_y, sw, 0.014, ctx.pal.border_strong)
        add_paragraphs_box(s, sx + pad, body_y, inner_w, body_h, paras)


def _grid_geom(n: int, w: float, h: float) -> tuple[int, int, float, float, float, float]:
    cols = n if n <= 3 else (2 if n == 4 else 3)
    rows = (n + cols - 1) // cols
    gx = 0.42 if cols <= 2 else 0.32
    gy = 0.40
    cw = (w - gx * (cols - 1)) / cols
    ch = min(3.75, h - 0.25) if rows == 1 else (h - 0.12 - gy * (rows - 1)) / rows
    return cols, rows, gx, gy, cw, ch


def grid(
    s: Any, cards: list[dict[str, Any]], x: float, y: float, w: float, h: float, ctx: SlideContext
) -> None:
    if not cards:
        return
    cols, rows, gx, gy, cw, ch = _grid_geom(len(cards), w, h)
    title_sz = 16.5 if cols <= 2 else 15.0
    body_sz = 14.0 if (rows == 1 or cols <= 2) else 12.5
    pad = 0.04
    inner_w = cw - 2 * pad
    text_h = ch - 0.12
    tag_col = ctx.pal.accent_dark

    fitted = [
        _fit_title_and_text_paras(
            card["title"],
            card.get("text", ""),
            inner_w,
            text_h,
            ctx,
            title_sz,
            body_sz,
            tag=card.get("tag", ""),
            tag_color=tag_col,
        )[0]
        for card in cards
    ]

    if rows == 1:
        max_h = min(text_h, max(_estimate_paras_h(ps, inner_w) for ps in fitted) + 0.12)
        start_y = y + max(0.0, (h - max_h) / 2)
        div_y = max(y + 0.10, start_y - 0.08)
        div_h = min(y + h - div_y - 0.10, max_h + 0.22)
        row_step = ch + gy
        box_h = max_h
        top_pad = 0.06
    else:
        row_h = min(ch, max(_estimate_paras_h(ps, inner_w) for ps in fitted) + 0.18)
        total_h = rows * row_h + gy * (rows - 1)
        start_y = y + max(0.0, (h - total_h) / 2)
        div_y = max(y + 0.06, start_y - 0.06)
        div_h = min(y + h - div_y - 0.06, total_h + 0.12)
        row_step = row_h + gy
        box_h = row_h - 0.06
        top_pad = 0.03
        hairline(s, x, start_y + row_h + gy / 2, w, 0.012, ctx.pal.border)

    for c in range(1, cols):
        hairline(s, x + c * cw + (c - 0.5) * gx, div_y, 0.012, max(0.40, div_h), ctx.pal.border)

    for i, paras in enumerate(fitted):
        r, c = divmod(i, cols)
        cx, cy = x + c * (cw + gx), start_y + r * row_step
        add_paragraphs_box(s, cx + pad, cy + top_pad, inner_w, box_h, paras)


def _plain_text(value: str) -> str:
    return "".join(seg for seg, _, _ in _strip_inline(value))


def _is_numeric_col(rows: list[list[Any]], col_idx: int) -> bool:
    vals = [
        _plain_text(str(r[col_idx])).strip()
        for r in rows[1:]
        if col_idx < len(r) and _plain_text(str(r[col_idx])).strip()
    ]
    return bool(vals) and all(NUMERIC_RE.match(v) for v in vals)


def _table_col_widths(rows: list[list[Any]], n_cols: int, total_w: float) -> list[float]:
    lens = []
    for j in range(n_cols):
        max_len = max((len(_plain_text(str(r[j]))) for r in rows if j < len(r)), default=4)
        lens.append(max(max_len, 4) + 3)
    raw = [total_w * (ln / sum(lens)) for ln in lens]
    lo = min(0.14, 0.72 / n_cols) * total_w
    hi = max(0.36, 1.50 / n_cols) * total_w
    clamped = [min(hi, max(lo, cw)) for cw in raw]
    factor = total_w / sum(clamped)
    return [cw * factor for cw in clamped]


def _fit_table_layout(
    rows: list[list[Any]], col_widths: list[float], avail_h: float
) -> tuple[float, float, list[float], bool]:
    hdr_h = 0.50
    sizes = (14.0, 13.0, 12.0, 11.0, 10.5)
    last_rhs: list[float] = []
    last_sz = sizes[-1]
    for sz in sizes:
        rhs = []
        for row in rows[1:]:
            max_lines = max(
                (
                    _count_wrapped_lines(
                        str(row[j]) if j < len(row) else "",
                        max(0.30, col_widths[j] - 0.30),
                        sz,
                        bold=(j == 0),
                    )
                    for j in range(len(col_widths))
                ),
                default=1,
            )
            rhs.append(max(0.46, max_lines * (sz / 72.0) * 1.24 + 0.18))
        last_rhs, last_sz = rhs, sz
        if hdr_h + sum(rhs) <= avail_h * 0.98:
            return sz, hdr_h, rhs, True
    if hdr_h + sum(last_rhs) > avail_h and sum(last_rhs) > 0:
        scale = max(0.5, (avail_h - hdr_h) / sum(last_rhs))
        return last_sz, hdr_h, [rh * scale for rh in last_rhs], False
    return last_sz, hdr_h, last_rhs, True


def _style_table_cell(
    c: Any,
    value: str,
    sz: float,
    is_header: bool,
    is_first_col: bool,
    align: Any,
    ctx: SlideContext,
) -> None:
    bg = ctx.pal.tint if is_header else ctx.pal.bg
    bot_b = (ctx.pal.border_strong, 1.5) if is_header else (ctx.pal.border, 0.75)
    _set_cell_borders(c, top=None, bottom=bot_b, left=None, right=None)
    c.fill.solid()
    c.fill.fore_color.rgb = bg
    c.vertical_anchor = MSO_ANCHOR.MIDDLE
    c.margin_left = c.margin_right = Inches(0.15)
    c.margin_top = c.margin_bottom = Inches(0.08)

    if is_header:
        fill_text(
            c.text_frame,
            str(value).upper(),
            10.5,
            ctx.pal.muted,
            bold=True,
            align=align,
            font=ctx.theme.body_font,
            tracking=0.8,
            rich=False,
        )
        return
    fill_text(
        c.text_frame,
        str(value),
        sz,
        ctx.pal.ink if is_first_col else ctx.pal.text,
        bold=is_first_col,
        align=align,
        font=ctx.theme.body_font,
        bold_color=ctx.pal.ink,
        code_color=ctx.pal.accent_dark,
    )


def _table_band_h(rows: list[list[Any]], w: float, max_h: float) -> float:
    n_cols = max(len(r) for r in rows)
    col_widths = _table_col_widths(rows, n_cols, w)
    _, hdr_h, body_rhs, _ = _fit_table_layout(rows, col_widths, max_h)
    return min(max_h, hdr_h + sum(body_rhs) + 0.12)


def table(
    s: Any, rows: list[list[Any]], x: float, y: float, w: float, h: float, ctx: SlideContext
) -> None:
    if not rows or not rows[0]:
        return
    n_rows, n_cols = len(rows), max(len(r) for r in rows)
    col_widths = _table_col_widths(rows, n_cols, w)
    sz, hdr_h, body_rhs, _ = _fit_table_layout(rows, col_widths, h)
    total_h = hdr_h + sum(body_rhs)
    top_y = y + max(0.06, (h - total_h) / 2 - 0.04)

    t = _add_plain_table(s, n_rows, n_cols, x, top_y, w, total_h)
    for j, cw in enumerate(col_widths):
        t.columns[j].width = Inches(cw)
    col_aligns = [
        LEFT_ if (j == 0 or not _is_numeric_col(rows, j)) else RIGHT_ for j in range(n_cols)
    ]

    t.rows[0].height = Inches(hdr_h)
    for j, val in enumerate(rows[0]):
        _style_table_cell(t.cell(0, j), str(val), sz, True, j == 0, col_aligns[j], ctx)
    for idx, row in enumerate(rows[1:]):
        t.rows[idx + 1].height = Inches(body_rhs[idx])
        for j in range(n_cols):
            val = str(row[j]) if j < len(row) else ""
            _style_table_cell(t.cell(idx + 1, j), val, sz, False, j == 0, col_aligns[j], ctx)


def _fit_picture(s: Any, path: Path, x: float, y: float, w: float, h: float) -> None:
    pic = s.shapes.add_picture(str(path), Inches(x), Inches(y))
    scale = min(Inches(w) / pic.width, Inches(h) / pic.height)
    pic.width, pic.height = int(pic.width * scale), int(pic.height * scale)
    pic.left = Inches(x) + (Inches(w) - pic.width) // 2
    pic.top = Inches(y) + (Inches(h) - pic.height) // 2


def _resolve_image(base: Path, rel: str) -> Path:
    if (direct := base / rel).exists():
        return direct
    if (cwd_path := Path(rel)).exists():
        return cwd_path
    for parent in base.parents:
        if (cand := parent / rel).exists():
            return cand
        if (parent / "pyproject.toml").exists():
            break
    return direct


def _image_parts(raw: Any) -> tuple[str, str]:
    if isinstance(raw, dict):
        return str(raw.get("path", "")), str(raw.get("caption", ""))
    return str(raw), ""


def single_image(
    s: Any, raw: Any, x: float, y: float, w: float, h: float, base: Path, ctx: SlideContext
) -> None:
    rel, cap = _image_parts(raw)
    img_h = h - 0.44 if cap else h
    _fit_picture(s, _resolve_image(base, rel), x, y, w, img_h)
    if cap:
        textbox(
            s,
            x,
            y + img_h + 0.12,
            w,
            0.30,
            cap,
            size=12.0,
            color=ctx.pal.muted,
            font=ctx.theme.body_font,
            align=CENTER,
            bold_color=ctx.pal.ink,
            code_color=ctx.pal.accent_dark,
        )


def images(
    s: Any, items: list[Any], x: float, y: float, w: float, h: float, base: Path, ctx: SlideContext
) -> None:
    if not items:
        return
    gap = 0.40
    cw = (w - gap * (len(items) - 1)) / len(items)
    has_cap = any(isinstance(it, dict) and it.get("caption") for it in items)
    img_h = h - 0.48 if has_cap else h
    for i, item in enumerate(items):
        rel, cap = (item, "") if isinstance(item, str) else (item["path"], item.get("caption", ""))
        cx = x + i * (cw + gap)
        _fit_picture(s, _resolve_image(base, rel), cx, y, cw, img_h)
        if cap:
            textbox(
                s,
                cx,
                y + img_h + 0.14,
                cw,
                0.32,
                cap,
                size=12.0,
                color=ctx.pal.muted,
                font=ctx.theme.body_font,
                align=CENTER,
                bold_color=ctx.pal.ink,
                code_color=ctx.pal.accent_dark,
            )


def _code_lines(block: dict[str, Any]) -> list[str]:
    if "lines" in block:
        return [str(ln) for ln in block["lines"]]
    return str(block.get("snippet", "")).splitlines()


def _code_cell(
    cell: Any,
    value: str,
    size: float,
    color: RGBColor,
    bg: RGBColor,
    bold: bool,
    align: Any,
    left_border: tuple[RGBColor, float] | None = None,
    right_border: tuple[RGBColor, float] | None = None,
) -> None:
    _set_cell_borders(cell, left=left_border, right=right_border)
    cell.fill.solid()
    cell.fill.fore_color.rgb = bg
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
    cell.margin_left = cell.margin_right = Inches(0.08)
    cell.margin_top = cell.margin_bottom = Pt(1.5)
    fill_text(
        cell.text_frame, value, size, color, bold=bold, align=align, font=CODE_FONT, rich=False
    )


def _fit_code_layout(
    lines: list[str], code_w: float, avail_h: float, compact: bool
) -> tuple[float, list[float], bool]:
    start_sz = 10.5 if compact or len(lines) > 10 else 11.5
    candidates = tuple(sz for sz in (11.5, 11.0, 10.5, 10.0, 9.5, 9.0, 8.5) if sz <= start_sz)
    usable_w = max(0.80, code_w - 0.18)
    last_rhs: list[float] = []
    last_sz = candidates[-1]
    for sz in candidates:
        wraps = [
            _count_wrapped_lines(ln or " ", usable_w, sz, mono=True, rich=False) for ln in lines
        ]
        line_h = max(0.20, (sz / 72.0) * 1.48)
        rhs = [max(0.24, w_cnt * line_h + 0.04) for w_cnt in wraps]
        last_rhs, last_sz = rhs, sz
        if all(w_cnt == 1 for w_cnt in wraps) and sum(rhs) <= avail_h * 0.98:
            return sz, rhs, True
    if sum(last_rhs) > avail_h and sum(last_rhs) > 0:
        scale = avail_h / sum(last_rhs)
        return last_sz, [max(0.18, rh * scale) for rh in last_rhs], False
    return (
        last_sz,
        last_rhs,
        all(_measure_line_in(ln, last_sz, mono=True, rich=False) <= usable_w for ln in lines),
    )


def _render_code_header(
    s: Any,
    block: dict[str, Any],
    x: float,
    y: float,
    w: float,
    tone: str,
    accent: RGBColor,
) -> float:
    title = block.get("title", "")
    if not title and tone not in {"bug", "fix"}:
        return 0.14
    hdr_h = 0.46
    box(s, x + 0.20, y + 0.18, 0.10, 0.10, accent, MSO_SHAPE.OVAL)
    if title:
        title_w = max(0.8, w - (1.56 if tone in {"bug", "fix"} else 0.56))
        t_sz = _fit_single_line(title, title_w, 11.5, 9.0, bold=True, mono=True)
        textbox(
            s,
            x + 0.38,
            y + 0.08,
            title_w,
            0.30,
            title,
            size=t_sz,
            color=CODE_FG,
            bold=True,
            font=CODE_FONT,
            anchor=MSO_ANCHOR.MIDDLE,
            rich=False,
        )
    if tone in {"bug", "fix"}:
        textbox(
            s,
            x + w - 1.10,
            y + 0.08,
            0.90,
            0.30,
            f"● {tone.upper()}",
            size=9.0,
            color=accent,
            bold=True,
            align=RIGHT_,
            anchor=MSO_ANCHOR.MIDDLE,
            tracking=0.7,
            rich=False,
        )
    hairline(s, x + 0.02, y + hdr_h, w - 0.04, 0.010, CODE_BORDER)
    return hdr_h


def _code_header_h(block: dict[str, Any]) -> float:
    return 0.46 if (block.get("title") or block.get("tone") in {"bug", "fix"}) else 0.14


def _code_block(
    s: Any,
    block: dict[str, Any],
    lines: list[str],
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
    font_sz: float,
    row_heights: list[float],
) -> None:
    if not lines:
        return
    tone = block.get("tone", "info")
    accent, hi_bg, hi_num = CODE_TONES.get(tone, CODE_TONES["info"])
    code_bg = CODE_BG
    rounded_box(s, x, y, w, h, code_bg, border=CODE_BORDER, border_pt=0.75, radius=0.06)
    hdr_h = _render_code_header(s, block, x, y, w, tone, accent)

    tx, ty, tw = x + 0.12, y + hdr_h + 0.10, w - 0.24
    num_w = 0.48
    t = _add_plain_table(s, len(lines), 2, tx, ty, tw, sum(row_heights))
    t.columns[0].width, t.columns[1].width = Inches(num_w), Inches(tw - num_w)

    start = int(block.get("start_line", 1))
    highlights = set(block.get("highlight", []))
    for i, line in enumerate(lines):
        line_no = start + i
        is_hi = line_no in highlights
        bg, num_fg, code_fg = (hi_bg, hi_num, WHITE) if is_hi else (code_bg, CODE_NUM, CODE_FG)
        t.rows[i].height = Inches(row_heights[i])
        _code_cell(
            t.cell(i, 0),
            str(line_no),
            font_sz,
            num_fg,
            bg,
            is_hi,
            RIGHT_,
            left_border=(accent, 2.5) if is_hi else None,
            right_border=(CODE_BORDER, 0.75),
        )
        _code_cell(t.cell(i, 1), line or " ", font_sz, code_fg, bg, is_hi, LEFT_)


def code(
    s: Any,
    spec_code: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
    compact: bool = False,
) -> None:
    blocks = spec_code if isinstance(spec_code, list) else [spec_code]
    if not blocks:
        return
    gap = 0.34
    cw = (w - gap * (len(blocks) - 1)) / len(blocks)
    is_compact = compact or len(blocks) > 1
    num_w = 0.48
    layouts = []
    for block in blocks:
        lines = _code_lines(block)
        hdr_h = _code_header_h(block)
        font_sz, rhs, _ = _fit_code_layout(
            lines, cw - 0.24 - num_w, max(0.60, h - hdr_h - 0.20), is_compact
        )
        layouts.append((lines, hdr_h, font_sz, rhs))
    needed_h = max(hdr_h + sum(rhs) + 0.36 for _, hdr_h, _, rhs in layouts)
    box_h = min(h, max(2.10, needed_h))
    top_y = y + max(0.0, (h - box_h) / 2)
    for i, (block, (lines, _, font_sz, rhs)) in enumerate(zip(blocks, layouts, strict=True)):
        _code_block(s, block, lines, x + i * (cw + gap), top_y, cw, box_h, ctx, font_sz, rhs)


RENDERERS = {
    "image": lambda s, d, base, y, h, ctx: single_image(
        s, d["image"], LEFT, y, WIDTH, h, base, ctx
    ),
    "images": lambda s, d, base, y, h, ctx: images(s, d["images"], LEFT, y, WIDTH, h, base, ctx),
    "bullets": lambda s, d, _b, y, h, ctx: bullets_list(
        s,
        d["bullets"],
        LEFT + 0.10,
        y + 0.08,
        WIDTH - 0.20,
        h - 0.12,
        ctx,
        max_sz=17.5,
        space=14.0,
        anchor=MSO_ANCHOR.MIDDLE,
        lead=d.get("lead", ""),
    ),
    "numbered": lambda s, d, _b, y, h, ctx: _render_indexed_rows(
        s, d["numbered"], LEFT + 0.40, y, WIDTH - 0.80, h, ctx, max_sz=17.0
    ),
    "text": lambda s, d, _b, y, h, ctx: text_blocks(
        s, d["text"], LEFT + 0.20, y, WIDTH - 0.40, h, ctx
    ),
    "statement": lambda s, d, _b, y, h, ctx: statement(s, d["statement"], LEFT, y, WIDTH, h, ctx),
    "table": lambda s, d, _b, y, h, ctx: table(s, d["table"], LEFT, y, WIDTH, h, ctx),
    "flow": lambda s, d, _b, y, h, ctx: flow(s, d["flow"], LEFT, y, WIDTH, h, ctx),
    "stats": lambda s, d, _b, y, h, ctx: stats(s, d["stats"], LEFT, y, WIDTH, h, ctx),
    "compare": lambda s, d, _b, y, h, ctx: compare(s, d["compare"], LEFT, y, WIDTH, h, ctx),
    "bars": lambda s, d, _b, y, h, ctx: bars(s, d["bars"], LEFT, y, WIDTH, h, ctx),
    "grid": lambda s, d, _b, y, h, ctx: grid(s, d["grid"], LEFT, y, WIDTH, h, ctx),
    "code": lambda s, d, _b, y, h, ctx: code(s, d["code"], LEFT, y, WIDTH, h, ctx),
}


def _render_companion(
    s: Any,
    d: dict[str, Any],
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
    max_sz: float,
    space: float,
    anchor: Any = MSO_ANCHOR.TOP,
) -> None:
    if "text" in d:
        text_blocks(s, d["text"], x, y, w, h, ctx, max_sz=max_sz, anchor=anchor)
    else:
        bullets_list(
            s,
            d["bullets"],
            x,
            y,
            w,
            h,
            ctx,
            max_sz=max_sz,
            space=space,
            anchor=anchor,
            lead=d.get("lead", ""),
        )


def _companion_needed_h(
    d: dict[str, Any],
    w: float,
    avail_h: float,
    ctx: SlideContext,
    max_sz: float,
    space: float,
) -> float:
    if "text" in d:
        blocks = _normalize_text_blocks(d["text"])
        if not blocks:
            return 0.0
        if any(t for t, _ in blocks):
            _, bhs, gap, _ = _fit_labeled_text_layout(
                blocks, w, avail_h, ctx, title_base=max_sz + 1.0, body_base=max_sz
            )
            return min(avail_h, sum(bhs) + gap * max(0, len(blocks) - 1) + 0.08)
        _, est_h, _ = _fit_text_blocks_paras(blocks, w, avail_h, ctx, base_sz=max_sz)
        return min(avail_h, est_h + 0.12)
    paras, _ = _fit_bullet_list_paras(
        d.get("bullets", []),
        w,
        avail_h,
        ctx,
        max_sz=max_sz,
        space=space,
        lead=d.get("lead", ""),
    )
    return min(avail_h, (_estimate_paras_h(paras, w) + 0.12) if paras else 0.0)


def _render_combo(
    s: Any, d: dict[str, Any], base: Path, y: float, h: float, ctx: SlideContext
) -> bool:
    if "image" in d:
        _render_companion(s, d, LEFT, y, 4.45, h, ctx, 15.5, 12.0, MSO_ANCHOR.MIDDLE)
        hairline(s, LEFT + 4.72, y + 0.10, 0.012, h - 0.20, ctx.pal.border)
        single_image(s, d["image"], LEFT + 4.98, y, WIDTH - 4.98, h, base, ctx)
    elif "code" in d:
        code(s, d["code"], LEFT, y, 6.95, h, ctx, compact=True)
        _render_companion(s, d, LEFT + 7.28, y, WIDTH - 7.28, h, ctx, 15.0, 12.0, MSO_ANCHOR.MIDDLE)
    elif "stats" in d:
        stats_h = _stats_band_h(d["stats"], WIDTH, min(2.25, h * 0.44), ctx)
        comp_avail = max(0.80, h - stats_h - 0.34)
        comp_h = _companion_needed_h(d, WIDTH - 0.20, comp_avail, ctx, 15.0, 10.0)
        top_y = y + max(0.0, (h - (stats_h + 0.34 + comp_h)) / 2)
        stats(s, d["stats"], LEFT, top_y, WIDTH, stats_h, ctx)
        hairline(s, LEFT, top_y + stats_h + 0.14, WIDTH, 0.012, ctx.pal.border)
        by = top_y + stats_h + 0.34
        _render_companion(
            s, d, LEFT + 0.10, by, WIDTH - 0.20, max(0.80, y + h - by), ctx, 15.0, 10.0
        )
    elif "table" in d:
        tbl_h = _table_band_h(d["table"], WIDTH, h * 0.58)
        comp_avail = max(0.80, h - tbl_h - 0.24)
        comp_h = _companion_needed_h(d, WIDTH - 0.20, comp_avail, ctx, 14.5, 9.0)
        top_y = y + max(0.0, (h - (tbl_h + 0.24 + comp_h)) / 2)
        table(s, d["table"], LEFT, top_y, WIDTH, tbl_h, ctx)
        by = top_y + tbl_h + 0.24
        _render_companion(
            s, d, LEFT + 0.10, by, WIDTH - 0.20, max(0.80, y + h - by), ctx, 14.5, 9.0
        )
    else:
        return False
    return True


def evidence(s: Any, d: dict[str, Any], base: Path, y: float, h: float, ctx: SlideContext) -> None:
    if ("bullets" in d or "text" in d) and _render_combo(s, d, base, y, h, ctx):
        return
    for key, fn in RENDERERS.items():
        if key in d:
            fn(s, d, base, y, h, ctx)
            break


def _agenda_entries(d: dict[str, Any], sections: list[tuple[str, str]]) -> list[tuple[str, str]]:
    if items := d.get("items"):
        entries: list[tuple[str, str]] = []
        for it in items:
            if isinstance(it, dict):
                entries.append((str(it.get("title", "")), str(it.get("subtitle", ""))))
            else:
                entries.append((str(it), ""))
        return entries
    return sections


# --- Agenda & content slide wrappers ---
def _add_agenda_slide(
    prs: Any,
    d: dict[str, Any],
    sections: list[tuple[str, str]],
    slide_num: int,
    deck_title: str,
    ctx: SlideContext,
) -> Any:
    entries = _agenda_entries(d, sections)
    fn_paras, fn_y, fn_h, body_bottom, _ = _footnote_layout(d.get("footnote"), WIDTH, ctx)
    s, body_top, body_h = _add_content_header(
        prs,
        d.get("title", TITLES["agenda"]),
        d.get("subtitle", ""),
        d.get("kicker", "OVERVIEW"),
        ctx,
        body_bottom=body_bottom,
    )
    if entries:
        n = len(entries)
        compact = n >= 5
        step = min(1.06, body_h / n)
        top_y = body_top + max(0.0, (body_h - step * n) / 2)
        title_sz = 16.0 if compact else 19.5
        sub_sz = 12.5 if compact else 13.5
        for i, (sec_title, sub) in enumerate(entries):
            ry = top_y + i * step
            textbox(
                s,
                LEFT,
                ry + 0.06,
                0.52,
                step - 0.12,
                f"{i + 1:02d}",
                size=18.0 if compact else 20.0,
                color=ctx.pal.accent,
                bold=True,
                font=ctx.theme.heading_font,
                anchor=MSO_ANCHOR.MIDDLE,
                rich=False,
            )
            tx = LEFT + 0.68
            if compact:
                textbox(
                    s,
                    tx,
                    ry + 0.06,
                    5.00,
                    step - 0.12,
                    sec_title,
                    size=title_sz,
                    color=ctx.pal.ink,
                    bold=True,
                    font=ctx.theme.heading_font,
                    anchor=MSO_ANCHOR.MIDDLE,
                    rich=False,
                )
                if sub:
                    textbox(
                        s,
                        tx + 5.25,
                        ry + 0.06,
                        WIDTH - 5.93,
                        step - 0.12,
                        sub,
                        size=sub_sz,
                        color=ctx.pal.muted,
                        font=ctx.theme.body_font,
                        anchor=MSO_ANCHOR.MIDDLE,
                    )
            else:
                paras = [
                    ParaSpec(
                        text=sec_title,
                        size=title_sz,
                        color=ctx.pal.ink,
                        bold=True,
                        font=ctx.theme.heading_font,
                        line_spacing=1.18,
                        rich=False,
                        space_after=4.0 if sub else 0.0,
                    )
                ]
                if sub:
                    paras.append(
                        ParaSpec(
                            text=sub,
                            size=sub_sz,
                            color=ctx.pal.muted,
                            font=ctx.theme.body_font,
                            line_spacing=1.24,
                        )
                    )
                add_paragraphs_box(
                    s, tx, ry + 0.06, WIDTH - 0.68, step - 0.12, paras, MSO_ANCHOR.MIDDLE
                )
            if i < n - 1:
                hairline(s, LEFT, ry + step, WIDTH, 0.010, ctx.pal.border)
    _add_footnote(s, fn_paras, LEFT, fn_y, WIDTH, fn_h)
    _add_footer(s, slide_num, d.get("source", ""), deck_title, ctx)
    return s


def _add_content_slide(
    prs: Any,
    d: dict[str, Any],
    base: Path,
    slide_num: int,
    kicker: str,
    deck_title: str,
    ctx: SlideContext,
) -> Any:
    if (
        d.get("type") in {"summary", "tldr", "conclusion"}
        and ("bullets" in d or "numbered" in d or "text" in d)
        and not any(k in d for k in ("image", "code", "stats", "table"))
    ):
        return _render_split_takeaways(prs, d, slide_num, kicker, deck_title, ctx)
    if "callout" in d:
        return _render_callout_slide(prs, d, slide_num, kicker, deck_title, ctx)
    title = d.get("title", TITLES.get(d.get("type", ""), ""))
    fn_paras, fn_y, fn_h, body_bottom, _ = _footnote_layout(d.get("footnote"), WIDTH, ctx)
    s, body_top, body_h = _add_content_header(
        prs, title, d.get("subtitle", ""), kicker, ctx, body_bottom=body_bottom
    )
    evidence(s, d, base, body_top, body_h, ctx)
    _add_footnote(s, fn_paras, LEFT, fn_y, WIDTH, fn_h)
    _add_footer(s, slide_num, d.get("source", ""), deck_title, ctx)
    return s


def _resolve_kicker(d: dict[str, Any], kind: str, section_count: int, current_section: str) -> str:
    if "kicker" in d:
        return str(d["kicker"])
    if kind in {"summary", "tldr"}:
        return "SUMMARY"
    if kind == "conclusion":
        return "CONCLUSION"
    if current_section:
        return f"{section_count:02d} · {current_section}"
    return ""


# --- Validation ---
def _check_image_paths(name: str, d: dict[str, Any], base: Path) -> None:
    paths = [_image_parts(d["image"])[0]] if "image" in d else []
    paths += [it if isinstance(it, str) else it["path"] for it in d.get("images", [])]
    for rel in paths:
        if not _resolve_image(base, rel).exists():
            print(f"WARNING {name}: missing image {rel}")


def _check_code(name: str, d: dict[str, Any]) -> None:
    raw = d["code"]
    blocks = raw if isinstance(raw, list) else [raw]
    has_side = "bullets" in d or "text" in d
    if isinstance(raw, list) and not (1 <= len(raw) <= 2):
        print(f"WARNING {name}: code supports 1 or 2 blocks")
    if has_side and len(blocks) > 1:
        side_name = "text" if "text" in d else "bullets"
        print(f"WARNING {name}: combine {side_name} with a single code block only")
    w = 6.95 if has_side else (WIDTH - 0.34) / 2 if len(blocks) > 1 else WIDTH
    usable_w = max(0.80, w - 0.24 - 0.48 - 0.18)
    for b_idx, block in enumerate(blocks, 1):
        lines = _code_lines(block)
        if len(lines) > 14:
            print(f"WARNING {name}: code block {b_idx} has more than 14 lines")
        if (tone := block.get("tone")) and tone not in CODE_TONES:
            print(f"WARNING {name}: unknown code tone {tone!r}")
        for l_idx, ln in enumerate(lines, int(block.get("start_line", 1))):
            if _measure_line_in(ln, 8.5, mono=True, rich=False) > usable_w:
                print(
                    f"WARNING {name}: code block {b_idx} line {l_idx} ({len(ln)} chars) "
                    "exceeds container width and will wrap"
                )


def _check_grid_and_table_overflow(
    name: str, d: dict[str, Any], ctx: SlideContext, body_h: float
) -> None:
    if "grid" in d and len(d["grid"]) in {2, 3, 4, 6}:
        cards = d["grid"]
        cols, rows, _, _, cw, ch = _grid_geom(len(cards), WIDTH, body_h)
        for idx, card in enumerate(cards, 1):
            _, ok = _fit_title_and_text_paras(
                card["title"],
                card.get("text", ""),
                cw - 0.08,
                ch - 0.12,
                ctx,
                16.5 if cols <= 2 else 15.0,
                14.0 if (rows == 1 or cols <= 2) else 12.5,
                tag=card.get("tag", ""),
            )
            if not ok:
                print(f"WARNING {name}: grid card {idx} text overflows card height")
    if "table" in d and d["table"] and len(d["table"][0]) <= 6:
        rows = d["table"]
        cw = _table_col_widths(rows, max(len(r) for r in rows), WIDTH)
        tbl_avail = body_h * 0.58 if ("bullets" in d or "text" in d) else body_h
        _, _, _, ok = _fit_table_layout(rows, cw, tbl_avail)
        if not ok:
            print(f"WARNING {name}: table rows overflow available height")


def _check_column_overflow(name: str, d: dict[str, Any], ctx: SlideContext, body_h: float) -> None:
    if cols := d.get("compare", []):
        n = len(cols)
        gap = 0.42 if n <= 2 else 0.30
        cw = (WIDTH - gap * (n - 1)) / n
        base_sz = 15.5 if n <= 2 else 14.0
        space = 12.0 if n <= 2 else 10.0
        for idx, col in enumerate(cols, 1):
            pad = 0.06
            avail_h = max(0.50, body_h - 1.01)
            _, ok = _fit_compare_col_paras(col, cw - 2 * pad, avail_h, ctx, base_sz, space)
            if not ok:
                kind = "text" if col.get("text") else "bullets"
                print(f"WARNING {name}: compare column {idx} {kind} overflows available height")
    if steps := d.get("flow", []):
        n = len(steps)
        gap = 0.36 if n <= 4 else 0.26
        sw = (WIDTH - gap * (n - 1)) / n
        has_phase = any(st.get("phase") for st in steps)
        avail_h = max(0.80, body_h - (1.14 if has_phase else 0.86))
        for idx, st in enumerate(steps, 1):
            pad = 0.04
            _, ok = _fit_title_and_text_paras(
                st.get("title") or st.get("label", ""),
                st.get("text", ""),
                sw - 2 * pad,
                avail_h,
                ctx,
                16.5 if n <= 4 else 14.5,
                14.0 if n <= 4 else 12.5,
            )
            if not ok:
                print(f"WARNING {name}: flow step {idx} text overflows available height")


def _check_bullets_overflow(
    name: str, d: dict[str, Any], ctx: SlideContext, body_h: float, fn_delta: float = 0.0
) -> None:
    if "callout" in d and (c_bullets := d["callout"].get("bullets", [])):
        _, ok = _fit_bullet_list_paras(
            c_bullets, W - 5.95 - LEFT, body_h, ctx, max_sz=15.5, space=12.0
        )
        if not ok:
            print(f"WARNING {name}: callout bullets overflow available height")
    if "bullets" not in d:
        return
    lead = d.get("lead", "")
    if "image" in d:
        w, h, max_sz, sp = 4.45, body_h, 15.5, 12.0
    elif "code" in d:
        w, h, max_sz, sp = WIDTH - 7.28, body_h, 15.0, 12.0
    elif "stats" in d:
        w, h, max_sz, sp = (
            WIDTH - 0.20,
            max(0.80, body_h - min(2.25, body_h * 0.44) - 0.34),
            15.0,
            10.0,
        )
    elif "table" in d and d["table"]:
        tbl_h = _table_band_h(d["table"], WIDTH, body_h * 0.58)
        w, h, max_sz, sp = WIDTH - 0.20, max(0.80, body_h - tbl_h - 0.24), 14.5, 9.0
    elif d.get("type") in {"summary", "tldr", "conclusion"}:
        w, h, max_sz, sp = WIDTH - 4.20, BODY_BOTTOM - 1.05 - fn_delta, 16.5, 13.0
    else:
        w, h, max_sz, sp = WIDTH - 0.20, body_h - 0.12, 17.5, 14.0
    _, ok = _fit_bullet_list_paras(d["bullets"], w, h, ctx, max_sz=max_sz, space=sp, lead=lead)
    if not ok:
        print(f"WARNING {name}: bullets overflow available height")


def _check_text_fit(
    raw: Any, w: float, h: float, ctx: SlideContext, max_sz: float | None = None
) -> bool:
    blocks = _normalize_text_blocks(raw)
    if not blocks:
        return True
    if any(t for t, _ in blocks):
        t_base = (max_sz + 1.0) if max_sz is not None else 17.0
        b_base = max_sz if max_sz is not None else 15.0
        _, _, _, ok = _fit_labeled_text_layout(
            blocks, w, h, ctx, title_base=t_base, body_base=b_base
        )
        return ok
    _, _, ok = _fit_text_blocks_paras(blocks, w, h, ctx, base_sz=max_sz)
    return ok


def _text_box_geom(
    d: dict[str, Any], body_h: float, fn_delta: float = 0.0
) -> tuple[float, float, float | None]:
    if "image" in d:
        return 4.45, body_h, 15.5
    if "code" in d:
        return WIDTH - 7.28, body_h, 15.0
    if "stats" in d:
        return WIDTH - 0.20, max(0.80, body_h - min(2.25, body_h * 0.44) - 0.34), 15.0
    if "table" in d and d["table"]:
        tbl_h = _table_band_h(d["table"], WIDTH, body_h * 0.58)
        return WIDTH - 0.20, max(0.80, body_h - tbl_h - 0.24), 14.5
    if d.get("type") in {"summary", "tldr", "conclusion"}:
        return WIDTH - 4.20, BODY_BOTTOM - 1.05 - fn_delta, 16.5
    return WIDTH - 0.40, body_h, None


def _check_text_overflow(
    name: str, d: dict[str, Any], ctx: SlideContext, body_h: float, fn_delta: float = 0.0
) -> None:
    if (
        "callout" in d
        and (c_text := d["callout"].get("text"))
        and not _check_text_fit(c_text, W - 5.95 - LEFT, body_h, ctx, max_sz=15.5)
    ):
        print(f"WARNING {name}: callout text overflows available height")
    if "text" in d:
        w, h, max_sz = _text_box_geom(d, body_h, fn_delta)
        if not _check_text_fit(d["text"], w, h, ctx, max_sz=max_sz):
            print(f"WARNING {name}: text overflows available height")


def _check_evidence_overflow(
    name: str, d: dict[str, Any], ctx: SlideContext, body_h: float, fn_delta: float = 0.0
) -> None:
    if "statement" in d:
        _, _, ok = _fit_statement_paras(d["statement"], WIDTH - 0.90, body_h, ctx)
        if not ok:
            print(f"WARNING {name}: statement text overflows available height")
    _check_text_overflow(name, d, ctx, body_h, fn_delta)
    if "numbered" in d:
        is_split = d.get("type") in {"summary", "tldr", "conclusion"}
        max_w = (WIDTH - 4.20) if is_split else (WIDTH - 0.80)
        avail = (BODY_BOTTOM - 1.05 - fn_delta) if is_split else body_h
        _, _, _, ok = _fit_indexed_rows(d["numbered"], max_w, avail, ctx)
        if not ok:
            print(f"WARNING {name}: numbered items overflow available height")
    _check_bullets_overflow(name, d, ctx, body_h, fn_delta)
    _check_grid_and_table_overflow(name, d, ctx, body_h)
    _check_column_overflow(name, d, ctx, body_h)


def _validate_text_blocks(name: str, raw: Any, label: str = "text") -> None:
    blocks = _normalize_text_blocks(raw)
    if not blocks:
        print(f"WARNING {name}: {label} is empty")
    elif any(t for t, _ in blocks) and len(blocks) > 3:
        print(f"WARNING {name}: {label} has more than 3 labeled blocks")
    elif not any(t for t, _ in blocks) and len(blocks) > 4:
        print(f"WARNING {name}: {label} has more than 4 paragraphs")


def _check_callout_and_compare(name: str, d: dict[str, Any]) -> None:
    if callout := d.get("callout"):
        if "bullets" in callout and "text" in callout:
            print(f"WARNING {name}: callout should use either bullets or text, not both")
        if "text" in callout:
            _validate_text_blocks(name, callout["text"], label="callout text")
        if len(callout.get("bullets", [])) > 5:
            print(f"WARNING {name}: callout has more than 5 bullets")
    for i, col in enumerate(d.get("compare", []), 1):
        if "bullets" in col and "text" in col:
            print(f"WARNING {name}: compare column {i} should use either bullets or text")
        if "text" in col:
            _validate_text_blocks(name, col["text"], label=f"compare column {i} text")
        if len(col.get("bullets", [])) > 5:
            print(f"WARNING {name}: compare column {i} has more than 5 bullets")


def _check_evidence_details(
    name: str, d: dict[str, Any], ctx: SlideContext, body_h: float, fn_delta: float = 0.0
) -> None:
    if "statement" in d:
        txt, _, _ = _statement_parts(d["statement"])
        if not str(txt).strip():
            print(f"WARNING {name}: statement text is empty")
    if "text" in d:
        _validate_text_blocks(name, d["text"])
    _check_callout_and_compare(name, d)
    if any(float(it["value"]) < 0 for it in d.get("bars", [])):
        print(f"WARNING {name}: negative bar value (bars plot magnitudes only)")
    if tbl := d.get("table", []):
        if len({len(r) for r in tbl}) > 1:
            print(f"WARNING {name}: table rows have inconsistent column counts")
        if max((len(r) for r in tbl), default=0) > 6:
            print(f"WARNING {name}: table has more than 6 columns")
    _check_evidence_overflow(name, d, ctx, body_h, fn_delta)


def _check_layout_limits(
    name: str,
    d: dict[str, Any],
    base: Path | None,
    ctx: SlideContext,
    body_h: float,
    fn_delta: float = 0.0,
) -> None:
    if d.get("type") == "section" and SECTION_NUM_RE.match(d.get("title", "").strip()):
        print(
            f"WARNING {name}: section title starts with a number "
            "(deck.py auto-numbers sections and agenda)"
        )
    for key, (limit, unit) in LIMITS.items():
        if len(d.get(key, [])) > limit:
            print(f"WARNING {name}: more than {limit} {unit}")
    if "grid" in d and len(d["grid"]) not in {2, 3, 4, 6}:
        print(f"WARNING {name}: grid expects 2, 3, 4, or 6 cards")
    if "images" in d and len(d["images"]) != 2:
        print(f"WARNING {name}: images expects 2 figures (use image for 1)")
    if "code" in d:
        _check_code(name, d)
    _check_evidence_details(name, d, ctx, body_h, fn_delta)
    if base is not None:
        _check_image_paths(name, d, base)


def _check_footnote(name: str, d: dict[str, Any], ctx: SlideContext) -> float:
    raw = d.get("footnote")
    if raw is None:
        return 0.0
    is_str_list = isinstance(raw, list) and all(isinstance(it, str) for it in raw)
    if not isinstance(raw, str) and not is_str_list:
        print(f"WARNING {name}: footnote should be a string or list of strings")
    if not _normalize_footnotes(raw):
        return 0.0
    slide_type = d.get("type", "content")
    if slide_type in {"section", "thanks"}:
        print(f"WARNING {name}: footnote is not rendered on {slide_type} slides")
        return 0.0
    fn_w = (W - 5.95 - LEFT) if "callout" in d else WIDTH
    _, _, _, body_bottom, ok = _footnote_layout(raw, fn_w, ctx)
    if not ok:
        print(f"WARNING {name}: footnote overflows available height (keep to 1-3 short lines)")
    return BODY_BOTTOM - body_bottom


def _check_slide_meta(
    name: str, d: dict[str, Any], theme: Theme, require_notes: bool = True
) -> None:
    if d.get("type") not in VALID_TYPES:
        print(f"WARNING {name}: unknown slide type {d.get('type')!r}")
    if (emp := d.get("emphasis")) and emp not in VALID_EMPHASIS:
        print(f"WARNING {name}: unknown emphasis {emp!r}")
    if require_notes and not d.get("notes"):
        print(f"WARNING {name}: no presenter notes")
    title = d.get("title", "")
    if len(title) > 80:
        print(f"WARNING {name}: title is long")
    if d.get("type") in {"content", "agenda"}:
        _, lines, _ = _fit_wrapped_size(
            title,
            WIDTH,
            max_h=0.98,
            max_sz=26.0,
            min_sz=19.0,
            bold=True,
            serif=theme.heading_serif,
            max_lines=2,
        )
        if lines > 2:
            print(f"WARNING {name}: title wraps to {lines} lines (keep to 1-2 lines)")
    if len(d.get("bullets", [])) > 7:
        print(f"WARNING {name}: more than 7 bullets")


def check(spec: dict[str, Any], base: Path | None = None) -> None:
    """Warn when a slide drifts from the rules: theme, pacing, layout limits, overflow, notes."""
    raw_theme = spec.get("theme")
    if raw_theme and str(raw_theme).lower() not in VALID_THEMES:
        print(f"WARNING deck: unknown theme {raw_theme!r}")
    if (acc := spec.get("accent")) and (not isinstance(acc, str) or not HEX_RE.match(acc.strip())):
        print(f"WARNING deck: invalid accent hex {acc!r}")
    require_notes = spec.get("notes") is not False
    if require_notes and not spec.get("notes"):
        print("WARNING slide 1 (title): no presenter notes")
    if len(spec.get("title", "")) > 95:
        print("WARNING slide 1 (title): cover title is very long (> 95 chars)")

    theme = _resolve_theme(spec)
    slides = spec.get("slides", [])
    has_sections = any(d.get("type") == "section" for d in slides)
    all_renderers = set(RENDERERS) | {"callout"}

    for n, d in enumerate(slides, 2):
        name = f"slide {n} ({d.get('title') or d.get('type', 'unknown')})"
        _check_slide_meta(name, d, theme, require_notes=require_notes)
        slide_type = d.get("type", "content")
        if slide_type == "agenda" and not has_sections and not d.get("items"):
            print(f"WARNING {name}: agenda slide has no section slides or items to list")
        kinds = {k for k in all_renderers if k in d}
        if slide_type in {"content", "summary", "tldr", "conclusion"} and not kinds:
            print(f"WARNING {name}: {slide_type} slide has no evidence")
        elif len(kinds) > 1 and kinds not in ALLOWED_COMBOS:
            print(f"WARNING {name}: more than one kind of evidence {sorted(kinds)}")
        ctx = _slide_ctx(theme, str(d.get("emphasis", "default")))
        fn_delta = _check_footnote(name, d, ctx)
        body_h = max(1.0, (4.65 if d.get("subtitle") else 5.05) - fn_delta)
        _check_layout_limits(name, d, base, ctx, body_h, fn_delta)


# --- Deck builder ---
def build(spec: dict[str, Any], base: Path) -> Any:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(W), Inches(H)
    theme = _resolve_theme(spec)
    deck_title = spec.get("title", "")
    _add_title_slide(prs, spec, theme)

    sections = [
        (d.get("title", ""), d.get("subtitle", ""))
        for d in spec.get("slides", [])
        if d.get("type") == "section"
    ]
    total_sections = len(sections)
    section_count = 0
    current_section = ""

    for slide_num, d in enumerate(spec.get("slides", []), 2):
        kind = d.get("type", "content")
        ctx = _slide_ctx(theme, str(d.get("emphasis", "default")))
        if kind == "section":
            section_count += 1
            current_section = d.get("title", "")
            s = _add_section_slide(prs, d, section_count, total_sections, slide_num, theme)
        elif kind == "agenda":
            s = _add_agenda_slide(prs, d, sections, slide_num, deck_title, ctx)
        elif kind == "thanks":
            s = _add_thanks_slide(prs, d, spec, theme)
        else:
            kicker = _resolve_kicker(d, kind, section_count, current_section)
            s = _add_content_slide(prs, d, base, slide_num, kicker, deck_title, ctx)
        if isinstance(d.get("notes"), str) and d["notes"].strip():
            s.notes_slide.notes_text_frame.text = d["notes"]
    return prs


def default_output_path(spec_path: Path) -> Path:
    if spec_path.parent.name == "json":
        return spec_path.parent.parent / f"{spec_path.stem}.pptx"
    return spec_path.with_suffix(".pptx")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    spec_path = Path(sys.argv[1]).resolve()
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else default_output_path(spec_path)
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    check(spec, spec_path.parent)
    out.parent.mkdir(parents=True, exist_ok=True)
    build(spec, spec_path.parent).save(out)
    print(f"Saved {out}")
