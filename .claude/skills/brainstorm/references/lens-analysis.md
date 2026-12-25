# Lens: Analysis & EDA

## When it applies

Exploratory data analysis, diagnostic investigations, metric deep-dives, sizing studies, and research-style *"what's going on in this data?"* questions where no model or production pipeline is being built yet.

## Evidence to gather first

- Read `specs/context.md` (if present), existing `specs/`, `docs/reports/`, `notebooks/py/`, and relevant `src/` loaders.
- Inspect table schemas, row counts, date ranges, primary keys, and obvious nulls on allowed discovery data (delegate non-trivial audits to `.claude/agents/data-detective.md`).
- Confirm whether a holdout or evaluation split already exists and keep target-touching checks inside discovery quarantine.

## Design-tree branches

1. **Decision fed by the analysis:** What concrete action or next question does this inform?
   - *Typical default:* Tie the EDA to 1–2 explicit downstream decisions (e.g., proceed / reframe / collect data).
   - *Deviate when:* Pure orientation on a brand-new dataset—still cap scope to key unknowns and a time/step box.
2. **Grain, population & denominator:** What is one row, who is eligible/in-scope, and what is the exact denominator for every rate or average?
   - *Typical default:* Match the operational decision grain and state denominators explicitly alongside raw counts.
   - *Deviate when:* Multiple grains exist—audit entity-level and event-level separately rather than silently rolling up.
3. **What result would change your mind:** Which findings confirm, overturn, or redirect the current hypothesis?
   - *Typical default:* Pre-register 2–4 concrete expectations or thresholds before plotting.
   - *Deviate when:* Unknown domain with no prior hypothesis—frame around top structural unknowns instead.
4. **Discovery quarantine & time window:** Which dates/slices are safe to inspect?
   - *Typical default:* Exclude any active holdout period from target/outcome exploration; state exact cutoffs.
   - *Deviate when:* Retrospective historical study with no modeling holdout—record that findings are descriptive, not unseen validation.
5. **Bounded anomaly follow-up:** How far should we chase unexpected spikes, caps, or missingness?
   - *Typical default:* One bounded follow-up slot for high-impact DGP anomalies (truncation, date cliffs, Simpson's paradox); park unrelated rabbit holes.
   - *Deviate when:* Forensics is the whole goal—make anomaly triage the main track.
6. **Output & audience:** What tables/figures settle the question, and who reads them?
   - *Typical default:* Compact summary tables plus 2–4 targeted visuals in a notebook/report, not an exhaustive plot dump.

## Common traps

- Treating aggregate trends as real shifts without checking matched same-entity changes (Simpson's paradox).
- Reporting rates without raw counts or mixing conditional vs. unconditional denominators.
- Filling structural nulls with `0` or clipping extreme tail rows before checking their meaning.
- Reading correlation as causation or peeking at holdout outcomes during exploration.
- Endless open-ended plotting with no stopping criterion or decision link.

## Playbook refs

- `.claude/skills/ds-playbook/references/01-problem-framing.md`
- `.claude/skills/ds-playbook/references/02-data-audit.md`

## Spec-ready output must pin

- Analytical question(s) and the decision they inform
- Exact grain, population/eligibility scope, time window, and discovery quarantine boundaries
- Metric definitions with explicit denominators and raw-count reporting
- Pre-stated hypotheses or *"what changes our mind"* criteria
- Required inspection tables/figures and the bounded anomaly follow-up allowance
- Data caveats and provenance questions for data owners
