# Phase 2: Data Audit & Feasibility

Verify that observed data matches the decision grain, carries decision-time signal without hidden provenance flaws, and supports the framing before writing prep or modeling pipelines.

## Traps & Framing

- **Discovery-split quarantine:** Separate dev/discovery periods from validation and holdout periods *before* inspecting target distributions, correlations, or feature rankings. Keep target-touching EDA strictly on the discovery split; if a holdout window is ever inspected during exploration, downgrade it explicitly to *retrospective verification* rather than claiming an unseen test.
- **Grain & key integrity:** Match rows to the exact decision grain (entity x decision timestamp) and verify join cardinality (`validate=`) plus post-join value integrity (not just row counts, which can hide swapped keys).
- **Temporal provenance & static-snapshot check:** Never assume a column labeled "historical" is point-in-time safe. Test whether per-entity historical fields actually evolve across periods after new events occur; if values stay static or reset unexpectedly, **quarantine** the field from primary models and escalate cutoff/window verification to Data Engineering.
- **Anomaly-driven DGP forensics:** Do not stop at `df.describe()`. Chase hard ceilings, sharp boundaries, zero-variance pockets, or unexpected invariants (e.g., max 1 positive per subgroup) — they often uncover hidden eligibility, attribution, or data-generation rules that change the entire formulation.
- **Composition shift (Simpson's paradox):** Compare aggregate period trends (overall mean/median or rate) against matched same-entity longitudinal changes (common IDs present in both periods) before diagnosing inflation, drift, or seasonal decay.
- **Structural nulls vs. missingness & denominator hygiene:** Distinguish *not applicable* (e.g., outcome delay when no event occurred), *true missing*, and *zero*. Never fill structural nulls with `0`. State the exact denominator on every rate or average (e.g., all rows vs. conditional on positive outcomes).
- **Within-group contrast & outlier target audit:** For grouped/ranking or imbalanced tasks, check how many decision groups contain both positive and negative outcomes. Before clipping or dropping statistical outliers (IQR/quantiles), check target prevalence inside the tail so genuine high-signal edge cases (e.g., promos, rare events) are not erased.

## Spec Checks

- Primary key / entity grain and cross-table join keys satisfy uniqueness and lossless mapping (`assert`)
- Discovery vs. validation vs. holdout split boundaries enforced before target-touching EDA (`assert max(dev.ts) < min(holdout.ts)`)
- Static/unverified historical columns quarantined from primary features (`specs/<NN-name>.md` Data, Quarantine & Contracts)
- Structural nulls vs. zeros, denominator definitions, within-group contrast, and matched-entity shifts audited (`user run`: compact tables)
- Feasibility verdict explicit: proceed, reframe (Phase 1), or collect better data (`brainstorm` Stage 2 / `diagnose`)
