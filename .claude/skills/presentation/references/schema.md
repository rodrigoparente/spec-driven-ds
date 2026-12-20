# Deck JSON schema reference

See `assets/example.json` for a complete working deck covering `summary` (`numbered`), `agenda`, `section`, `statement`, `bullets` (with `lead` and `sub`), `text` (labeled blocks and paragraphs), `compare` (`bullets`), `flow` (with and without `phase`), `code`, `callout` (`bullets`), `stats` + `text`, `bars`, `table` + `text`, `grid`, `conclusion` (`text`), and `thanks`.

## Structure & conventions
- **Deck order:** Optional framing (`title` → `[summary|tldr]` → `[agenda]`) → (`[section]` → content slides) × N → `[conclusion]` → `[thanks]`.
- **Section titles:** Do not prefix section titles with numbers (`1.`, `01`, `Section 1:`)—`deck.py` auto-numbers section dividers and the agenda.
- **Localization:** For non-English decks, override `title` (and `kicker`, where shown) on `summary`, `tldr`, `agenda`, `section`, `conclusion`, and `thanks` (e.g., `"title": "Obrigado"`, `"kicker": "Seção"`).

## Fields (`?` = optional)
- **Top-level options:** `theme`: `"paper"` (warm editorial, Georgia + Calibri, default) \| `"swiss"` (clean minimalist white, Arial) \| `"forest"` (calm structured off-white, Georgia + Arial); `accent?`: `"#RRGGBB"`; `notes?`: cover presenter notes string or `false` to disable notes deck-wide.
- **Inline formatting:** `**bold**` and `` `code` `` work inside `bullets`, `lead`, `text`, `statement`, `flow`, `grid`, `table`, `subtitle`, `caption`, and `footnote`.
- **Slide header & emphasis:** `kicker?`, `subtitle?`, `emphasis?`: `"default"` \| `"soft"` \| `"accent"`.
- **Bullets (`bullets`):** Strings or `{text, sub?}` (2nd-level list); slide-level `lead?` intro line.
- **Numbered (`numbered`):** List of strings (also works in `summary`, `tldr`, `conclusion`).
- **Text (`text`):** String, list of paragraphs, or list of `{title, text}` concept blocks (also works in `summary`, `tldr`, `conclusion`, and alongside `image`, `code`, `stats`, or `table`).
- **Statement (`statement`):** String or `{text, subtext?, attribution?}`.
- **Callout (`callout`):** `{value, label?, text? | bullets?}` (use `text` for short prose or `bullets` for 2–5 points).
- **Compare (`compare`):** List of `{title, subtitle?, text? | bullets?}`.
- **Grid (`grid`):** List of `{title, text, tag?}`; layout follows count (`2`→`2x1`, `3`→`3x1`, `4`→`2x2`, `6`→`3x2`).
- **Flow (`flow`):** List of `{title, text, phase?}` (`label` aliases `title`; `phase` adds a top eyebrow, e.g., `"Weeks 1-2"`).
- **Stats (`stats`):** List of `{value, label, delta?}`.
- **Bars (`bars`):** List of `{label, value, display?, highlight?}`.
- **Code (`code`):** One block or list of 2: `{snippet, title?, highlight?, start_line?, tone?}` (`tone`: `"info"` \| `"bug"` \| `"fix"`).
- **Images:** `image`: path string or `{path, caption?}` (works with `text` or `bullets`); `images`: list of `{path, caption?}`.
- **Agenda (`agenda`):** Auto-lists `section` slides, or pass `items` (strings or `{title, subtitle?}`).
- **Footer & footnotes:** `source?` in footer; `footnote?` (string or list) above the footer hairline.
- **Thanks (`thanks`):** `title?`, `subtitle?`, `contact?`.
