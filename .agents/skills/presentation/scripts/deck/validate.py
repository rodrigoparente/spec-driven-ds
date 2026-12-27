"""Pure-Python deck JSON validator sharing geometry with renderers."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from .geometry import (
    ALLOWED_COMBOS,
    BODY_BOTTOM,
    CALLOUT_CONTENT_W,
    COMBO_CODE_COMPANION_W,
    COMBO_IMAGE_COMPANION_W,
    EVIDENCE_KEYS,
    GRID_TEXT_H_PAD,
    LIMITS,
    MIN_LIMITS,
    NUMBERED_W,
    SECTION_NUM_RE,
    SPLIT_BODY_Y,
    SPLIT_RIGHT_W,
    SPLIT_TITLE_W,
    STATEMENT_FIT_W,
    TAKEAWAY_EVIDENCE,
    TAKEAWAY_TYPES,
    TEXT_PLAIN_W,
    VALID_TYPES,
    WIDTH,
    callout_header_metrics,
    code_lines,
    code_usable_width,
    compare_geom,
    content_header_metrics,
    fit_bullet_list_paras,
    fit_compare_col_paras,
    fit_indexed_rows,
    fit_labeled_text_layout,
    fit_statement_paras,
    fit_table_layout,
    fit_text_blocks_paras,
    fit_title_and_text_paras,
    footnote_layout,
    grid_geom,
    image_parts,
    measure_compare_header_h,
    normalize_footnotes,
    normalize_text_blocks,
    resolve_image,
    resolve_kicker,
    statement_parts,
    stats_band_h,
    table_band_h,
    table_col_widths,
)
from .metrics import fit_wrapped_size, measure_line_in
from .themes import (
    CODE_TONES,
    HEX_RE,
    VALID_EMPHASIS,
    VALID_THEMES,
    SlideContext,
    Theme,
    resolve_theme,
    slide_ctx,
)


def _check_image_paths(name: str, d: dict[str, Any], base: Path, out: list[str]) -> None:
    items: list[tuple[str, str]] = []
    if "image" in d:
        items.append(image_parts(d["image"]))
    for it in d.get("images", []):
        items.append(image_parts(it))
    for rel, _ in items:
        if not rel:
            out.append(f"WARNING {name}: image entry is missing 'path'")
            continue
        resolved = resolve_image(base, rel)
        if resolved is None or not resolved.is_file():
            out.append(f"WARNING {name}: missing image {rel}")


def _check_code(name: str, d: dict[str, Any], out: list[str]) -> None:
    raw = d["code"]
    blocks = raw if isinstance(raw, list) else [raw]
    has_side = "bullets" in d or "text" in d
    if isinstance(raw, list) and not (1 <= len(raw) <= 2):
        out.append(f"WARNING {name}: code supports 1 or 2 blocks")
    if has_side and len(blocks) > 1:
        side_name = "text" if "text" in d else "bullets"
        out.append(f"WARNING {name}: combine {side_name} with a single code block only")
    usable_w = code_usable_width(has_side, len(blocks))
    for b_idx, block in enumerate(blocks, 1):
        if not isinstance(block, dict):
            out.append(f"WARNING {name}: code block {b_idx} must be an object")
            continue
        lines = code_lines(block)
        if len(lines) > 14:
            out.append(f"WARNING {name}: code block {b_idx} has more than 14 lines")
        if (tone := block.get("tone")) and tone not in CODE_TONES:
            out.append(f"WARNING {name}: unknown code tone {tone!r}")
        for l_idx, ln in enumerate(lines, int(block.get("start_line", 1))):
            if measure_line_in(ln, 8.5, mono=True, rich=False) > usable_w:
                out.append(
                    f"WARNING {name}: code block {b_idx} line {l_idx} ({len(ln)} chars) "
                    "exceeds container width and will wrap"
                )


def _check_required_fields(name: str, d: dict[str, Any], out: list[str]) -> None:
    if isinstance(callout := d.get("callout"), dict) and not str(callout.get("value", "")).strip():
        out.append(f"WARNING {name}: callout is missing required 'value'")
    for i, st in enumerate(d.get("stats", []), 1):
        if not isinstance(st, dict) or not str(st.get("value", "")).strip():
            out.append(f"WARNING {name}: stats[{i}] is missing required 'value'")
    for i, bar in enumerate(d.get("bars", []), 1):
        if not isinstance(bar, dict) or "label" not in bar or "value" not in bar:
            out.append(f"WARNING {name}: bars[{i}] requires 'label' and 'value'")
            continue
        try:
            if float(bar["value"]) < 0:
                out.append(f"WARNING {name}: negative bar value (bars plot magnitudes only)")
        except (TypeError, ValueError):
            out.append(f"WARNING {name}: bars[{i}] has non-numeric 'value': {bar['value']!r}")
    for i, col in enumerate(d.get("compare", []), 1):
        if not isinstance(col, dict) or not str(col.get("title", "")).strip():
            out.append(f"WARNING {name}: compare[{i}] is missing required 'title'")
    for i, card in enumerate(d.get("grid", []), 1):
        if not isinstance(card, dict) or not str(card.get("title", "")).strip():
            out.append(f"WARNING {name}: grid[{i}] is missing required 'title'")


def _check_grid_and_table_overflow(
    name: str, d: dict[str, Any], ctx: SlideContext, body_h: float, out: list[str]
) -> None:
    if "grid" in d and len(d["grid"]) in {2, 3, 4, 6}:
        cards = d["grid"]
        cols, rows, _, _, cw, ch = grid_geom(len(cards), WIDTH, body_h)
        for idx, card in enumerate(cards, 1):
            if not isinstance(card, dict) or "title" not in card:
                continue
            _, ok = fit_title_and_text_paras(
                str(card["title"]),
                str(card.get("text", "")),
                cw - 0.08,
                ch - GRID_TEXT_H_PAD,
                ctx,
                16.5 if cols <= 2 else 15.0,
                14.0 if (rows == 1 or cols <= 2) else 12.5,
                tag=str(card.get("tag", "")),
            )
            if not ok:
                out.append(f"WARNING {name}: grid card {idx} text overflows card height")
    if "table" in d and d["table"]:
        rows = d["table"]
        cols = max((len(r) for r in rows), default=0)
        if 0 < cols <= 6:
            cw = table_col_widths(rows, cols, WIDTH)
            tbl_avail = body_h * 0.58 if ("bullets" in d or "text" in d) else body_h
            _, _, _, ok = fit_table_layout(rows, cw, tbl_avail)
            if not ok:
                out.append(f"WARNING {name}: table rows overflow available height")


def _check_column_overflow(
    name: str, d: dict[str, Any], ctx: SlideContext, body_h: float, out: list[str]
) -> None:
    if cols := d.get("compare", []):
        _, cw, base_sz, space = compare_geom(len(cols), WIDTH)
        for idx, col in enumerate(cols, 1):
            if not isinstance(col, dict):
                continue
            pad = 0.06
            hdr_off, _, _ = measure_compare_header_h(col, cw - 2 * pad, ctx.theme.heading_serif)
            avail_h = max(0.50, body_h - hdr_off)
            _, ok = fit_compare_col_paras(col, cw - 2 * pad, avail_h, ctx, base_sz, space)
            if not ok:
                kind = "text" if col.get("text") else "bullets"
                out.append(
                    f"WARNING {name}: compare column {idx} {kind} overflows available height"
                )
    if steps := d.get("flow", []):
        n = len(steps)
        gap = 0.36 if n <= 4 else 0.26
        sw = (WIDTH - gap * (n - 1)) / n
        has_phase = any(st.get("phase") for st in steps if isinstance(st, dict))
        avail_h = max(0.80, body_h - (1.14 if has_phase else 0.86))
        for idx, st in enumerate(steps, 1):
            if not isinstance(st, dict):
                continue
            _, ok = fit_title_and_text_paras(
                str(st.get("title") or st.get("label", "")),
                str(st.get("text", "")),
                sw - 0.08,
                avail_h,
                ctx,
                16.5 if n <= 4 else 14.5,
                14.0 if n <= 4 else 12.5,
            )
            if not ok:
                out.append(f"WARNING {name}: flow step {idx} text overflows available height")


def _companion_geom(
    d: dict[str, Any], ctx: SlideContext, body_h: float
) -> tuple[float, float, float, float]:
    if "image" in d:
        return COMBO_IMAGE_COMPANION_W, body_h, 15.5, 12.0
    if "code" in d:
        return COMBO_CODE_COMPANION_W, body_h, 15.0, 12.0
    if "stats" in d:
        s_h = stats_band_h(d["stats"], WIDTH, body_h, ctx)
        return WIDTH, max(0.80, body_h - s_h - 0.34), 15.0, 10.0
    if "table" in d and d["table"]:
        tbl_h = table_band_h(d["table"], WIDTH, body_h * 0.58)
        return WIDTH, max(0.80, body_h - tbl_h - 0.24), 14.5, 9.0
    if d.get("type", "content") in TAKEAWAY_TYPES:
        return SPLIT_RIGHT_W, body_h, 16.5, 13.0
    return WIDTH, body_h, 17.5, 14.0


def _check_text_fit(
    raw: Any, w: float, h: float, ctx: SlideContext, max_sz: float | None = None
) -> bool:
    blocks = normalize_text_blocks(raw)
    if not blocks:
        return True
    if any(t for t, _ in blocks):
        t_base = (max_sz + 1.0) if max_sz is not None else 17.0
        b_base = max_sz if max_sz is not None else 15.0
        _, _, _, ok = fit_labeled_text_layout(
            blocks, w, h, ctx, title_base=t_base, body_base=b_base
        )
        return ok
    _, _, ok = fit_text_blocks_paras(blocks, w, h, ctx, base_sz=max_sz)
    return ok


def _check_text_and_callout_overflow(
    name: str,
    d: dict[str, Any],
    ctx: SlideContext,
    body_h: float,
    out: list[str],
) -> None:
    if isinstance(callout := d.get("callout"), dict):
        if (c_text := callout.get("text")) and not _check_text_fit(
            c_text, CALLOUT_CONTENT_W, body_h, ctx, max_sz=15.5
        ):
            out.append(f"WARNING {name}: callout text overflows available height")
        if c_bullets := callout.get("bullets", []):
            _, ok = fit_bullet_list_paras(
                c_bullets, CALLOUT_CONTENT_W, body_h, ctx, max_sz=15.5, space=12.0
            )
            if not ok:
                out.append(f"WARNING {name}: callout bullets overflow available height")
    if "text" in d:
        w, h, max_sz, _ = _companion_geom(d, ctx, body_h)
        is_plain = d.get("type", "content") not in TAKEAWAY_TYPES and not any(
            k in d for k in ("image", "code", "stats", "table")
        )
        t_w = TEXT_PLAIN_W if is_plain else w
        t_h = body_h if is_plain else h
        t_max = None if is_plain else max_sz
        if not _check_text_fit(d["text"], t_w, t_h, ctx, max_sz=t_max):
            out.append(f"WARNING {name}: text overflows available height")


def _check_evidence_overflow(
    name: str,
    d: dict[str, Any],
    ctx: SlideContext,
    body_h: float,
    out: list[str],
) -> None:
    if "statement" in d:
        _, _, ok = fit_statement_paras(d["statement"], STATEMENT_FIT_W, body_h, ctx)
        if not ok:
            out.append(f"WARNING {name}: statement text overflows available height")
    _check_text_and_callout_overflow(name, d, ctx, body_h, out)
    if "bullets" in d:
        w, h, max_sz, sp = _companion_geom(d, ctx, body_h)
        _, ok = fit_bullet_list_paras(
            d["bullets"], w, h, ctx, max_sz=max_sz, space=sp, lead=str(d.get("lead", ""))
        )
        if not ok:
            out.append(f"WARNING {name}: bullets overflow available height")
    if "numbered" in d:
        is_split = d.get("type", "content") in TAKEAWAY_TYPES
        max_w = SPLIT_RIGHT_W if is_split else NUMBERED_W
        _, _, _, ok = fit_indexed_rows(d["numbered"], max_w, body_h)
        if not ok:
            out.append(f"WARNING {name}: numbered items overflow available height")
    _check_grid_and_table_overflow(name, d, ctx, body_h, out)
    _check_column_overflow(name, d, ctx, body_h, out)


def _validate_text_blocks(name: str, raw: Any, out: list[str], label: str = "text") -> None:
    blocks = normalize_text_blocks(raw)
    if not blocks:
        out.append(f"WARNING {name}: {label} is empty")
    elif any(t for t, _ in blocks) and len(blocks) > 3:
        out.append(f"WARNING {name}: {label} has more than 3 labeled blocks")
    elif not any(t for t, _ in blocks) and len(blocks) > 4:
        out.append(f"WARNING {name}: {label} has more than 4 paragraphs")


def _check_callout_and_compare(name: str, d: dict[str, Any], out: list[str]) -> None:
    if isinstance(callout := d.get("callout"), dict):
        if "bullets" in callout and "text" in callout:
            out.append(f"WARNING {name}: callout should use either bullets or text, not both")
        if "text" in callout:
            _validate_text_blocks(name, callout["text"], out, label="callout text")
        if "bullets" in callout and not (2 <= len(callout["bullets"]) <= 5):
            out.append(f"WARNING {name}: callout bullets should have 2-5 items")
    for i, col in enumerate(d.get("compare", []), 1):
        if not isinstance(col, dict):
            continue
        if "bullets" in col and "text" in col:
            out.append(f"WARNING {name}: compare column {i} should use either bullets or text")
        if "text" in col:
            _validate_text_blocks(name, col["text"], out, label=f"compare column {i} text")
        if len(col.get("bullets", [])) > 5:
            out.append(f"WARNING {name}: compare column {i} has more than 5 bullets")


def _check_footnote(name: str, d: dict[str, Any], ctx: SlideContext, out: list[str]) -> float:
    raw = d.get("footnote")
    if raw is None:
        return 0.0
    is_str_list = isinstance(raw, list) and all(isinstance(it, str) for it in raw)
    if not isinstance(raw, str) and not is_str_list:
        out.append(f"WARNING {name}: footnote should be a string or list of strings")
    if not normalize_footnotes(raw):
        return 0.0
    slide_type = d.get("type", "content")
    if slide_type in {"agenda", "section", "thanks"}:
        out.append(f"WARNING {name}: footnote is not rendered on {slide_type} slides")
        return 0.0
    if slide_type in TAKEAWAY_TYPES:
        fn_w = SPLIT_RIGHT_W
    elif "callout" in d and isinstance(d["callout"], dict):
        fn_w = CALLOUT_CONTENT_W
    else:
        fn_w = WIDTH
    _, _, _, body_bottom, ok = footnote_layout(raw, fn_w, ctx)
    if not ok:
        out.append(f"WARNING {name}: footnote overflows available height (keep to 1-3 short lines)")
    return BODY_BOTTOM - body_bottom


def _check_slide_meta(
    name: str, d: dict[str, Any], theme: Theme, require_notes: bool, out: list[str]
) -> None:
    slide_type = d.get("type", "content")
    if slide_type not in VALID_TYPES:
        out.append(f"WARNING {name}: unknown slide type {slide_type!r}")
    emp_raw = d.get("emphasis")
    if emp_raw is not None and str(emp_raw).strip().lower() not in VALID_EMPHASIS:
        out.append(f"WARNING {name}: unknown emphasis {emp_raw!r}")
    if require_notes and not d.get("notes"):
        out.append(f"WARNING {name}: no presenter notes")
    title = str(d.get("title", ""))
    if len(title) > 80:
        out.append(f"WARNING {name}: title is long")
    is_split = slide_type in TAKEAWAY_TYPES
    is_callout = not is_split and "callout" in d and isinstance(d["callout"], dict)
    title_w = CALLOUT_CONTENT_W if is_callout else (SPLIT_TITLE_W if is_split else WIDTH)
    if slide_type in {"content", "agenda", *TAKEAWAY_TYPES} and title:
        max_lines = 3 if is_split else 2
        _, lines, _ = fit_wrapped_size(
            title,
            title_w,
            max_h=2.0 if is_split else 0.98,
            max_sz=28.0 if is_split else 26.0,
            min_sz=20.0 if is_split else 19.0,
            bold=True,
            serif=theme.heading_serif,
            max_lines=max_lines,
        )
        if lines > max_lines:
            out.append(
                f"WARNING {name}: title wraps to {lines} lines (keep to 1-{max_lines} lines)"
            )
    if len(d.get("bullets", [])) > 7:
        out.append(f"WARNING {name}: more than 7 bullets")


def _check_table_shape(name: str, d: dict[str, Any], out: list[str]) -> None:
    if not (tbl := d.get("table", [])):
        return
    if len({len(r) for r in tbl}) > 1:
        out.append(f"WARNING {name}: table rows have inconsistent column counts")
    if max((len(r) for r in tbl), default=0) > 6:
        out.append(f"WARNING {name}: table has more than 6 columns")


def _check_layout_limits(
    name: str,
    d: dict[str, Any],
    base: Path | None,
    ctx: SlideContext,
    body_h: float,
    out: list[str],
) -> None:
    slide_type = d.get("type", "content")
    if slide_type == "section" and SECTION_NUM_RE.match(str(d.get("title", "")).strip()):
        out.append(
            f"WARNING {name}: section title starts with a number "
            "(deck.py auto-numbers sections and agenda)"
        )
    for key, (limit, unit) in LIMITS.items():
        if len(d.get(key, [])) > limit:
            out.append(f"WARNING {name}: more than {limit} {unit}")
    for key, (min_n, unit) in MIN_LIMITS.items():
        if key in d and len(d[key]) < min_n:
            out.append(f"WARNING {name}: fewer than {min_n} {unit}")
    if "grid" in d and len(d["grid"]) not in {2, 3, 4, 6}:
        out.append(f"WARNING {name}: grid expects 2, 3, 4, or 6 cards")
    if "images" in d and len(d["images"]) != 2:
        out.append(f"WARNING {name}: images expects 2 figures (use image for 1)")
    if "code" in d:
        _check_code(name, d, out)
    if "statement" in d and not str(statement_parts(d["statement"])[0]).strip():
        out.append(f"WARNING {name}: statement text is empty")
    if "text" in d:
        _validate_text_blocks(name, d["text"], out)
    _check_callout_and_compare(name, d, out)
    _check_required_fields(name, d, out)
    _check_table_shape(name, d, out)
    _check_evidence_overflow(name, d, ctx, body_h, out)
    if base is not None:
        _check_image_paths(name, d, base, out)


def _check_slide_evidence(
    name: str, d: dict[str, Any], slide_type: str, has_sections: bool, out: list[str]
) -> None:
    if slide_type == "agenda" and not has_sections and not d.get("items"):
        out.append(f"WARNING {name}: agenda slide has no section slides or items to list")
    all_evidence = set(EVIDENCE_KEYS) | {"callout"}
    kinds = {k for k in all_evidence if k in d}
    if slide_type in TAKEAWAY_TYPES:
        if not kinds:
            out.append(f"WARNING {name}: {slide_type} slide has no evidence")
        elif len(kinds) > 1 or not kinds.issubset(TAKEAWAY_EVIDENCE):
            out.append(
                f"WARNING {name}: {slide_type} slide supports only one of bullets, numbered, "
                f"or text (got {sorted(kinds)})"
            )
    elif slide_type in {"agenda", "section", "thanks"}:
        if kinds:
            out.append(f"WARNING {name}: {slide_type} slide ignores evidence keys {sorted(kinds)}")
    elif slide_type == "content":
        if not kinds:
            out.append(f"WARNING {name}: {slide_type} slide has no evidence")
        elif len(kinds) > 1 and kinds not in ALLOWED_COMBOS:
            out.append(f"WARNING {name}: more than one kind of evidence {sorted(kinds)}")
        if "callout" in d and isinstance(d["callout"], dict) and str(d.get("subtitle", "")).strip():
            out.append(f"WARNING {name}: callout slide does not render subtitle")


def _slide_body_h(
    d: dict[str, Any], slide_type: str, kicker: str, ctx: SlideContext, fn_delta: float
) -> float:
    body_bottom = BODY_BOTTOM - fn_delta
    if slide_type in TAKEAWAY_TYPES:
        return max(1.0, body_bottom - SPLIT_BODY_Y)
    if "callout" in d and isinstance(d["callout"], dict):
        _, _, top_y = callout_header_metrics(kicker, str(d.get("title", "")), ctx)
        return max(1.0, body_bottom - top_y)
    _, _, _, _, top_y = content_header_metrics(
        kicker, str(d.get("title", "")), str(d.get("subtitle", "")), ctx
    )
    return max(1.0, body_bottom - top_y)


def check(spec: dict[str, Any], base: Path | None = None, *, emit: bool = False) -> list[str]:
    """Validate a deck spec and return all warning messages (optionally printing to stderr)."""
    out: list[str] = []
    raw_theme = spec.get("theme")
    if raw_theme and str(raw_theme).strip().lower() not in VALID_THEMES:
        out.append(f"WARNING deck: unknown theme {raw_theme!r}")
    if (acc := spec.get("accent")) and (not isinstance(acc, str) or not HEX_RE.match(acc.strip())):
        out.append(f"WARNING deck: invalid accent hex {acc!r}")
    require_notes = spec.get("notes") is not False
    if require_notes and not spec.get("notes"):
        out.append("WARNING slide 1 (title): no presenter notes")
    if len(str(spec.get("title", ""))) > 95:
        out.append("WARNING slide 1 (title): cover title is very long (> 95 chars)")

    theme = resolve_theme(spec)
    slides = spec.get("slides", [])
    has_sections = any(d.get("type") == "section" for d in slides)
    section_count = 0
    current_section = ""

    for n, d in enumerate(slides, 2):
        slide_type = d.get("type", "content")
        if slide_type == "section":
            section_count += 1
            current_section = str(d.get("title", ""))
        name = f"slide {n} ({d.get('title') or slide_type})"
        _check_slide_meta(name, d, theme, require_notes, out)
        _check_slide_evidence(name, d, slide_type, has_sections, out)
        ctx = slide_ctx(theme, d.get("emphasis", "default"))
        fn_delta = _check_footnote(name, d, ctx, out)
        kicker = resolve_kicker(d, slide_type, section_count, current_section)
        body_h = _slide_body_h(d, slide_type, kicker, ctx, fn_delta)
        _check_layout_limits(name, d, base, ctx, body_h, out)

    if emit:
        for msg in out:
            print(msg, file=sys.stderr)
    return out
