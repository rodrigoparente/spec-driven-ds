"""Title, section divider, agenda, and thanks slide chrome builders."""

from __future__ import annotations

from typing import Any

from .geometry import (
    LEFT,
    SPLIT_PANEL_W,
    SPLIT_RIGHT_W,
    SPLIT_RIGHT_X,
    SPLIT_TITLE_W,
    TITLES,
    WIDTH,
    H,
    W,
)
from .metrics import count_wrapped_lines, fit_wrapped_size
from .ooxml import (
    TextStyle,
    add_content_header,
    add_footer,
    add_kicker,
    add_left_tint_panel,
    add_subtitle,
    format_meta,
    hairline,
    new_slide,
    textbox,
)
from .themes import SlideContext, Theme, slide_ctx


def _render_cover_core(
    slide: Any,
    x: float,
    w: float,
    y_title: float,
    spec: dict[str, Any],
    ctx: SlideContext,
    show_meta: bool = True,
) -> None:
    theme, pal = ctx.theme, ctx.pal
    kicker = str(spec.get("kicker", "")).strip()
    if kicker:
        add_kicker(slide, x, y_title - 0.42, w, kicker, pal.accent, theme.body_font, size=10.5)
    title = str(spec.get("title", ""))
    t_sz, _, t_h = fit_wrapped_size(
        title,
        w,
        max_h=2.40,
        max_sz=44.0,
        min_sz=26.0,
        bold=True,
        serif=theme.heading_serif,
        line_spacing=1.08,
        rich=False,
        max_lines=3,
    )
    textbox(
        slide,
        x,
        y_title,
        w,
        t_h + 0.10,
        title,
        style=TextStyle(
            size=t_sz,
            color=pal.ink,
            bold=True,
            font=theme.heading_font,
            line_spacing=1.08,
            rich=False,
        ),
    )
    cur_y = y_title + t_h + 0.24
    sub = str(spec.get("subtitle", "")).strip()
    if sub:
        sub_h = add_subtitle(
            slide, x, cur_y, min(w, 8.6), max_h=1.10, text=sub, ctx=ctx, max_sz=18.0, min_sz=13.0
        )
        cur_y += sub_h + 0.28
    hairline(slide, x, cur_y, 1.30, 0.045, pal.accent)
    meta = format_meta(spec) if show_meta else ""
    if meta:
        textbox(
            slide,
            x,
            6.32,
            w,
            0.35,
            meta,
            style=TextStyle(
                size=12.0,
                color=pal.muted,
                font=theme.body_font,
                rich=True,
                bold_color=pal.ink,
                code_color=pal.accent_dark,
            ),
        )


def add_title_slide(prs: Any, spec: dict[str, Any], theme: Theme) -> Any:
    ctx = slide_ctx(theme, "default", lang=str(spec.get("lang") or "en-US"))
    pal = ctx.pal
    s = new_slide(prs, pal.bg)
    style = theme.cover_style
    if style == "split_band":
        add_left_tint_panel(s, 3.65, H, pal.tint, pal.border)
        meta = format_meta(spec)
        if meta:
            textbox(
                s,
                0.55,
                5.75,
                2.55,
                0.95,
                meta,
                style=TextStyle(
                    size=11.5,
                    color=pal.muted,
                    font=theme.body_font,
                    line_spacing=1.45,
                    rich=True,
                    bold_color=pal.ink,
                    code_color=pal.accent_dark,
                ),
            )
        _render_cover_core(s, 4.30, W - 4.30 - 0.85, 2.05, spec, ctx, show_meta=False)
    elif style == "swiss_top":
        hairline(s, 0.0, 0.0, W, 0.14, pal.accent)
        _render_cover_core(s, LEFT, WIDTH, 2.10, spec, ctx)
    else:
        hairline(s, 0.0, 0.0, 0.20, H, pal.accent)
        _render_cover_core(s, 1.05, W - 1.95, 2.05, spec, ctx)
    return s


def _render_section_ticks(
    slide: Any, x: float, y: float, idx: int, total: int, ctx: SlideContext
) -> None:
    if total <= 1:
        return
    for i in range(1, total + 1):
        color = ctx.pal.accent if i == idx else ctx.pal.border_strong
        w = 0.42 if i == idx else 0.18
        hairline(slide, x, y, w, 0.045, color)
        x += w + 0.10


def _render_section_two_col(
    slide: Any,
    d: dict[str, Any],
    idx: int,
    total: int,
    ctx: SlideContext,
    left_x: float = 0.85,
    div_x: float = 3.55,
    right_x: float = 4.10,
    right_w: float = 8.35,
) -> None:
    theme, pal = ctx.theme, ctx.pal
    num_txt = f"{idx:02d}"
    textbox(
        slide,
        left_x,
        2.35,
        2.40,
        1.20,
        num_txt,
        style=TextStyle(
            size=68.0,
            color=pal.accent,
            bold=True,
            font=theme.heading_font,
            line_spacing=1.0,
            rich=False,
        ),
    )
    kicker = str(d.get("kicker") or "SECTION")
    add_kicker(slide, left_x, 3.65, 2.40, kicker, pal.muted, theme.body_font, size=10.5)
    _render_section_ticks(slide, left_x, 4.08, idx, total, ctx)
    hairline(slide, div_x, 2.15, 0.015, 2.95, pal.border_strong)

    title = str(d.get("title", ""))
    t_sz, _, t_h = fit_wrapped_size(
        title,
        right_w,
        max_h=2.0,
        max_sz=38.0,
        min_sz=24.0,
        bold=True,
        serif=theme.heading_serif,
        line_spacing=1.10,
        rich=False,
        max_lines=3,
    )
    textbox(
        slide,
        right_x,
        2.45,
        right_w,
        t_h + 0.08,
        title,
        style=TextStyle(
            size=t_sz,
            color=pal.ink,
            bold=True,
            font=theme.heading_font,
            line_spacing=1.10,
            rich=False,
        ),
    )
    sub = str(d.get("subtitle", "")).strip()
    if sub:
        add_subtitle(
            slide,
            right_x,
            2.45 + t_h + 0.24,
            min(right_w, 7.6),
            max_h=1.20,
            text=sub,
            ctx=ctx,
            max_sz=16.5,
            min_sz=12.5,
            line_spacing=1.35,
        )


def add_section_slide(
    prs: Any, d: dict[str, Any], idx: int, total: int, slide_num: int, theme: Theme, lang: str
) -> Any:
    emp = str(
        d.get("emphasis") or ("soft" if theme.section_style == "editorial_tint" else "default")
    )
    ctx = slide_ctx(theme, emp, lang=lang)
    pal = ctx.pal
    s = new_slide(prs, pal.bg)

    if theme.section_style == "swiss_watermark":
        hairline(s, 0.0, 0.0, W, 0.10, pal.accent)
        textbox(
            s,
            W - 4.2,
            1.4,
            3.6,
            3.8,
            f"{idx:02d}",
            style=TextStyle(
                size=160.0,
                color=pal.tint,
                bold=True,
                font=theme.heading_font,
                align=0,
                line_spacing=1.0,
                rich=False,
            ),
        )
        kicker = str(d.get("kicker") or "SECTION")
        add_kicker(s, LEFT, 2.30, 6.0, kicker, pal.accent, theme.body_font, size=10.5)
        title = str(d.get("title", ""))
        t_sz, _, t_h = fit_wrapped_size(
            title,
            8.2,
            max_h=2.0,
            max_sz=38.0,
            min_sz=24.0,
            bold=True,
            serif=theme.heading_serif,
            line_spacing=1.10,
            rich=False,
        )
        textbox(
            s,
            LEFT,
            2.65,
            8.2,
            t_h + 0.10,
            title,
            style=TextStyle(
                size=t_sz,
                color=pal.ink,
                bold=True,
                font=theme.heading_font,
                line_spacing=1.10,
                rich=False,
            ),
        )
        if sub := str(d.get("subtitle", "")).strip():
            add_subtitle(
                s,
                LEFT,
                2.65 + t_h + 0.24,
                7.6,
                max_h=1.20,
                text=sub,
                ctx=ctx,
                max_sz=16.5,
                min_sz=12.5,
                line_spacing=1.35,
            )
        _render_section_ticks(s, LEFT, 5.40, idx, total, ctx)
    else:
        if theme.section_style == "soft_band":
            add_left_tint_panel(s, 3.65, H, pal.tint, pal.border)
        if ctx.is_accent:
            hairline(s, 0.0, 0.0, W, 0.06, pal.accent)
        _render_section_two_col(s, d, idx, total, ctx)

    add_footer(s, slide_num, "", "", ctx, show_line=False)
    return s


def add_thanks_slide(
    prs: Any, d: dict[str, Any], spec: dict[str, Any], theme: Theme, lang: str
) -> Any:
    raw_emp = str(d.get("emphasis") or "default").strip().lower()
    ctx = slide_ctx(theme, raw_emp, lang=lang)
    pal = ctx.pal
    s = new_slide(prs, pal.bg)

    is_split = theme.cover_style == "split_band"
    if ctx.is_accent:
        hairline(s, 0.0, 0.0, W, 0.06, pal.accent)
    if is_split:
        add_left_tint_panel(s, 3.65, H, pal.tint, pal.border)
        x, w = 4.30, W - 4.30 - 0.85
    elif theme.cover_style == "swiss_top":
        hairline(s, 0.0, 0.0, W, 0.12, pal.accent)
        x, w = LEFT, WIDTH
    else:
        hairline(s, 0.0, 0.0, 0.20, H, pal.accent)
        x, w = 1.05, W - 1.95

    y = 2.45
    if kicker := str(d.get("kicker", "")).strip():
        add_kicker(s, x, y - 0.42, w, kicker, pal.accent, theme.body_font, size=10.5)
    title = str(d.get("title") or TITLES["thanks"])
    t_sz, _, t_h = fit_wrapped_size(
        title,
        w,
        max_h=1.60,
        max_sz=46.0,
        min_sz=28.0,
        bold=True,
        serif=theme.heading_serif,
        line_spacing=1.08,
        rich=False,
    )
    textbox(
        s,
        x,
        y,
        w,
        t_h + 0.08,
        title,
        style=TextStyle(
            size=t_sz,
            color=pal.ink,
            bold=True,
            font=theme.heading_font,
            line_spacing=1.08,
            rich=False,
        ),
    )
    cur_y = y + t_h + 0.20
    if sub := str(d.get("subtitle", "")).strip():
        sub_h = add_subtitle(
            s, x, cur_y, min(w, 7.6), max_h=1.0, text=sub, ctx=ctx, max_sz=17.0, min_sz=12.5
        )
        cur_y += sub_h + 0.24
    hairline(s, x, cur_y, 1.30, 0.045, pal.accent)
    contact = str(d.get("contact") or format_meta(spec)).strip()
    if contact:
        textbox(
            s,
            x,
            6.15,
            w,
            0.40,
            contact,
            style=TextStyle(
                size=12.5,
                color=pal.muted,
                font=theme.body_font,
                rich=True,
                bold_color=pal.ink,
                code_color=pal.accent_dark,
            ),
        )
    return s


def add_agenda_slide(
    prs: Any,
    d: dict[str, Any],
    sections: list[tuple[str, str]],
    slide_num: int,
    deck_title: str,
    ctx: SlideContext,
) -> Any:
    s = new_slide(prs, ctx.pal.bg)
    top_y = add_content_header(
        s,
        str(d.get("kicker") or ""),
        str(d.get("title") or TITLES["agenda"]),
        str(d.get("subtitle") or ""),
        ctx,
    )
    raw_items = d.get("items")
    if raw_items:
        entries = [
            (str(it.get("title", "")), str(it.get("subtitle", "")))
            if isinstance(it, dict)
            else (str(it), "")
            for it in raw_items
        ]
    else:
        entries = sections

    n = max(1, len(entries))
    compact = n >= 5
    avail_h = 6.50 - top_y
    row_h = min(0.95 if not compact else 0.72, avail_h / n)
    cur_y = top_y + 0.08
    pal, theme = ctx.pal, ctx.theme

    for i, (title, sub) in enumerate(entries, 1):
        textbox(
            s,
            LEFT,
            cur_y + 0.04,
            0.70,
            0.40,
            f"{i:02d}",
            style=TextStyle(
                size=18.0 if compact else 22.0,
                color=pal.accent,
                bold=True,
                font=theme.heading_font,
                rich=False,
            ),
        )
        title_w = 5.00 if (compact and sub) else (WIDTH - 0.90)
        textbox(
            s,
            LEFT + 0.85,
            cur_y + 0.06,
            title_w,
            0.42,
            title,
            style=TextStyle(
                size=15.5 if compact else 18.0,
                color=pal.ink,
                bold=True,
                font=theme.heading_font,
                rich=False,
            ),
        )
        if sub:
            sx = LEFT + 0.85 + (5.20 if compact else 0.0)
            sy = cur_y + (0.08 if compact else 0.42)
            sw = (WIDTH - 0.85 - 5.20) if compact else (WIDTH - 0.90)
            sub_lines = count_wrapped_lines(sub, sw, 12.5, rich=True)
            textbox(
                s,
                sx,
                sy,
                sw,
                max(0.28, sub_lines * 0.24),
                sub,
                style=TextStyle(
                    size=12.5,
                    color=pal.muted,
                    font=theme.body_font,
                    line_spacing=1.22,
                    rich=True,
                    bold_color=pal.ink,
                    code_color=pal.accent_dark,
                ),
            )
        if i < n:
            hairline(s, LEFT + 0.85, cur_y + row_h - 0.06, WIDTH - 0.85, 0.010, pal.border)
        cur_y += row_h

    add_footer(s, slide_num, str(d.get("source", "")), deck_title, ctx)
    return s


def add_split_takeaways_shell(
    prs: Any, d: dict[str, Any], kicker: str, ctx: SlideContext
) -> tuple[Any, float, float]:
    """Create a split summary/tldr/conclusion slide with left title panel and return `(slide, rx, rw)`."""
    pal, theme = ctx.pal, ctx.theme
    s = new_slide(prs, pal.bg)
    if ctx.is_accent:
        hairline(s, 0.0, 0.0, W, 0.06, pal.accent)
    add_left_tint_panel(s, SPLIT_PANEL_W, H, pal.tint, pal.border)
    lx = LEFT
    if kicker:
        add_kicker(s, lx, 1.85, SPLIT_TITLE_W, kicker, pal.accent_dark, theme.body_font)
    title = str(d.get("title", ""))
    t_sz, _, t_h = fit_wrapped_size(
        title,
        SPLIT_TITLE_W,
        max_h=2.0,
        max_sz=28.0,
        min_sz=20.0,
        bold=True,
        serif=theme.heading_serif,
        line_spacing=1.12,
        rich=False,
        max_lines=3,
    )
    textbox(
        s,
        lx,
        2.20,
        SPLIT_TITLE_W,
        t_h + 0.08,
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
    if sub := str(d.get("subtitle", "")).strip():
        add_subtitle(
            s,
            lx,
            2.20 + t_h + 0.20,
            SPLIT_TITLE_W,
            max_h=1.50,
            text=sub,
            ctx=ctx,
            max_sz=13.5,
            min_sz=11.0,
            line_spacing=1.32,
        )
    return s, SPLIT_RIGHT_X, SPLIT_RIGHT_W
