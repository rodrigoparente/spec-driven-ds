# Story and slide rules

A deck is a visual, scannable walkthrough—neither a stack of wall-to-wall bullets nor a document pasted onto slides. Make every slide readable in 5–10 seconds, and put the fluid **how and why** explanation into `notes`.

## Choosing the arc

Pick an arc that fits the goal and audience; adapt section names and skip `summary`/`tldr`, `agenda`, `section`, or `thanks` whenever a shorter or flatter flow works better.

| Goal | Example arc |
|---|---|
| **Study / Teaching** | Intuition & motivation → Core definitions → How it works (step by step) → Worked example → Pitfalls & takeaways |
| **Project / Results** | Context → Problem → Approach → Key results & trade-offs → Next steps |
| **Proposal / Decision** | Recommendation up front (`summary`/`tldr`) → Why now → Options compared → Plan & risks → Decision needed |

Give each `section` divider a one-line `subtitle` (the question that section answers). On full talks or decision decks, opening with `summary`/`tldr` and closing with `conclusion` + `thanks` keeps the takeaway sharp; on study notes or short updates, jump straight into the material if that reads cleaner.

## One idea per slide

- **Title = clear topic label:** State *what the slide shows* in 2–6 words (1 line preferred, 2 max)—neither filler commentary nor a vague single word.
  - Good: *"How Scaled Dot-Product Attention Works"*, *"Accuracy by Title Length"*, *"Staged Rollout Plan"*
  - Bad: *"Each step transforms the vector slightly"* (filler commentary) or *"Results"* (too vague)
- **One focal layout per slide:** Pick the single component that conveys the idea best, or pair concise `bullets` or a 1–2 line `text` takeaway with `image`, `code`, `stats`, or `table`.
- **Two ideas means two slides:** Build complex concepts or algorithms across consecutive slides, one step at a time.
- **Scannable slides; fluid prose in notes:** Slides carry visuals, structured comparisons, crisp bullets, or a single 1–2 line takeaway—never multi-paragraph prose walls. Vary layouts across slides (mix visuals, `flow`, `grid`, `compare`, `stats`, `statement`, `bullets`, `numbered`, and short `text`) so no deck turns into a monotonous bullet stack. Put the connected *how*, intuition, examples, and transitions into `notes`.

## Choosing the evidence

Which layout fits which idea (JSON syntax is in `references/schema.md`):

| Evidence | Use for (limit) | Example slide |
|---|---|---|
| `bullets` | Core scannable points, takeaways, or checklists (max 7) | Concept breakdown, key drivers, next steps, study takeaways |
| `numbered` | Ordered points, ranked findings, or principles (max 6) | Top 3 takeaways, ordered principles, ranked findings |
| `text` | 1–3 labeled concept blocks or 1–2 short takeaway sentences (never prose walls; `deck.py` warns > 4 paragraphs) | Definitions, intuition, concise design framing, conclusion |
| `statement` | One crisp thesis, definition, or pull-quote | Core intuition, pivotal shift, guiding principle |
| `callout` | Split hero verdict or key number + 2–5 `bullets` or 1–2 line `text` | `-42% query cost` + caveats; core claim + implications |
| `compare` | 2–3 uniform comparison columns (`bullets` or short 1–2 line `text`) | Baseline vs. candidate; supervised vs. self-supervised |
| `grid` | 2, 3, 4, or 6 uniform cards | 3 model families (`3x1`), risks & mitigations (`2x2`) |
| `flow` | 3–5 sequential steps, pipelines, algorithms, or milestones | Forward pass steps; data-prep pipeline; staged rollout |
| `stats` | 2–4 headline metrics | Accuracy, p95 latency, sample size with deltas |
| `bars` | Ranked horizontal bars (max 8) | Benchmark comparison across models or cohorts |
| `table` | Exact cross-cuts (max 6 rows, 6 cols) | Complexity comparison, metrics by segment or ablation |
| `image` / `images` | 1 saved chart/diagram, or 2 side by side | Attention map, loss curves, before vs. after comparison |
| `code` | 1 snippet (max 14 lines), or 2 side by side | Minimal PyTorch block, buggy vs. fixed query |
| `+ bullets` / `+ text` | Concise `bullets` or a 1–2 line `text` takeaway paired with `image`, `code`, `stats`, or `table` | Chart + takeaway; code + explanation; table + driver |

**Visual & pacing guardrails:**
- **Vary visual rhythm:** Avoid back-to-back identical layouts; weave in 1–2 pacing beats (`"emphasis": "soft"` or `"accent"`, `statement`, or split `callout`) without jarring color jumps.
- **Keep sibling items uniform:** Columns in `compare`, cards in `grid`, steps in `flow`, and KPIs in `stats` share one clean palette—signal status with headings, `subtitle`, `phase`, or `tag` labels rather than extra colors (`bars` keeps optional `"highlight": true`; `code` keeps `"tone"`).
- **Anchor visuals concisely:** Pair charts, tables, KPI strips, or code blocks with 2–3 crisp bullets or a single 1–2 line takeaway stating what to notice and why it matters. Keep bullets, cards, and companion text to 1–2 lines each and keep code lines under ~65 chars single (~48 chars split/with companion text).
- **Reuse repo figures:** Prefer saved figures (e.g., `docs/figures/`) whenever they carry the idea better than text or tables.

## Notes (presenter or study)

Use `notes` for the fluid **how and why** explanation that slides keep concise—never repeat the slide verbatim or drop in disconnected fragments.

- **Study or async reference deck (default):** Write **1 tight, cohesive paragraph** (3–5 sentences) per slide unpacking the intuition, mechanism, key example, or caveat behind the visual—clear and fluid to read without turning into a mini-essay.
- **Live presentation (`spoken script`):** Write **actual spoken words** (3–5 natural sentences, ~30–45s per slide) that explain the reasoning, point out what matters in the visual, and transition cleanly—never meta-directions like *"Explain X"* or *"Walk through the bullets"*.
- **No notes needed:** Set `"notes": false` at the top level of the JSON to skip notes cleanly without warnings.

## Length & pacing

- **Live talk:** Roughly 1 slide per 1–2 minutes of speaking time.
- **Study or async deck:** Size by scope—short (~5–8 slides) for a focused concept, standard (~10–15) for a topic or paper, deeper (~15–25) for a full lecture/module. Fewer, clearer slides always beat crowded ones.

## Building the JSON

For JSON field syntax and working examples, read `references/schema.md` and `assets/example.json` when building the deck.
