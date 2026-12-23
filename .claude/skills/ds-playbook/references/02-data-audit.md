# Phase 2: Data Audit & Feasibility

Verify that observed data matches the decision grain, carries real decision-time signal without provenance flaws, and supports the framing before writing prep or modeling pipelines.

## Traps & Framing

- **Discovery-split quarantine:** Separate dev/discovery periods from validation and holdout periods *before* inspecting target distributions, correlations, or feature rankings. Keep target-touching EDA strictly on the discovery split; if a holdout window is ever inspected during exploration, downgrade it explicitly to *retrospective verification* rather than claiming an unseen test.
- **Grain & key integrity:** Match rows to the exact decision grain (entity x decision timestamp), check for duplicate records, and verify join cardinality (`validate=`) plus post-join value integrity (not just row counts, which can hide swapped keys).
- **Point-in-time & temporal provenance:** Never assume a column labeled "historical" is point-in-time safe. Check for lookahead, unknown cutoffs, late label updates, and whether per-entity historical fields actually evolve across periods after observed events; quarantine unverified static/backfilled fields from primary models and escalate cutoff verification to data owners.
- **Anomaly-driven DGP forensics:** Do not stop at `df.describe()`. Chase truncation/caps, sentinel spikes, exact date cliffs, or unexpected invariants — they often uncover hidden eligibility, attribution, or data-generation rules that reshape the formulation.
- **Composition shift (Simpson's paradox):** Compare aggregate period trends (overall mean/median or rate) against matched same-entity longitudinal changes (common IDs present in both periods) before diagnosing trend shifts, drift, or degradation.
- **Structural nulls vs. missingness & denominator hygiene:** Distinguish *not applicable* (e.g., outcome delay when no event occurred), *true missing*, and *zero*. Never fill structural nulls with `0`. State the exact denominator on every rate or average (e.g., all rows vs. conditional on positive outcomes).
- **Target balance, baseline signal & tail audit:** Audit target balance/skew, label maturity/censoring, and univariate/baseline signal sanity (plus within-group outcome contrast *where grouped/ranking*). Before clipping or dropping statistical outliers (IQR/quantiles), check target prevalence/behavior inside the tail so genuine high-signal edge cases (e.g., rare events, extreme high-value or high-risk cases) are not erased.

## Spec Checks

- Primary key / entity grain and cross-table join keys satisfy uniqueness and lossless mapping (`assert`)
- Discovery vs. validation vs. holdout split boundaries enforced before target-touching EDA (`assert max(dev.ts) < min(holdout.ts)`)
- Unverified point-in-time / backfilled columns quarantined from primary features (`specs/<NN-name>.md`)
- Target balance/skew, structural nulls vs. zeros, denominator definitions, and matched-entity shifts audited (`user run`: compact tables)
- Feasibility verdict explicit: proceed, reframe (Phase 1), or collect better data (`brainstorm` Stage 2 / `diagnose`)
