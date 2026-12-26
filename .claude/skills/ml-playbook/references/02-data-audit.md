# 02 — Data Audit & Feasibility

Verify that observed data matches the decision grain, carries real decision-time signal without provenance flaws, and supports the framing before prep or modeling.

## Key Questions

- **Split & quarantine boundaries:** What are the exact discovery, validation, and untouched holdout boundaries? Which fields are unverified or potentially leaky and must be quarantined?
- **Grain & joins:** What is one row, what are the primary/join keys, and do joins preserve expected cardinality (`1:1`, `m:1`) and values?
- **Point-in-time provenance:** Are supposedly "historical" or lagged columns truly frozen at decision time, or could they reflect backfills, cutoffs, or late label updates?
- **Distributions, shifts & anomalies:** What do target balance, label maturity/censoring, structural nulls, zeros, tails, caps/sentinels, date cliffs, and matched-entity period shifts show?
- **Feasibility verdict:** Do the observed facts support proceeding as framed, looping back to `01-problem-framing.md`, or collecting better data?

## Standards & Traps

- **Discovery-split quarantine:** Split dev/discovery from validation and holdout *before* inspecting target distributions, correlations, or feature rankings. Keep target-touching EDA strictly on dev; downgrade any peeked holdout explicitly to *retrospective verification*.
- **Grain, cardinality & value integrity:** Check uniqueness, duplicates, orphans, and post-join values (row counts alone can hide swapped keys).
- **Point-in-time forensics:** Verify that per-entity historical fields actually evolve across periods after observed events; quarantine unverified static/backfilled columns and escalate cutoff verification to data owners.
- **Anomaly-driven DGP forensics:** Look beyond `df.describe()` for truncation/caps, sentinel spikes, exact date cliffs, and unexpected invariants—reserve one bounded anomaly follow-up slot within discovery for high-impact findings.
- **Composition shift (Simpson's paradox):** Compare aggregate period trends against matched same-entity longitudinal changes (common IDs in both periods) before claiming drift or trend shifts.
- **Structural nulls vs. missingness vs. zeros:** Separate *not applicable*, *true missing*, and *zero*; never fill structural nulls with `0`. Pair every rate/average with raw counts and exact denominators (e.g., all rows vs. conditional on positives).
- **Target balance, contrast & tail audit:** Check label maturity/censoring, univariate signal sanity, and within-group outcome contrast (*where grouped/ranking*). Inspect target behavior inside extreme tails before clipping or dropping outliers.

## Spec & Checks

- Discovery-to-holdout quarantine map (boundaries, untouched holdout rules, quarantined fields) enforced (`assert max(dev.ts) < min(holdout.ts)`)
- Primary grain, uniqueness, lossless join mapping, and post-join value checks (`assert`)
- Forensic reality summary, feasibility verdict (proceed / reframe / collect data), and any bounded anomaly follow-up slot (`specs/<NN-name>.md`)
- Target balance/skew, structural nulls vs. zeros, denominator definitions, tail check, and matched-entity shifts audited (`user run`: compact tables)
- Open data provenance validations assigned to *Data/Engineering* owners (`specs/<NN-name>.md`)
