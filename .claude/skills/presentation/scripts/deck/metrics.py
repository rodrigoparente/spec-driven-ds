"""Pure-Python inline markdown tokenization, text width measurement, and auto-fit."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass

from .themes import Color

CODE_FONT = "Consolas"
INLINE_RE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")


@dataclass(frozen=True)
class ParaSpec:
    text: str
    size: float
    color: Color
    bold: bool = False
    font: str = "Calibri"
    serif: bool = False
    line_spacing: float = 1.25
    space_after: float = 0.0
    tracking: float | None = None
    rich: bool = True
    bold_color: Color | None = None
    code_color: Color | None = None
    bullet_color: Color | None = None
    indent_in: float = 0.0
    bullet_char: str = "•"
    bullet_level: int = 0


def code_font_size(size_pt: float) -> float:
    return max(9.0, size_pt - 1.5)


def tokenize_inline(value: str, rich: bool = True) -> list[tuple[str, bool, bool]]:
    """Split text into `(segment, is_bold, is_code)` tuples (single source of truth)."""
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
    # Wide East Asian / CJK glyphs roughly fill 1.0 em.
    if ord(ch) > 0x2E7F:
        return 1.0
    return 0.52


def measure_seg_in(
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


def measure_line_in(
    text: str,
    size_pt: float,
    bold: bool = False,
    serif: bool = False,
    mono: bool = False,
    tracking_pt: float = 0.0,
    rich: bool = True,
) -> float:
    total = 0.0
    for seg, is_b, is_c in tokenize_inline(text, rich=rich):
        seg_sz = code_font_size(size_pt) if is_c else size_pt
        total += measure_seg_in(
            seg,
            seg_sz,
            bold=bold or is_b,
            serif=serif and not is_c,
            mono=mono or is_c,
            tracking_pt=tracking_pt,
        )
    return total


def _styled_words(raw_line: str, rich: bool) -> list[list[tuple[str, bool, bool]]]:
    """Tokenize inline markdown FIRST, then split into styled words preserving spans."""
    words: list[list[tuple[str, bool, bool]]] = [[]]
    for seg, is_b, is_c in tokenize_inline(raw_line, rich=rich):
        pieces = seg.split(" ")
        for idx, piece in enumerate(pieces):
            if piece:
                words[-1].append((piece, is_b, is_c))
            if idx < len(pieces) - 1:
                words.append([])
    return [w for w in words if w]


def count_wrapped_lines(
    text: str,
    width_in: float,
    size_pt: float,
    bold: bool = False,
    serif: bool = False,
    mono: bool = False,
    tracking_pt: float = 0.0,
    rich: bool = True,
) -> int:
    """Estimate wrapped line count, keeping multi-word **bold** / `code` spans accurate."""
    if not text:
        return 1
    eff_w = max(0.20, width_in * 0.97)
    lines = 0
    space_w = measure_seg_in(" ", size_pt, bold, serif, mono, tracking_pt)
    for raw_line in text.split("\n"):
        if not raw_line.strip():
            lines += 1
            continue
        words = _styled_words(raw_line, rich=rich)
        if not words:
            lines += 1
            continue
        cur_w = 0.0
        lines += 1
        for idx, word_segs in enumerate(words):
            ww = sum(
                measure_seg_in(
                    seg,
                    code_font_size(size_pt) if is_c else size_pt,
                    bold=bold or is_b,
                    serif=serif and not is_c,
                    mono=mono or is_c,
                    tracking_pt=tracking_pt,
                )
                for seg, is_b, is_c in word_segs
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


def estimate_paras_h(paras: list[ParaSpec], width_in: float) -> float:
    total = 0.0
    for i, p in enumerate(paras):
        eff_w = max(0.25, width_in - p.indent_in)
        n_lines = count_wrapped_lines(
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
            total += paras[i - 1].space_after / 72.0
    return total


def fit_single_line(
    text: str,
    width_in: float,
    max_sz: float,
    min_sz: float,
    bold: bool = False,
    serif: bool = False,
    mono: bool = False,
) -> float:
    sz = max_sz
    while sz >= min_sz - 1e-6:
        if measure_line_in(text, sz, bold=bold, serif=serif, mono=mono) <= width_in * 0.96:
            return sz
        sz = round(sz - 0.5, 1)
    return min_sz


def fit_wrapped_size(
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
        n_lines = count_wrapped_lines(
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
    n_lines = count_wrapped_lines(
        text,
        width_in,
        min_sz,
        bold=bold,
        serif=serif,
        tracking_pt=tracking_pt,
        rich=rich,
    )
    return min_sz, n_lines, n_lines * (min_sz / 72.0) * line_spacing


def fit_block_scale(
    build_fn: Callable[[float], list[ParaSpec]],
    width_in: float,
    max_h_in: float,
    scales: tuple[float, ...] = (1.0, 0.95, 0.90, 0.85, 0.80, 0.75, 0.70),
) -> tuple[list[ParaSpec], float, bool]:
    last_paras: list[ParaSpec] = []
    last_h = 0.0
    for sc in scales:
        paras = build_fn(sc)
        est_h = estimate_paras_h(paras, width_in)
        last_paras, last_h = paras, est_h
        if est_h <= max_h_in * 0.98:
            return paras, est_h, True
    return last_paras, last_h, False
