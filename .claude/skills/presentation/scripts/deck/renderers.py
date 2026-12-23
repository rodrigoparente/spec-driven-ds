"""Evidence renderers and top-level python-pptx presentation builder."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from pptx.util import Inches, Pt

from .chrome import (
    add_agenda_slide,
    add_section_slide,
    add_split_takeaways_shell,
    add_thanks_slide,
    add_title_slide,
)
from .geometry import (
    CALLOUT_CONTENT_W,
    CALLOUT_PANEL_W,
    CALLOUT_RIGHT_X,
    COMBO_CODE_COMPANION_W,
    COMBO_CODE_GAP,
    COMBO_CODE_W,
    COMBO_IMAGE_COMPANION_W,
    GRID_TEXT_H_PAD,
    LEFT,
    SPLIT_BODY_Y,
    TAKEAWAY_TYPES,
    TITLES,
    WIDTH,
    H,
    W,
    build_labeled_block_paras,
    callout_header_metrics,
    code_header_h,
    code_lines,
    compare_geom,
    fit_bullet_list_paras,
    fit_code_layout,
    fit_compare_col_paras,
    fit_indexed_rows,
    fit_labeled_text_layout,
    fit_statement_paras,
    fit_table_layout,
    fit_text_blocks_paras,
    fit_title_and_text_paras,
    grid_geom,
    image_parts,
    is_numeric_col,
    measure_compare_header_h,
    normalize_text_blocks,
    resolve_image,
    resolve_kicker,
    stats_band_h,
    table_band_h,
    table_col_widths,
)
from .metrics import CODE_FONT, fit_single_line, measure_line_in
from .ooxml import (
    CENTER,
    LEFT_,
    MID_ANCHOR,
    RIGHT_,
    TOP_ANCHOR,
    TextStyle,
    _add_runs,
    add_content_header,
    add_footer,
    add_footnote,
    add_kicker,
    add_left_tint_panel,
    add_paragraphs_box,
    add_plain_table,
    box,
    hairline,
    make_prs,
    new_slide,
    rounded_box,
    set_cell_borders,
    textbox,
    to_rgb,
)
from .themes import (
    CODE_BG,
    CODE_BORDER,
    CODE_FG,
    CODE_NUM,
    CODE_TONES,
    SlideContext,
    resolve_theme,
    slide_ctx,
)


def bullets_list(
    slide: Any,
    items: list[Any],
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
    max_sz: float = 16.5,
    space: float = 12.0,
    lead: str = "",
) -> None:
    paras, _ = fit_bullet_list_paras(items, w, h, ctx, max_sz=max_sz, space=space, lead=lead)
    if paras:
        add_paragraphs_box(slide, x, y, w, h, paras, anchor=TOP_ANCHOR, align=LEFT_)


def render_indexed_rows(
    slide: Any, items: list[Any], x: float, y: float, w: float, h: float, ctx: SlideContext
) -> None:
    sz, row_gap, heights, _ = fit_indexed_rows(items, w, h)
    cur_y = y
    for i, (item, rh) in enumerate(zip(items, heights, strict=False), 1):
        textbox(
            slide,
            x,
            cur_y,
            0.52,
            rh,
            f"{i:02d}",
            style=TextStyle(
                size=sz + 2.0,
                color=ctx.pal.accent,
                bold=True,
                font=ctx.theme.heading_font,
                rich=False,
            ),
        )
        textbox(
            slide,
            x + 0.64,
            cur_y,
            w - 0.64,
            rh,
            str(item),
            style=TextStyle(
                size=sz,
                color=ctx.pal.text,
                font=ctx.theme.body_font,
                line_spacing=1.28,
                rich=True,
                bold_color=ctx.pal.ink,
                code_color=ctx.pal.accent_dark,
            ),
        )
        cur_y += rh + row_gap


def statement(
    slide: Any, raw: Any, x: float, y: float, w: float, h: float, ctx: SlideContext
) -> None:
    paras, est_h, _ = fit_statement_paras(raw, w - 0.55, h, ctx)
    bar_h = min(h, max(1.10, est_h + 0.16))
    bar_y = y + max(0.0, (h - bar_h) / 2)
    hairline(slide, x, bar_y, 0.06, bar_h, ctx.pal.accent)
    add_paragraphs_box(slide, x + 0.36, bar_y, w - 0.46, bar_h, paras, anchor=MID_ANCHOR)


def text_blocks(
    slide: Any,
    raw: Any,
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
    max_sz: float | None = None,
) -> None:
    blocks = normalize_text_blocks(raw)
    if not blocks:
        return
    if any(t for t, _ in blocks):
        t_base = (max_sz + 1.0) if max_sz is not None else 17.0
        b_base = max_sz if max_sz is not None else 15.0
        t_sz, b_sz, gap, _ = fit_labeled_text_layout(
            blocks, w, h, ctx, title_base=t_base, body_base=b_base
        )
        paras = build_labeled_block_paras(blocks, ctx, t_sz, b_sz, gap * 72.0)
        add_paragraphs_box(slide, x, y, w, h, paras, anchor=TOP_ANCHOR)
    else:
        paras, _, _ = fit_text_blocks_paras(blocks, w, h, ctx, base_sz=max_sz)
        add_paragraphs_box(slide, x, y, w, h, paras, anchor=TOP_ANCHOR)


def stats(
    slide: Any,
    items: list[dict[str, Any]],
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
) -> None:
    n = max(1, len(items))
    gap = 0.42
    cw = (w - gap * (n - 1)) / n
    band_h = stats_band_h(items, w, h, ctx)
    for i, it in enumerate(items):
        cx = x + i * (cw + gap)
        val = str(it.get("value", ""))
        v_sz = fit_single_line(
            val, cw, 40.0 if n <= 3 else 34.0, 22.0, bold=True, serif=ctx.theme.heading_serif
        )
        hairline(slide, cx, y, cw, 0.025, ctx.pal.border_strong)
        textbox(
            slide,
            cx,
            y + 0.14,
            cw,
            v_sz / 72.0 * 1.15,
            val,
            style=TextStyle(
                size=v_sz,
                color=ctx.pal.accent_dark,
                bold=True,
                font=ctx.theme.heading_font,
                line_spacing=1.05,
                rich=False,
            ),
        )
        lbl_y = y + 0.14 + v_sz / 72.0 * 1.18
        if label := str(it.get("label", "")):
            textbox(
                slide,
                cx,
                lbl_y,
                cw,
                max(0.32, band_h - (lbl_y - y) - (0.28 if it.get("delta") else 0.0)),
                label,
                style=TextStyle(
                    size=13.0,
                    color=ctx.pal.text,
                    font=ctx.theme.body_font,
                    line_spacing=1.22,
                    rich=True,
                    bold_color=ctx.pal.ink,
                    code_color=ctx.pal.accent_dark,
                ),
            )
        if delta := str(it.get("delta", "")):
            textbox(
                slide,
                cx,
                y + band_h - 0.28,
                cw,
                0.26,
                delta,
                style=TextStyle(
                    size=11.5,
                    color=ctx.pal.muted,
                    font=ctx.theme.body_font,
                    rich=True,
                    bold_color=ctx.pal.ink,
                    code_color=ctx.pal.accent_dark,
                ),
            )


def bars(
    slide: Any,
    items: list[dict[str, Any]],
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
) -> None:
    if not items:
        return
    n = len(items)
    row_h = min(0.62, h / max(1, n))
    vals = [abs(float(it.get("value", 0))) for it in items]
    max_v = max(vals) or 1.0
    lbl_sz = 12.5 if n <= 6 else 11.0
    max_lbl = max(measure_line_in(str(it.get("label", "")), lbl_sz, rich=False) for it in items)
    max_val = max(
        measure_line_in(str(it.get("display", it.get("value", ""))), lbl_sz, bold=True, rich=False)
        for it in items
    )
    lw = min(4.3, max(1.6, max_lbl + 0.25))
    vw = min(1.5, max(0.75, max_val + 0.20))
    track_w = max(1.2, w - lw - vw - 0.36)
    track_x = x + lw + 0.18
    cur_y = y + 0.08
    bar_h = min(0.28, row_h * 0.50)

    for it, v in zip(items, vals, strict=False):
        hl = bool(it.get("highlight"))
        textbox(
            slide,
            x,
            cur_y,
            lw,
            row_h * 0.85,
            str(it.get("label", "")),
            style=TextStyle(
                size=lbl_sz,
                color=ctx.pal.ink if hl else ctx.pal.text,
                bold=hl,
                font=ctx.theme.body_font,
                align=RIGHT_,
                anchor=MID_ANCHOR,
                rich=False,
            ),
        )
        by = cur_y + (row_h * 0.85 - bar_h) / 2
        box(slide, track_x, by, track_w, bar_h, fill=ctx.pal.tint)
        fill_w = max(0.04, track_w * (v / max_v))
        box(slide, track_x, by, fill_w, bar_h, fill=ctx.pal.accent if hl else ctx.pal.border_strong)
        disp = str(it.get("display", it.get("value", "")))
        textbox(
            slide,
            track_x + track_w + 0.16,
            cur_y,
            vw,
            row_h * 0.85,
            disp,
            style=TextStyle(
                size=lbl_sz,
                color=ctx.pal.accent_dark if hl else ctx.pal.muted,
                bold=hl,
                font=ctx.theme.body_font,
                anchor=MID_ANCHOR,
                rich=False,
            ),
        )
        cur_y += row_h


def compare(
    slide: Any,
    cols: list[dict[str, Any]],
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
) -> None:
    n = max(1, len(cols))
    gap, cw, base_sz, space = compare_geom(n, w)
    for i, col in enumerate(cols):
        cx = x + i * (cw + gap)
        pad = 0.06
        hdr_off, t_sz, t_h = measure_compare_header_h(col, cw - 2 * pad, ctx.theme.heading_serif)
        textbox(
            slide,
            cx + pad,
            y,
            cw - 2 * pad,
            t_h + 0.04,
            str(col.get("title", "")),
            style=TextStyle(
                size=t_sz,
                color=ctx.pal.ink,
                bold=True,
                font=ctx.theme.heading_font,
                line_spacing=1.12,
                rich=False,
            ),
        )
        if sub := str(col.get("subtitle", "")).strip():
            textbox(
                slide,
                cx + pad,
                y + t_h + 0.06,
                cw - 2 * pad,
                max(0.30, hdr_off - t_h - 0.28),
                sub,
                style=TextStyle(
                    size=12.0,
                    color=ctx.pal.muted,
                    font=ctx.theme.body_font,
                    line_spacing=1.18,
                    rich=True,
                    bold_color=ctx.pal.ink,
                    code_color=ctx.pal.accent_dark,
                ),
            )
        hairline(slide, cx + pad, y + hdr_off - 0.12, cw - 2 * pad, 0.025, ctx.pal.accent)
        paras, _ = fit_compare_col_paras(
            col, cw - 2 * pad, max(0.50, h - hdr_off), ctx, base_sz, space
        )
        if paras:
            add_paragraphs_box(
                slide, cx + pad, y + hdr_off, cw - 2 * pad, max(0.50, h - hdr_off), paras
            )
        if i < n - 1:
            hairline(slide, cx + cw + gap / 2, y, 0.012, h - 0.10, ctx.pal.border)


def flow(
    slide: Any,
    steps: list[dict[str, Any]],
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
) -> None:
    n = max(1, len(steps))
    gap = 0.36 if n <= 4 else 0.26
    sw = (w - gap * (n - 1)) / n
    has_phase = any(st.get("phase") for st in steps)
    top_off = 1.14 if has_phase else 0.86
    for i, st in enumerate(steps, 1):
        sx = x + (i - 1) * (sw + gap)
        if has_phase:
            phase = str(st.get("phase", "")).strip()
            if phase:
                add_kicker(
                    slide, sx, y, sw, phase, ctx.pal.accent_dark, ctx.theme.body_font, size=9.0
                )
        ny = y + (0.28 if has_phase else 0.0)
        badge = rounded_box(
            slide, sx, ny, 0.44, 0.44, fill=ctx.pal.tint, border=ctx.pal.border_strong, radius=0.5
        )
        badge.text_frame.vertical_anchor = MID_ANCHOR
        p = badge.text_frame.paragraphs[0]
        p.alignment = CENTER
        r = p.add_run()
        r.text = str(i)
        r.font.name = ctx.theme.heading_font
        r.font.size = Pt(14.0)
        r.font.bold = True
        r.font.color.rgb = to_rgb(ctx.pal.accent_dark)
        if i < n:
            hairline(
                slide, sx + 0.50, ny + 0.21, sw - 0.50 + gap - 0.08, 0.015, ctx.pal.border_strong
            )
        paras, _ = fit_title_and_text_paras(
            str(st.get("title") or st.get("label", "")),
            str(st.get("text", "")),
            sw - 0.08,
            max(0.80, h - top_off),
            ctx,
            16.5 if n <= 4 else 14.5,
            14.0 if n <= 4 else 12.5,
        )
        add_paragraphs_box(slide, sx + 0.04, y + top_off, sw - 0.08, max(0.80, h - top_off), paras)


def grid(
    slide: Any,
    cards: list[dict[str, Any]],
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
) -> None:
    n = len(cards)
    cols, rows, gx, gy, cw, ch = grid_geom(n, w, h)
    for idx, card in enumerate(cards):
        r, c = divmod(idx, cols)
        cx = x + c * (cw + gx)
        cy = y + r * (ch + gy)
        hairline(slide, cx, cy, cw, 0.025, ctx.pal.border_strong)
        paras, _ = fit_title_and_text_paras(
            str(card.get("title", "")),
            str(card.get("text", "")),
            cw - 0.08,
            ch - GRID_TEXT_H_PAD,
            ctx,
            16.5 if cols <= 2 else 15.0,
            14.0 if (rows == 1 or cols <= 2) else 12.5,
            tag=str(card.get("tag", "")),
        )
        add_paragraphs_box(slide, cx + 0.04, cy + 0.14, cw - 0.08, ch - GRID_TEXT_H_PAD, paras)
    for r in range(1, rows):
        hy = y + r * ch + (r - 0.5) * gy
        hairline(slide, x, hy, w, 0.012, ctx.pal.border)


def table(
    slide: Any,
    rows: list[list[Any]],
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
) -> None:
    if not rows:
        return
    n_rows = len(rows)
    n_cols = max(len(r) for r in rows)
    cw = table_col_widths(rows, n_cols, w)
    sz, heights, total_h, _ = fit_table_layout(rows, cw, h)
    h_sz = max(9.5, sz - 0.5)
    shape = add_plain_table(slide, n_rows, n_cols, x, y, w, total_h)
    tbl = shape.table
    for c_idx, width in enumerate(cw):
        tbl.columns[c_idx].width = Inches(width)
    num_cols = [is_numeric_col(rows, c) for c in range(n_cols)]
    for r_idx, row in enumerate(rows):
        tbl.rows[r_idx].height = Inches(heights[r_idx])
        is_hdr = r_idx == 0
        for c_idx in range(n_cols):
            cell = tbl.cell(r_idx, c_idx)
            set_cell_borders(
                cell,
                bottom=(ctx.pal.ink if is_hdr else ctx.pal.border, 1.2 if is_hdr else 0.6),
                right=None,
            )
            cell.fill.solid()
            cell.fill.fore_color.rgb = to_rgb(ctx.pal.tint if is_hdr else ctx.pal.bg)
            cell.margin_left = cell.margin_right = Inches(0.11)
            cell.margin_top = cell.margin_bottom = Inches(0.06)
            cell.vertical_anchor = MID_ANCHOR
            val = str(row[c_idx]) if c_idx < len(row) else ""
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.alignment = RIGHT_ if (num_cols[c_idx] and not is_hdr) else LEFT_

            _add_runs(
                p,
                val,
                h_sz if is_hdr else sz,
                ctx.pal.ink if is_hdr else ctx.pal.text,
                bold=is_hdr,
                font=ctx.theme.body_font,
                rich=not is_hdr,
                bold_color=ctx.pal.ink,
                code_color=ctx.pal.accent_dark,
            )


def _fit_picture(slide: Any, img_path: Path, x: float, y: float, w: float, h: float) -> Any:
    pic = slide.shapes.add_picture(str(img_path), Inches(x), Inches(y))
    iw, ih = pic.width, pic.height
    scale = min(Inches(w) / iw, Inches(h) / ih)
    pic.width = int(iw * scale)
    pic.height = int(ih * scale)
    pic.left = Inches(x) + (int(Inches(w)) - pic.width) // 2
    pic.top = Inches(y) + (int(Inches(h)) - pic.height) // 2
    return pic


def _draw_caption(slide: Any, x: float, y: float, w: float, cap: str, ctx: SlideContext) -> None:
    if not cap:
        return
    textbox(
        slide,
        x,
        y,
        w,
        0.34,
        cap,
        style=TextStyle(
            size=10.5,
            color=ctx.pal.muted,
            font=ctx.theme.body_font,
            align=CENTER,
            rich=True,
            bold_color=ctx.pal.ink,
            code_color=ctx.pal.accent_dark,
        ),
    )


def single_image(
    slide: Any, spec: Any, base: Path, x: float, y: float, w: float, h: float, ctx: SlideContext
) -> None:
    rel, cap = image_parts(spec)
    img_path = resolve_image(base, rel)
    if img_path is None or not img_path.is_file():
        return
    img_h = h - (0.44 if cap else 0.0)
    _fit_picture(slide, img_path, x, y, w, img_h)
    _draw_caption(slide, x, y + img_h + 0.10, w, cap, ctx)


def images(
    slide: Any,
    items: list[Any],
    base: Path,
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
) -> None:
    gap = 0.36
    cw = (w - gap) / 2
    for i, item in enumerate(items[:2]):
        single_image(slide, item, base, x + i * (cw + gap), y, cw, h, ctx)


def _code_block(
    slide: Any,
    block: dict[str, Any],
    x: float,
    y: float,
    w: float,
    h: float,
    font_sz: float,
    row_h: float,
    font: str,
) -> None:
    tone = str(block.get("tone") or "info").lower()
    accent_c, badge_bg, badge_fg = CODE_TONES.get(tone, CODE_TONES["info"])
    hdr_h = code_header_h(block)
    box(slide, x, y, w, h, fill=CODE_BG, border=CODE_BORDER, border_pt=0.8)
    hairline(slide, x, y, 0.04, h, accent_c)
    if hdr_h > 0:
        title = str(block.get("title", "")).strip()
        if title:
            textbox(
                slide,
                x + 0.22,
                y + 0.10,
                w - 1.50,
                0.28,
                title,
                style=TextStyle(size=10.5, color=CODE_FG, bold=True, font=CODE_FONT, rich=False),
            )
        if block.get("tone") or block.get("badge"):
            badge_txt = str(block.get("badge") or tone.upper())
            bw = max(0.74, measure_line_in(f"● {badge_txt}", 9.0, bold=True, rich=False) + 0.24)
            rounded_box(slide, x + w - bw - 0.16, y + 0.09, bw, 0.24, fill=badge_bg, radius=0.25)
            textbox(
                slide,
                x + w - bw - 0.16,
                y + 0.09,
                bw,
                0.24,
                f"● {badge_txt}",
                style=TextStyle(
                    size=8.5,
                    color=badge_fg,
                    bold=True,
                    font=font,
                    align=CENTER,
                    anchor=MID_ANCHOR,
                    rich=False,
                ),
            )
        hairline(slide, x + 0.04, y + hdr_h, w - 0.04, 0.010, CODE_BORDER)

    lines = code_lines(block)
    start_ln = int(block.get("start_line", 1))
    hl = set(block.get("highlight") or [])
    cy = y + hdr_h + 0.12
    for offset, ln in enumerate(lines):
        ln_no = start_ln + offset
        if ln_no in hl:
            box(slide, x + 0.04, cy, w - 0.08, row_h, fill=badge_bg)
        textbox(
            slide,
            x + 0.14,
            cy,
            0.38,
            row_h,
            str(ln_no),
            style=TextStyle(
                size=max(7.5, font_sz - 1.0),
                color=CODE_NUM,
                font=CODE_FONT,
                align=RIGHT_,
                anchor=MID_ANCHOR,
                rich=False,
            ),
        )
        textbox(
            slide,
            x + 0.60,
            cy,
            w - 0.72,
            row_h,
            ln if ln else " ",
            style=TextStyle(
                size=font_sz, color=CODE_FG, font=CODE_FONT, anchor=MID_ANCHOR, rich=False
            ),
        )
        cy += row_h


def code(slide: Any, raw: Any, x: float, y: float, w: float, h: float, ctx: SlideContext) -> None:
    blocks = raw if isinstance(raw, list) else [raw]
    n = len(blocks)
    gap = 0.34
    cw = (w - gap * (n - 1)) / max(1, n)
    for i, block in enumerate(blocks[:2]):
        if not isinstance(block, dict):
            continue
        lines = code_lines(block)
        hdr_h = code_header_h(block)
        sz, rhs, _ = fit_code_layout(lines, max(0.80, cw - 0.90), max(0.60, h - hdr_h - 0.24))
        _code_block(slide, block, x + i * (cw + gap), y, cw, h, sz, rhs, ctx.theme.body_font)


def _render_companion(
    slide: Any,
    d: dict[str, Any],
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
    max_sz: float,
    sp: float,
) -> None:
    if "bullets" in d:
        bullets_list(
            slide,
            d["bullets"],
            x,
            y,
            w,
            h,
            ctx,
            max_sz=max_sz,
            space=sp,
            lead=str(d.get("lead", "")),
        )
    elif "text" in d:
        text_blocks(slide, d["text"], x, y, w, h, ctx, max_sz=max_sz)


def _render_combo(
    slide: Any,
    d: dict[str, Any],
    base: Path,
    x: float,
    y: float,
    w: float,
    h: float,
    ctx: SlideContext,
) -> None:
    if "image" in d:
        img_w = w - COMBO_IMAGE_COMPANION_W - 0.30
        single_image(slide, d["image"], base, x, y, img_w, h, ctx)
        _render_companion(
            slide,
            d,
            x + img_w + 0.30,
            y,
            COMBO_IMAGE_COMPANION_W,
            h,
            ctx,
            max_sz=15.5,
            sp=12.0,
        )
    elif "code" in d:
        cw = COMBO_CODE_W
        code(slide, d["code"], x, y, cw, h, ctx)
        _render_companion(
            slide,
            d,
            x + cw + COMBO_CODE_GAP,
            y,
            COMBO_CODE_COMPANION_W,
            h,
            ctx,
            max_sz=15.0,
            sp=12.0,
        )
    elif "stats" in d:
        sh = stats_band_h(d["stats"], w, h, ctx)
        stats(slide, d["stats"], x, y, w, sh, ctx)
        _render_companion(
            slide, d, x, y + sh + 0.34, w, max(0.80, h - sh - 0.34), ctx, max_sz=15.0, sp=10.0
        )
    elif "table" in d:
        th = table_band_h(d["table"], w, h * 0.58)
        table(slide, d["table"], x, y, w, th, ctx)
        _render_companion(
            slide, d, x, y + th + 0.24, w, max(0.80, h - th - 0.24), ctx, max_sz=14.5, sp=9.0
        )


def _render_callout_slide(
    prs: Any,
    d: dict[str, Any],
    slide_num: int,
    kicker: str,
    deck_title: str,
    ctx: SlideContext,
) -> Any:
    pal, theme = ctx.pal, ctx.theme
    callout = d["callout"]
    s = new_slide(prs, pal.bg)
    if ctx.is_accent:
        hairline(s, 0.0, 0.0, W, 0.06, pal.accent)
    add_left_tint_panel(s, CALLOUT_PANEL_W, H, pal.tint, pal.border)
    val = str(callout.get("value", ""))
    v_sz = fit_single_line(
        val, CALLOUT_PANEL_W - 1.20, 72.0, 32.0, bold=True, serif=theme.heading_serif
    )
    textbox(
        s,
        0.65,
        2.30,
        CALLOUT_PANEL_W - 1.20,
        1.50,
        val,
        style=TextStyle(
            size=v_sz,
            color=pal.accent_dark,
            bold=True,
            font=theme.heading_font,
            anchor=MID_ANCHOR,
            rich=False,
        ),
    )
    if label := str(callout.get("label", "")):
        textbox(
            s,
            0.65,
            3.85,
            CALLOUT_PANEL_W - 1.20,
            1.10,
            label,
            style=TextStyle(
                size=16.5,
                color=pal.text,
                font=theme.body_font,
                line_spacing=1.32,
                rich=True,
                bold_color=pal.ink,
                code_color=pal.accent_dark,
            ),
        )
    rx = CALLOUT_RIGHT_X
    rw = CALLOUT_CONTENT_W
    y = 0.72
    if kicker:
        add_kicker(s, rx, y, rw, kicker, pal.accent_dark, theme.body_font)
        y += 0.30
    title = str(d.get("title", ""))
    t_sz, t_h, top_y = callout_header_metrics(kicker, title, ctx)
    if title:
        textbox(
            s,
            rx,
            y,
            rw,
            t_h + 0.08,
            title,
            style=TextStyle(
                size=t_sz, color=pal.ink, bold=True, font=theme.heading_font, rich=False
            ),
        )
    y = top_y
    body_bottom = add_footnote(s, d.get("footnote"), rx, rw, ctx)
    bh = max(1.0, body_bottom - y)
    if callout.get("bullets"):
        bullets_list(s, callout["bullets"], rx, y, rw, bh, ctx, max_sz=15.5, space=12.0)
    elif callout.get("text"):
        text_blocks(s, callout["text"], rx, y, rw, bh, ctx, max_sz=15.5)
    add_footer(s, slide_num, str(d.get("source", "")), deck_title, ctx)
    return s


RENDERERS: dict[
    str, Callable[[Any, dict[str, Any], Path, float, float, float, float, SlideContext], None]
] = {
    "bullets": lambda s, d, b, x, y, w, h, c: bullets_list(
        s, d["bullets"], x, y, w, h, c, max_sz=17.5, space=14.0, lead=str(d.get("lead", ""))
    ),
    "numbered": lambda s, d, b, x, y, w, h, c: render_indexed_rows(
        s, d["numbered"], x + 0.20, y, w - 0.40, h, c
    ),
    "statement": lambda s, d, b, x, y, w, h, c: statement(
        s, d["statement"], x + 0.35, y, w - 0.70, h, c
    ),
    "text": lambda s, d, b, x, y, w, h, c: text_blocks(s, d["text"], x + 0.20, y, w - 0.40, h, c),
    "stats": lambda s, d, b, x, y, w, h, c: stats(s, d["stats"], x, y, w, h, c),
    "bars": lambda s, d, b, x, y, w, h, c: bars(s, d["bars"], x, y, w, h, c),
    "compare": lambda s, d, b, x, y, w, h, c: compare(s, d["compare"], x, y, w, h, c),
    "flow": lambda s, d, b, x, y, w, h, c: flow(s, d["flow"], x, y, w, h, c),
    "grid": lambda s, d, b, x, y, w, h, c: grid(s, d["grid"], x, y, w, h, c),
    "table": lambda s, d, b, x, y, w, h, c: table(s, d["table"], x, y, w, h, c),
    "image": lambda s, d, b, x, y, w, h, c: single_image(s, d["image"], b, x, y, w, h, c),
    "images": lambda s, d, b, x, y, w, h, c: images(s, d["images"], b, x, y, w, h, c),
    "code": lambda s, d, b, x, y, w, h, c: code(s, d["code"], x, y, w, h, c),
}


def _add_content_slide(
    prs: Any,
    d: dict[str, Any],
    base: Path,
    slide_num: int,
    kicker: str,
    deck_title: str,
    ctx: SlideContext,
) -> Any:
    kind = d.get("type", "content")
    if kind in TAKEAWAY_TYPES:
        d_local = {**d, "title": d.get("title") or TITLES[kind]}
        s, rx, rw = add_split_takeaways_shell(prs, d_local, kicker, ctx)
        body_bottom = add_footnote(s, d.get("footnote"), rx, rw, ctx)
        bh = max(1.0, body_bottom - SPLIT_BODY_Y)
        if "numbered" in d:
            render_indexed_rows(s, d["numbered"], rx, SPLIT_BODY_Y, rw, bh, ctx)
        elif "bullets" in d:
            bullets_list(
                s,
                d["bullets"],
                rx,
                SPLIT_BODY_Y,
                rw,
                bh,
                ctx,
                max_sz=16.5,
                space=13.0,
                lead=str(d.get("lead", "")),
            )
        elif "text" in d:
            text_blocks(s, d["text"], rx, SPLIT_BODY_Y, rw, bh, ctx, max_sz=16.5)
        add_footer(s, slide_num, str(d.get("source", "")), deck_title, ctx)
        return s

    if "callout" in d and isinstance(d["callout"], dict):
        return _render_callout_slide(prs, d, slide_num, kicker, deck_title, ctx)

    s = new_slide(prs, ctx.pal.bg)
    top_y = add_content_header(s, kicker, str(d.get("title", "")), str(d.get("subtitle", "")), ctx)
    body_bottom = add_footnote(s, d.get("footnote"), LEFT, WIDTH, ctx)
    bh = max(1.0, body_bottom - top_y)
    has_companion = "bullets" in d or "text" in d
    if has_companion and any(k in d for k in ("image", "code", "stats", "table")):
        _render_combo(s, d, base, LEFT, top_y, WIDTH, bh, ctx)
    else:
        for key, fn in RENDERERS.items():
            if key in d:
                fn(s, d, base, LEFT, top_y, WIDTH, bh, ctx)
                break
    add_footer(s, slide_num, str(d.get("source", "")), deck_title, ctx)
    return s


def build_presentation(spec: dict[str, Any], base: Path) -> Any:
    """Build and return a python-pptx Presentation from `spec`."""
    prs = make_prs()
    theme = resolve_theme(spec)
    lang = str(spec.get("lang") or "en-US")
    deck_title = str(spec.get("title", ""))
    notes_enabled = spec.get("notes") is not False

    cover = add_title_slide(prs, spec, theme)
    if notes_enabled and isinstance(spec.get("notes"), str) and spec["notes"].strip():
        cover.notes_slide.notes_text_frame.text = spec["notes"]

    sections = [
        (str(d.get("title", "")), str(d.get("subtitle", "")))
        for d in spec.get("slides", [])
        if d.get("type") == "section"
    ]
    total_sections = len(sections)
    section_count = 0
    current_section = ""

    for slide_num, d in enumerate(spec.get("slides", []), 2):
        kind = d.get("type", "content")
        ctx = slide_ctx(theme, d.get("emphasis", "default"), lang=lang)
        if kind == "section":
            section_count += 1
            current_section = str(d.get("title", ""))
            s = add_section_slide(prs, d, section_count, total_sections, slide_num, theme, lang)
        elif kind == "agenda":
            s = add_agenda_slide(prs, d, sections, slide_num, deck_title, ctx)
        elif kind == "thanks":
            s = add_thanks_slide(prs, d, spec, theme, lang)
        else:
            kicker = resolve_kicker(d, kind, section_count, current_section)
            s = _add_content_slide(prs, d, base, slide_num, kicker, deck_title, ctx)
        if notes_enabled and isinstance(d.get("notes"), str) and d["notes"].strip():
            s.notes_slide.notes_text_frame.text = d["notes"]
    return prs


__all__ = ["build_presentation"]
