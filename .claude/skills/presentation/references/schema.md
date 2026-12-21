# Deck JSON schema reference

See `assets/example.json` for a working example deck demonstrating most slide types (it omits `image`/`images`, `tldr`, `accent`, `emphasis: "soft"`, `kicker`, `agenda.items`, `thanks.contact`, and list-form `footnote`).

## Structure & conventions
- **Deck order:** Cover (always generated from top-level keys) → `[summary|tldr]` → `[agenda]` → (`[section]` → content slides) × N → `[conclusion]` → `[thanks]`.
  - `"title"` is **not** a valid `slides[].type` — omit it from `slides`. Missing `type` defaults to `"content"`.
- **Section titles:** Do not prefix section titles with numbers (`1.`, `01`, `Section 1:`)—`deck.py` auto-numbers section dividers and the agenda.
- **Localization:** Override `title` (and `kicker`, where shown) on `summary`, `tldr`, `agenda`, `section`, `conclusion`, `thanks`, and cover. Override `code.badge` to localize `BUG`/`FIX`/`INFO` badges. Set top-level `lang?` (default `"en-US"`) for slide-number field language.

## Fields (`?` = optional)
- **Top-level:** `title`, `subtitle?`, `author?`, `date?`, `kicker?`, `theme?` (`"paper"` Georgia+Calibri default | `"swiss"` Arial | `"forest"` Georgia+Arial), `accent?` (`"#RRGGBB"`), `notes?` (cover notes string, or `false` to disable notes deck-wide — skips writing per-slide notes too), `lang?`, `slides`.
- **Inline formatting:** `**bold**` and `` `code` `` work inside `bullets`, `numbered`, `lead`, `text`, `statement`, `callout.label`, `stats[].label`, `compare` body, `flow[].text`, `grid[].text`, `table` body cells, `subtitle`, `caption`, `footnote`, and cover metadata (`author`/`date`/`contact`). Titles and table headers are rendered plain.
- **Slide header & emphasis:** `kicker?`, `subtitle?`, `emphasis?`: `"default"` | `"soft"` | `"accent"` (case-insensitive).
- **Bullets (`bullets`):** Strings or `{text, sub?}` (2nd-level list); slide-level `lead?` intro line. Also works in `summary`, `tldr`, `conclusion`, and alongside `image`, `code`, `stats`, or `table`.
- **Numbered (`numbered`):** List of strings (also works in `summary`, `tldr`, `conclusion`).
- **Text (`text`):** String, list of paragraphs, or list of `{title, text}` concept blocks (also works in `summary`, `tldr`, `conclusion`, and alongside `image`, `code`, `stats`, or `table`).
- **Statement (`statement`):** String or `{text, subtext?, attribution?}`.
- **Callout (`callout`):** `{value, label?, text? | bullets?}` (`bullets`: 2–5 points; `text`: short prose).
- **Compare (`compare`):** 2–3 items of `{title, subtitle?, text? | bullets?}`.
- **Grid (`grid`):** 2, 3, 4, or 6 items of `{title, text, tag?}` (`2x1`, `3x1`, `2x2`, `3x2`).
- **Flow (`flow`):** 3–5 items of `{title, text, phase?}` (`label` aliases `title`; `phase` adds a top eyebrow).
- **Stats (`stats`):** 2–4 items of `{value, label, delta?}`.
- **Bars (`bars`):** Up to 8 items of `{label, value, display?, highlight?}`.
- **Table (`table`):** List of rows (max 6 rows including header, max 6 cols).
- **Code (`code`):** One block or list of 2: `{snippet | lines, title?, highlight?, start_line?, tone?, badge?}` (`tone`: `"info"` | `"bug"` | `"fix"`).
- **Images:** `image`: path string or `{path, caption?}` (works with `text` or `bullets`); `images`: list of 2 path strings or `{path, caption?}`.
- **Agenda (`agenda`):** Auto-lists `section` slides, or pass `items` (strings or `{title, subtitle?}`).
- **Footer & footnotes:** `source?` in footer; `footnote?` (string or list) above the footer hairline.
- **Thanks (`thanks`):** `title?`, `kicker?`, `subtitle?`, `contact?`.

## CLI
```bash
uv run --no-sync python .claude/skills/presentation/scripts/deck.py spec.json [out.pptx] [--check] [--strict]
```
`--check` validates without requiring `python-pptx`. `--strict` exits non-zero on warnings.
