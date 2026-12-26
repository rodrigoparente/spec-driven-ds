# 03 — Data Preparation & Leakage Control

Construct clean, versioned, leakage-free datasets and transforms that match the decision structure and behave identically at training and serving time.

## Key Questions

- **Split structure:** Is the data time-ordered (needing chronological/rolling splits + embargo gap), entity-grouped (`GroupKFold`), or genuinely i.i.d.?
- **Leakage & ordering:** Which temporal/historical features need an anti-leakage perturbation proof? Are population/group-relative transforms computed *after* eligibility filtering?
- **Cold-start, nulls & outliers:** How should unseen categories, sparse/cold-start entities, skewed tails, and boundary inputs be transformed without distorting signal?
- **Parity:** Which transforms must live in shared `src/` modules so training and serving run identical logic?

## Standards & Traps

- **Match split to structure:** Lock an untouched holdout first. Use chronological/expanding/rolling splits for time-ordered data (with embargo gap when label window > 0), `GroupKFold` for recurring entities, and stratified splits only for i.i.d. data.
- **Future-target perturbation (anti-leakage proof):** Whenever building rolling, expanding, or temporal features, corrupt/perturb target values at `t >= current` (flip binary or permute/offset continuous) and assert features at `t` remain bit-identical (`pd.testing.assert_frame_equal`).
- **Scope-before-transform ordering:** Filter to the actionable/eligible population *before* computing population- or group-relative transforms (z-scores, quantiles, within-group ranks)—never compute broadly and filter afterward.
- **Fit on train only & cold-start priors:** Fit imputers, scalers, encoders, selectors, and resamplers strictly inside training folds (`Pipeline` / `ColumnTransformer`). Use causal/out-of-fold empirical-Bayes smoothed encoding anchored to past global priors so "unobserved" stays distinct from "poor quality", and check smoothing sensitivity.
- **Outlier-robust scaling & encoding:** Match transforms to residual/tail shape (log, quantile, robust scaling). *For grouped/ranking tasks*, avoid fragile within-group min-max scaling that extreme outlier decoys distort—prefer rank or ratio scales.
- **Exact thresholds, ties & parity:** Prevent floating-point rounding ambiguity on boundary/tie comparisons, pin deterministic tie-breakers where rankings apply, and keep shared transforms in `src/` for train/serve parity.

## Spec & Checks

- Train/val/holdout splits respect time/embargo or group boundaries (`assert`)
- Future-target perturbation (`t >= current`) produces bit-identical features (`assert` / `pytest`)
- Joins preserve expected row grain and original values (`assert`)
- Scope/eligibility filtering runs before population- or group-relative computation when scoped (`pytest`)
- Unseen categories, cold-start entities, nulls, and boundary inputs transform cleanly without crashes (`pytest`)
