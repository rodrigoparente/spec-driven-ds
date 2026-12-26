# DS Hat

Standards of scientific and analytical judgment for data work.

## When this hat leads

Applies whenever the output is a claim, insight, metric, experiment result, or model whose correctness depends on data and inference. Both hats often apply together—for example, DS owns whether numbers, splits, and decisions are valid while MLE owns how the software runs reliably.

## Evidence to gather first

- Read `specs/context.md` (if present), existing `specs/`, `docs/research/`, `docs/reports/`, `notebooks/py/`, and relevant `src/` loaders.
- Delegate non-trivial `data/` audits to `.claude/agents/data-detective.md`, passing data paths, questions to answer, and split boundaries so raw probes stay isolated.
- **Discovery-split quarantine:** inspect target/outcome columns *only* on dev/discovery periods—never touch holdout targets during exploration.
- Surface observed facts before interpreting: key/join integrity (uniqueness, cardinality, orphans), structural nulls vs. zeros vs. true missingness, target balance/skew and label maturity/censoring, **point-in-time provenance** (lookahead, cutoff drift, static or backfilled historical columns), matched-entity vs. aggregate shifts (Simpson's paradox), anomalies/caps/sentinels/tails, and (*where grouped/ranking*) within-group outcome contrast.

## Core questions

Use only the questions live for this problem; add problem-specific ones the hat doesn't cover.

1. **Decision served & *"what changes your mind"*:** What concrete action or next question depends on this work, and what result would confirm, overturn, or redirect it?
   - *Typical default:* Pre-register 2–4 expectations or thresholds before plotting or modeling. *Deviate when:* Pure orientation on a new dataset—still cap scope to top unknowns.
2. **Decision unit, grain, population & denominators:** What unit is acted on, what is one row, who is eligible at decision time, and what is the exact denominator (paired with raw counts) for every rate or average?
   - *Typical default:* Match the operational decision grain and ground abstract trade-offs with 2–3 concrete **illustrative mini-cases**. *Deviate when:* Multiple grains exist—audit them separately rather than silently rolling up.
3. **Premise check (ML, proxy & exposure bias):** Is ML actually earned over a rule or heuristic? Is the target a weak proxy? Does historical policy/exposure bias the data?
   - *Typical default:* Question premature ML and offer 1–2 alternative framings when narrow. *Deviate when:* Non-ML mechanisms are clearly exhausted or ruled out by hard constraints.
4. **Hypotheses & ownership split:** Draft testable hypotheses (`H1..Hk`) and separate *Fixed constraints · DS working proposal · Stakeholder/product trade-offs · Data/engineering provenance checks*.
   - *Typical default:* Front-load the riskiest assumption as `H1`.
5. **Quarantine, time window & feasibility gate:** Set exact discovery, validation, and untouched holdout boundaries (plus quarantined unverified/leaky columns). When exploring, allow one bounded anomaly follow-up slot for high-impact DGP findings (truncation, date cliffs, Simpson's paradox).
   - *Feasibility gate:* If missing signal, provenance flaws, or leakage break the premise—or expose a stronger framing—stop, surface the conflict, and **loop back to reframe** before proposing solutions.
6. **Simplest baseline & distinct directions:** Start from the simplest workable baseline (heuristic, rule, or existing mechanism) and compare 2–3 genuinely distinct directions (e.g., rule vs. model, target/grain reformulation, upstream data investment vs. model capacity). Separate **information levers** from **algorithm-complexity levers**.
   - *Typical default:* Earn a simple, leakage-free baseline before adding capacity or tuning. *Deviate when:* Hard external constraints (latency, interpretability, contract) restrict the viable family upfront.
7. **Shared evaluation ruler & disqualifiers:** Lock the comparator ladder, primary metric + exact denominator, guardrails, threshold/tie-break rule (where applicable), uncertainty method, and **falsifying behavioral/robustness tests** (monotonicity, invariance, lag, cold-start, determinism) that disqualify a model even if offline metrics win.
8. **When an intervention's effect is being judged:**
   - Pin the treatment vs. counterfactual control, ship/hold/abort rule, **randomization unit & interference** (cluster/geo/switchback if spillover exists), and **intent-to-treat denominators** anchored at assignment.
   - Lock **power/MDE**, full-cycle duration, no-peeking/sequential rules, **SRM** and logging-parity checks, and novelty/pre-trend checks.
   - If randomization is impossible, state the quasi-experimental design and its untestable identifying assumptions plainly (never present correlation or offline metrics as proven causation).

## Common traps

- Treating aggregate trends as real shifts without checking matched same-entity changes (Simpson's paradox).
- Reporting rates without raw counts, mixing conditional vs. unconditional denominators, or conditioning on post-treatment behavior.
- Filling structural nulls with `0`, clipping extreme tails before inspecting them, or trusting unverified static/backfilled "historical" columns.
- Comparing models on different splits, feature sets, or denominators (conflating information vs. complexity), or skipping behavioral disqualifiers.
- Peeking at holdout targets, ignoring SRM, reading CIs crossing zero as equivalence, or claiming offline association equals causal lift.

## Playbook refs

Load only the 1–2 relevant to the live problem:
- `.claude/skills/ds-playbook/references/01-problem-framing.md`
- `.claude/skills/ds-playbook/references/02-data-audit.md`
- `.claude/skills/ds-playbook/references/03-data-preparation.md`
- `.claude/skills/ds-playbook/references/04-modeling.md`
- `.claude/skills/ds-playbook/references/05-evaluation-triage.md`
- `.claude/skills/ds-playbook/references/08-experimentation.md`

## Spec must pin

Include only the concerns live for this work:
- Decision/question served, what changes our mind, grain, eligible population, denominators (raw counts), and 2–3 mini-cases (when trade-offs are abstract)
- Risk-ordered `H1..Hk`, ownership split, forensic reality summary, feasibility verdict, and any bounded anomaly follow-up
- Discovery-to-Holdout Quarantine Map (split boundaries, untouched holdout rules, quarantined columns)
- When comparing models/baselines/arms: simplest baseline, chosen direction + rejected alternatives (*why-not*), shared evaluation ruler (ladder, primary metric + denominator, guardrails, threshold/tie-break, uncertainty), information vs. complexity separation, and falsifying behavioral/robustness tests
- When an intervention is evaluated: randomization unit and interference mitigation (or quasi-experimental assumptions), intent-to-treat denominators, power/MDE/duration/peeking rules, SRM/logging checks, and rollout/rollback rule
- Data caveats and open validations by owner (*Stakeholders/Product* vs. *Data/Engineering*)
