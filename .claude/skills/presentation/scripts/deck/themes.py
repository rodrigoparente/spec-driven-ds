"""Pure-Python theme definitions, color helpers, and slide emphasis context."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

Color = tuple[int, int, int]

HEX_RE = re.compile(r"^#?[0-9A-Fa-f]{6}$")
VALID_THEMES = frozenset({"paper", "swiss", "forest"})
VALID_EMPHASIS = frozenset({"default", "soft", "accent"})


def hex_to_color(hex_str: str) -> Color:
    clean = hex_str.lstrip("#")
    return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))


def blend_color(c1: Color, c2: Color, t: float) -> Color:
    r = int(round(c1[0] * (1.0 - t) + c2[0] * t))
    g = int(round(c1[1] * (1.0 - t) + c2[1] * t))
    b = int(round(c1[2] * (1.0 - t) + c2[2] * t))
    return (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))


@dataclass(frozen=True)
class Palette:
    bg: Color
    tint: Color
    soft_bg: Color
    ink: Color
    text: Color
    muted: Color
    subtle: Color
    border: Color
    border_strong: Color
    accent: Color
    accent_dark: Color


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
    lang: str = "en-US"


WHITE: Color = (255, 255, 255)
BLACK: Color = (0, 0, 0)

CODE_BG: Color = hex_to_color("0F172A")
CODE_BORDER: Color = hex_to_color("334155")
CODE_FG: Color = hex_to_color("E2E8F0")
CODE_NUM: Color = hex_to_color("64748B")
CODE_TONES: dict[str, tuple[Color, Color, Color]] = {
    "info": (hex_to_color("60A5FA"), hex_to_color("172554"), hex_to_color("93C5FD")),
    "bug": (hex_to_color("FB7185"), hex_to_color("4C0519"), hex_to_color("FDA4AF")),
    "fix": (hex_to_color("34D399"), hex_to_color("064E3B"), hex_to_color("6EE7B7")),
}


def _pal(**kw: str) -> Palette:
    return Palette(**{k: hex_to_color(v) for k, v in kw.items()})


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
        ),
    ),
}


def apply_accent_override(pal: Palette, accent_hex: str) -> Palette:
    base = hex_to_color(accent_hex)
    return replace(
        pal,
        soft_bg=blend_color(pal.bg, base, 0.08),
        accent=base,
        accent_dark=blend_color(base, BLACK, 0.22),
    )


def normalize_emphasis(raw: Any) -> str:
    val = str(raw or "default").strip().lower()
    return val if val in VALID_EMPHASIS else "default"


def resolve_theme(spec: dict[str, Any]) -> Theme:
    raw = str(spec.get("theme") or "paper").strip().lower()
    theme = THEMES.get(raw, THEMES["paper"])
    accent = spec.get("accent")
    if isinstance(accent, str) and HEX_RE.match(accent.strip()):
        return replace(theme, palette=apply_accent_override(theme.palette, accent.strip()))
    return theme


def slide_ctx(theme: Theme, emphasis: Any = "default", lang: str = "en-US") -> SlideContext:
    emp = normalize_emphasis(emphasis)
    base = theme.palette
    if emp == "soft":
        pal = replace(base, bg=base.tint, tint=blend_color(base.tint, base.ink, 0.04))
        return SlideContext(theme=theme, pal=pal, lang=lang)
    if emp == "accent":
        pal = replace(base, bg=base.soft_bg, tint=blend_color(base.soft_bg, base.accent, 0.06))
        return SlideContext(theme=theme, pal=pal, is_accent=True, lang=lang)
    return SlideContext(theme=theme, pal=base, lang=lang)
