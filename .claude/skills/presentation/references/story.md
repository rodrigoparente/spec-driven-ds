# Story and slide rules

A deck is a visual, scannable walkthrough—neither a stack of wall-to-wall bullets nor a document pasted onto slides. Make every slide readable in 5–10 seconds, and put the fluid **how and why** explanation into `notes`.

## Choosing the arc

Pick an arc that fits the goal and audience; adapt section names and skip `summary`/`tldr`, `agenda`, `section`, or `thanks` whenever a shorter or flatter flow works better.

| Goal | Example arc |
|---|---|
| **Project update** | Context → Problem → Approach → Key results & trade-offs → Next steps |
| **Technical deep-dive** | Problem & constraints → Architecture / mechanism → Worked walkthrough → Failure modes & trade-offs → Summary |
| **Executive decision** | Recommendation up front (`summary`/`tldr`) → Why now → Options compared → Plan & risks → Decision needed |
| **Study / teaching** | Intuition & motivation → Core definitions → How it works (step by step) → Worked example → Pitfalls & takeaways |
| **Paper walkthrough** | Problem & motivation → Key idea / method → Experiments & ablations → Limitations → Takeaways |

Give each `section` divider a one-line `subtitle` (the question that section answers). On full talks or decision decks, opening with `summary`/`tldr` and closing with `conclusion` + `thanks` keeps the takeaway sharp; on study notes or short updates, jump straight into the material if that reads cleaner.

## One idea per slide

- **Title = clear topic label:** State *what the slide shows* in 2–6 words (1 line preferred, 2 max)—neither filler commentary nor a vague single word.
  - Good: *"How Scaled Dot-Product Attention Works"*, *"Accuracy by Title Length"*, *"Staged Rollout Plan"*
  - Bad: *"Each step transforms the vector slightly"* (filler commentary) or *"Results"* (too vague)
- **One focal layout per slide:** Pick the single component that conveys the idea best, or pair concise `bullets` or a 1–2 line `text` takeaway with `image`, `code`, `stats`, or `table`.
- **Two ideas means two slides:** Build complex concepts or algorithms across consecutive slides, one step at a time.
- **Scannable slides; fluid prose in notes:** Slides carry visuals, structured comparisons, crisp bullets, or a single 1–2 line takeaway—never multi-paragraph prose walls. Vary layouts across slides (mix visuals, `flow`, `grid`, `compare`, `stats`, `statement`, `bullets`, `numbered`, and short `text`) so no deck turns into a monotonous bullet stack. Put the connected *how*, intuition, examples, and transitions into `notes`.

## Choosing the evidence

For field syntax, limits, and counts for each layout (`bullets`, `numbered`, `text`, `statement`, `callout`, `compare`, `grid`, `flow`, `stats`, `bars`, `table`, `image`/`images`, `code`), see `references/schema.md`.

- **Vary visual rhythm:** Avoid back-to-back identical layouts; weave in 1–2 pacing beats (`"emphasis": "soft"` or `"accent"`, `statement`, or split `callout`) without jarring color jumps.
- **Keep sibling items uniform:** Columns in `compare`, cards in `grid`, steps in `flow`, and KPIs in `stats` share one clean palette—signal status with headings, `subtitle`, `phase`, or `tag` labels rather than extra colors (`bars` keeps optional `"highlight": true`; `code` keeps `"tone"`).
- **Anchor visuals concisely:** Pair charts, tables, KPI strips, or code blocks with 2–3 crisp bullets or a single 1–2 line takeaway stating what to notice and why it matters. Keep bullets, cards, and companion text to 1–2 lines each and keep code lines concise so they don't wrap.
- **Reuse repo figures:** Prefer saved figures (e.g., `docs/figures/`) whenever they carry the idea better than text or tables.

## Notes (presenter or study)

Use `notes` for the fluid **how and why** explanation that slides keep concise—never repeat the slide verbatim or drop in disconnected fragments.

- **Study or async reference deck (default):** Write **1 tight, cohesive paragraph** (3–5 sentences) per slide unpacking the intuition, mechanism, key example, or caveat behind the visual—clear and fluid to read without turning into a mini-essay.
- **Live presentation (`spoken script`):** Write **actual spoken words** (3–5 natural sentences, ~30–45s per slide) that explain the reasoning, point out what matters in the visual, and transition cleanly—never meta-directions like *"Explain X"* or *"Walk through the bullets"*.
- **No notes needed:** Set `"notes": false` at the top level of the JSON to skip notes cleanly without warnings.

## Length & pacing

- **Live talk:** Roughly 1 slide per 1–2 minutes of speaking time.
- **Study or async deck:** Use the size brackets in `SKILL.md` (`short` / `standard` / `deep`); fewer, clearer slides always beat crowded ones.

## Building the JSON

For JSON field syntax and working examples, read `references/schema.md` and `assets/example.json` when building the deck.
