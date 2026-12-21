# Phase 1: Business & Data Understanding

CRISP-ML(Q) merges Business and Data Understanding because data availability and quality dictate whether an ML objective is feasible.

## Traps & Framing
- **Feasibility first:** Run lightweight `data/` inspection (grain, key uniqueness, date span, missingness, target prevalence) before proposing models. Stop and recommend heuristics or more data if label noise or coverage gaps block feasibility.
- **Align grain & scoring-time availability:** Match training rows to the decision grain and exclude fields created/updated after the decision timestamp (avoid post-outcome leakage). Check label maturity/censoring windows.
- **Separate business KPI from ML metric:** Pair the primary ML metric (aligned to FP/FN cost asymmetry) with the downstream decision KPI and operational limits (latency, interpretability, calibration, subgroup fairness).
- **Naive/heuristic baseline:** Commit to a concrete non-ML or domain-rule baseline in `specs/<NN-name>.md` before modeling. Record fixed target definitions, holdout boundaries, and primary metrics in `specs/context.md` `## Key Decisions`.

## Spec Checks
- Primary key / entity grain is unique at decision timestamp (`assert df.duplicated(keys).sum() == 0`)
- Label maturity window excludes censored/incomplete outcomes (`assert max_event_ts <= cutoff - label_window`)
- All candidate features exist before decision timestamp (`assert max_feature_ts <= decision_ts`)
- Naive/heuristic baseline quantified against acceptance bar (user run: baseline metrics table)
