# Phase 2: Data Audit & Feasibility

Verify that observed data matches the decision grain, carries real decision-time signal, and supports the framing before writing prep or modeling pipelines.

## Traps & Framing
- **Inspect reality before modeling:** Run lightweight `data/` checks (row counts, entity grain, key uniqueness, date span, missingness, target prevalence, small samples) before committing to an approach. Stop and loop back to Phase 1 (reframe, heuristics, or collect data) if coverage or quality breaks feasibility.
- **Grain & decision-time availability:** Match training rows to the exact decision grain (entity × decision timestamp) and exclude fields created or updated after the decision point (post-outcome leakage).
- **Label maturity, selection bias & quality:** Enforce label maturity windows so censored or incomplete outcomes are not treated as negatives. Check selection/survivorship bias (outcomes observed only for approved, treated, or exposed units) and label noise or consistency.
- **Predictive power & signal sanity:** Verify candidate features plausibly carry decision-time signal (univariate lift, correlation/MI, or domain plausibility) and spot ID-like leak proxies, sparse/cold-start cohorts, or broken source keys early.
- **Analytics & experiment integrity:** For non-ML analysis or experimentation, verify denominator definitions, unit of analysis, attribution windows, and exposure/balance before comparing groups.

## Spec Checks
- Primary key / entity grain is unique at decision timestamp (`assert df.duplicated(keys).sum() == 0`)
- Label maturity window excludes censored/incomplete outcomes (`assert max_event_ts <= cutoff - label_window`)
- All candidate features strictly precede decision timestamp (`assert max_feature_ts <= decision_ts`)
- Target prevalence, missingness, and cohort coverage audited (`user run`: compact summary table)
- Feasibility verdict explicit: proceed, reframe (Phase 1), or collect better data (`user run` / `brainstorm` Stage 2 verdict)
