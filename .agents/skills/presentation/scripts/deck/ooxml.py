"""Low-level python-pptx / OOXML drawing primitives for the deck builder."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

from .geometry import (
    BODY_BOTTOM,
    FOOTER_LINE_Y,
    LEFT,
    WIDTH,
    H,
    W,
    content_header_metrics,
    footnote_layout,
)
from .metrics import (
    CODE_FONT,
    ParaSpec,
    code_font_size,
    fit_wrapped_size,
    tokenize_inline,
)
from .themes import Color, SlideContext

LEFT_, CENTER, RIGHT_ = PP_ALIGN.LEFT, PP_ALIGN.CENTER, PP_ALIGN.RIGHT
TOP_ANCHOR, MID_ANCHOR = MSO_ANCHOR.TOP, MSO_ANCHOR.MIDDLE


def to_rgb(color: Color) -> RGBColor:
    return RGBColor(color[0], color[1], color[2])


def set_bg(slide: Any, color: Color) -> None:
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = to_rgb(color)


def _zero_margins(tf: Any) -> None:
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Inches(0)


def _add_runs(
    p: Any,
    text: str,
    size: float,
    color: Color,
    bold: bool,
    font: str,
    rich: bool,
    bold_color: Color | None,
    code_color: Color | None,
    tracking: float | None = None,
) -> None:
    for seg, is_bold, is_code in tokenize_inline(text, rich=rich):
        r = p.add_run()
        r.text = seg
        if seg.startswith(" ") or seg.endswith(" "):
            r._r.t.set(qn("xml:space"), "preserve")
        r.font.name = CODE_FONT if is_code else font
        r.font.size = Pt(code_font_size(size) if is_code else size)
        r.font.bold = bold or is_bold
        c = (
            code_color
            if (is_code and code_color)
            else (bold_color if (is_bold and bold_color) else color)
        )
        r.font.color.rgb = to_rgb(c)
        if tracking is not None:
            r._r.get_or_add_rPr().set("spc", str(int(round(tracking * 100))))


def _apply_bullet_xml(p: Any, color: Color, char: str, indent_in: float, level: int = 0) -> None:
    p.level = level
    pPr = p._p.get_or_add_pPr()
    for tag in ("a:buNone", "a:buClr", "a:buSzPct", "a:buChar", "a:buAutoNum"):
        old = pPr.find(qn(tag))
        if old is not None:
            pPr.remove(old)
    indent_emu = int(round(indent_in * 914400))
    hang_emu = int(round((0.18 if level == 0 else 0.16) * 914400))
    pPr.set("marL", str(indent_emu))
    pPr.set("indent", str(-hang_emu))
    r, g, b = color
    bu_clr = etree.SubElement(pPr, qn("a:buClr"))
    etree.SubElement(bu_clr, qn("a:srgbClr"), val=f"{r:02X}{g:02X}{b:02X}")
    etree.SubElement(pPr, qn("a:buSzPct"), val="100000" if level == 0 else "90000")
    etree.SubElement(pPr, qn("a:buChar"), char=char)


def add_paragraphs_box(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    paras: list[ParaSpec],
    anchor: Any = TOP_ANCHOR,
    align: Any = LEFT_,
) -> Any:
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    _zero_margins(tf)
    for i, spec in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spec.line_spacing
        if spec.space_after > 0:
            p.space_after = Pt(spec.space_after)
        _add_runs(
            p,
            spec.text,
            spec.size,
            spec.color,
            spec.bold,
            spec.font,
            spec.rich,
            spec.bold_color,
            spec.code_color,
            tracking=spec.tracking,
        )
        if spec.bullet_color is not None:
            _apply_bullet_xml(
                p, spec.bullet_color, spec.bullet_char, spec.indent_in, spec.bullet_level
            )
    return tb


@dataclass(frozen=True)
class TextStyle:
    size: float = 15.0
    color: Color = (0, 0, 0)
    bold: bool = False
    font: str = "Calibri"
    align: Any = LEFT_
    anchor: Any = TOP_ANCHOR
    line_spacing: float = 1.25
    tracking: float | None = None
    rich: bool = True
    bold_color: Color | None = None
    code_color: Color | None = None


def textbox(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    text: str,
    *,
    style: TextStyle,
) -> Any:
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = style.anchor
    _zero_margins(tf)
    p = tf.paragraphs[0]
    p.alignment = style.align
    p.line_spacing = style.line_spacing
    _add_runs(
        p,
        text,
        style.size,
        style.color,
        style.bold,
        style.font,
        style.rich,
        style.bold_color,
        style.code_color,
        tracking=style.tracking,
    )
    return tb


def box(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    fill: Color | None = None,
    border: Color | None = None,
    border_pt: float = 0.75,
) -> Any:
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.shadow.inherit = False
    style_el = sh._element.find(qn("p:style"))
    if style_el is not None:
        sh._element.remove(style_el)
    if fill is not None:
        sh.fill.solid()
        sh.fill.fore_color.rgb = to_rgb(fill)
    else:
        sh.fill.background()
    if border is not None:
        sh.line.color.rgb = to_rgb(border)
        sh.line.width = Pt(border_pt)
    else:
        sh.line.fill.background()
    return sh


def rounded_box(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    fill: Color,
    border: Color | None = None,
    border_pt: float = 0.75,
    radius: float = 0.04,
) -> Any:
    sh = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h)
    )
    sh.adjustments[0] = radius
    sh.shadow.inherit = False
    style_el = sh._element.find(qn("p:style"))
    if style_el is not None:
        sh._element.remove(style_el)
    sh.fill.solid()
    sh.fill.fore_color.rgb = to_rgb(fill)
    if border is not None:
        sh.line.color.rgb = to_rgb(border)
        sh.line.width = Pt(border_pt)
    else:
        sh.line.fill.background()
    return sh


def hairline(slide: Any, x: float, y: float, w: float, h: float, color: Color) -> Any:
    return box(slide, x, y, w, h, fill=color)


def add_left_tint_panel(
    slide: Any, panel_w: float, height: float, fill: Color, border: Color
) -> None:
    """Insert a background left panel behind slide shapes with a right-edge hairline."""
    panel = box(slide, 0.0, 0.0, panel_w, height, fill=fill)
    el = panel._element
    slide.shapes._spTree.remove(el)
    slide.shapes._spTree.insert(2, el)
    hairline(slide, panel_w, 0.0, 0.012, height, border)


def add_kicker(
    slide: Any,
    x: float,
    y: float,
    w: float,
    text: str,
    color: Color,
    font: str,
    *,
    size: float = 9.5,
    tracking: float = 1.2,
    h: float = 0.24,
) -> None:
    textbox(
        slide,
        x,
        y,
        w,
        h,
        text.upper(),
        style=TextStyle(
            size=size,
            color=color,
            bold=True,
            font=font,
            line_spacing=1.05,
            tracking=tracking,
            rich=False,
        ),
    )


def add_subtitle(
    slide: Any,
    x: float,
    y: float,
    w: float,
    max_h: float,
    text: str,
    ctx: SlideContext,
    *,
    max_sz: float = 14.5,
    min_sz: float = 11.5,
    line_spacing: float = 1.30,
) -> float:
    """Fit and render a rich theme-font subtitle; return its estimated height."""
    sz, _, est_h = fit_wrapped_size(
        text,
        w,
        max_h=max_h,
        max_sz=max_sz,
        min_sz=min_sz,
        line_spacing=line_spacing,
        rich=True,
    )
    textbox(
        slide,
        x,
        y,
        w,
        est_h + 0.06,
        text,
        style=TextStyle(
            size=sz,
            color=ctx.pal.muted,
            font=ctx.theme.body_font,
            line_spacing=line_spacing,
            rich=True,
            bold_color=ctx.pal.ink,
            code_color=ctx.pal.accent_dark,
        ),
    )
    return est_h


def add_plain_table(
    slide: Any, n_rows: int, n_cols: int, x: float, y: float, w: float, h: float
) -> Any:
    shape = slide.shapes.add_table(n_rows, n_cols, Inches(x), Inches(y), Inches(w), Inches(h))
    tblPr = shape.table._tbl.tblPr
    style_id = tblPr.find(qn("a:tableStyleId"))
    if style_id is not None:
        tblPr.remove(style_id)
    for attr in ("bandRow", "firstRow", "bandCol", "firstCol", "lastRow", "lastCol"):
        tblPr.set(attr, "0")
    return shape


def set_cell_borders(
    cell: Any,
    bottom: tuple[Color, float] | None = None,
    right: tuple[Color, float] | None = None,
) -> None:
    """Set bottom/right cell borders. Call BEFORE `cell.fill.solid()` for valid OOXML."""
    tcPr = cell._tc.get_or_add_tcPr()
    for tag, spec in (("a:lnL", None), ("a:lnR", right), ("a:lnT", None), ("a:lnB", bottom)):
        old = tcPr.find(qn(tag))
        if old is not None:
            tcPr.remove(old)
        if spec is None:
            ln = etree.SubElement(tcPr, qn(tag), w="0")
            etree.SubElement(ln, qn("a:noFill"))
        else:
            color, width_pt = spec
            r, g, b = color
            ln = etree.SubElement(tcPr, qn(tag), w=str(int(round(width_pt * 12700))))
            sf = etree.SubElement(ln, qn("a:solidFill"))
            etree.SubElement(sf, qn("a:srgbClr"), val=f"{r:02X}{g:02X}{b:02X}")


def _add_slide_number(
    slide: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    color: Color,
    font: str,
    lang: str,
    slide_num: int = 1,
) -> None:
    tb = textbox(
        slide,
        x,
        y,
        w,
        h,
        "",
        style=TextStyle(size=9.5, color=color, font=font, align=RIGHT_, rich=False),
    )
    p = tb.text_frame.paragraphs[0]
    fld = etree.SubElement(
        p._p, qn("a:fld"), id="{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}", type="slidenum"
    )
    rPr = etree.SubElement(fld, qn("a:rPr"), lang=lang, sz="950")
    sf = etree.SubElement(rPr, qn("a:solidFill"))
    r, g, b = color
    etree.SubElement(sf, qn("a:srgbClr"), val=f"{r:02X}{g:02X}{b:02X}")
    etree.SubElement(rPr, qn("a:latin"), typeface=font)
    etree.SubElement(fld, qn("a:t")).text = str(slide_num)


def new_slide(prs: Presentation, bg: Color) -> Any:
    layout = next((ly for ly in prs.slide_layouts if ly.name == "Blank"), prs.slide_layouts[5])
    slide = prs.slides.add_slide(layout)
    set_bg(slide, bg)
    return slide


def add_footer(
    slide: Any,
    slide_num: int,
    source: str,
    deck_title: str,
    ctx: SlideContext,
    show_line: bool = True,
) -> None:
    if show_line:
        hairline(slide, LEFT, FOOTER_LINE_Y, WIDTH, 0.012, ctx.pal.border)
    left_txt = source if source else deck_title
    if left_txt:
        textbox(
            slide,
            LEFT,
            FOOTER_LINE_Y + 0.08,
            WIDTH - 1.0,
            0.28,
            left_txt,
            style=TextStyle(
                size=9.5,
                color=ctx.pal.subtle,
                font=ctx.theme.body_font,
                rich=False,
            ),
        )
    _add_slide_number(
        slide,
        W - LEFT - 0.80,
        FOOTER_LINE_Y + 0.08,
        0.80,
        0.28,
        ctx.pal.muted,
        ctx.theme.body_font,
        ctx.lang,
        slide_num=slide_num,
    )


def add_footnote(slide: Any, raw: Any, x: float, w: float, ctx: SlideContext) -> float:
    paras, fn_h, fn_y, body_bottom, _ = footnote_layout(raw, w, ctx)
    if not paras:
        return BODY_BOTTOM
    add_paragraphs_box(slide, x, fn_y, w, fn_h, paras, anchor=TOP_ANCHOR, align=LEFT_)
    return body_bottom


def add_content_header(
    slide: Any, kicker: str, title: str, subtitle: str, ctx: SlideContext
) -> float:
    theme, pal = ctx.theme, ctx.pal
    if ctx.is_accent:
        hairline(slide, 0.0, 0.0, W, 0.06, pal.accent)
    t_sz, t_h, sub_sz, sub_h, body_top_y = content_header_metrics(kicker, title, subtitle, ctx)
    y = 0.42
    if kicker:
        add_kicker(slide, LEFT, y, WIDTH, kicker, pal.accent_dark, theme.body_font)
        y += 0.30
    textbox(
        slide,
        LEFT,
        y,
        WIDTH,
        t_h + 0.06,
        title,
        style=TextStyle(
            size=t_sz,
            color=pal.ink,
            bold=True,
            font=theme.heading_font,
            line_spacing=1.12,
            rich=False,
        ),
    )
    y += t_h + 0.10
    if subtitle:
        textbox(
            slide,
            LEFT,
            y,
            WIDTH,
            sub_h + 0.06,
            subtitle,
            style=TextStyle(
                size=sub_sz,
                color=pal.muted,
                font=theme.body_font,
                line_spacing=1.30,
                rich=True,
                bold_color=pal.ink,
                code_color=pal.accent_dark,
            ),
        )
        y += sub_h + 0.14
    hairline(slide, LEFT, y, WIDTH, 0.015, pal.border)
    return body_top_y


def format_meta(spec: dict[str, Any]) -> str:
    parts = [str(spec.get(k, "")).strip() for k in ("author", "date") if spec.get(k)]
    return "  ·  ".join(parts)


def make_prs() -> Presentation:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(W), Inches(H)
    return prs
