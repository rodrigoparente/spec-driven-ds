# Phase 1: Business & Data Understanding

CRISP-ML(Q) merges Business and Data Understanding because data availability and quality dictate whether an ML objective is actually feasible.

## Key Questions
- What concrete decision does the model serve, who acts on it, and what happens when predictions are wrong (FP vs. FN cost asymmetry)?
- What existing heuristic or non-ML baseline operates today, and what minimum lift justifies ML complexity and maintenance?
- What is the exact prediction grain (one row = what entity at what decision timestamp), and which candidate features exist *before* that timestamp in production?
- How are labels observed, delayed, or censored (e.g., partial observation windows, selection bias, human-in-the-loop feedback)?
- What operational guardrails apply from day one: latency/memory budget, interpretability/auditability, calibration, and subgroup fairness?

## Rules & Failure Modes
- **Feasibility check first:** Run lightweight `data/` inspection (grain, key uniqueness, date span, missingness, target prevalence/distribution) before proposing model architectures — avoid unbounded scope or complex multi-model roadmaps before validating a single clean dataset.
- **Align grain & scoring-time availability:** Match training rows to the decision grain with explicit aggregation rules (avoid entity/grain mismatch, e.g., event-level rows for user-day decisions), and exclude fields created or updated after the decision timestamp (avoid future-only targets/features such as settlement status or post-signup totals).
- **Separate business KPI from ML metric:** Define both the primary ML metric (aligned to error costs) and the downstream business/decision metric, plus hard non-regression guardrails — avoid optimizing surrogate accuracy/ROC-AUC when thresholded precision@K, cost-weighted loss, or calibrated probability drives the decision.
- **Explicit heuristic baseline:** Always commit to a concrete naive/domain rule baseline in `specs/<NN-name>.md` before modeling.
- **Project-wide invariants:** Record fixed target definitions, holdout boundaries, primary metrics, and serving modes in `specs/context.md` `## Key Decisions`.
- **Stop if data cannot support the task:** Recommend data collection, rule-based heuristics, or scope reduction when label noise, coverage gaps, or missing scoring-time fields block feasibility.

## Spec Checks & QA Gates
- `Primary key / entity grain is unique at decision timestamp` · `notebooks/py/<NN-name>.py` or `src/` · `assert df.duplicated(keys).sum() == 0`
- `Label maturity window excludes censored/incomplete outcomes` · `notebooks/py/<NN-name>.py` or `src/` · `assert max_event_ts <= cutoff - label_window`
- `All candidate features exist before decision timestamp` · `notebooks/py/<NN-name>.py` or `src/` · `assert max_feature_ts <= decision_ts`
- `Naive/heuristic baseline quantified against acceptance bar` · `notebooks/py/<NN-name>.py` or `src/` · `user run: printed baseline metrics table`
