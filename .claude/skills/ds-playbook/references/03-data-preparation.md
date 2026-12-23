# Phase 3: Data Preparation & Leakage Control

Construct clean, versioned, leakage-free datasets and transforms that preserve the true decision structure and behave identically in training and inference.

## Traps & Framing

- **Match split to structure:** Use chronological, expanding, or rolling splits for time-ordered data (adding an embargo gap when label window > 0), entity-grouped splits (`GroupKFold`) when entities recur, and stratified splits only for i.i.d. data. Lock an untouched holdout set first.
- **Future-target perturbation (anti-leakage proof):** Whenever engineering rolling, expanding, or temporal features, write a programmatic test that corrupts/perturbs target values at `t >= current` (e.g., flips binary targets or permutes/offsets continuous targets) and asserts that features generated for `t` remain bit-identical (`pd.testing.assert_frame_equal`).
- **Scope/eligibility-before-transform ordering:** Filter to the true actionable population *before* computing population- or group-relative transforms (e.g., z-scores, quantiles, or within-group ranks). Never compute relative features on a broader pool and filter afterward.
- **Fit on train only & cold-start priors:** Fit imputers, scalers, encoders, selectors, and resamplers strictly inside training folds (`Pipeline` / `ColumnTransformer`). For cold-start or high-cardinality sparse entities, use causal/out-of-fold empirical-Bayes smoothed encoding anchored to past global priors so "unobserved" remains distinct from "poor quality", and check sensitivity to smoothing strength.
- **Outlier-robust scaling & encoding:** Choose feature transforms suited to residual and tail distributions (e.g., log, quantile, or robust scaling for skewed numeric features). *For grouped or ranking tasks*, note that within-group min-max scaling is fragile to extreme outlier decoys compared to rank or ratio scales.
- **Exact thresholds, ties & validated joins:** Avoid floating-point rounding ambiguity on exact threshold/tie comparisons (and pin deterministic tie-breakers where rankings apply). Always pass `validate=` on `merge` and `direction="backward"` on `merge_asof`, and reuse shared transforms from `src/` for train/inference parity.

## Spec Checks

- Train, validation, and holdout splits respect time/embargo or group boundaries (`assert`)
- Future-target perturbation (`t >= current`) produces bit-identical features (`assert` / `pytest`)
- Joins preserve expected row grain and original values (`assert` + `validate=`)
- Scope/eligibility filtering runs before population- or group-relative feature computation when scoped (`pytest`)
- Unseen categories, cold-start entities, nulls, and boundary inputs transform cleanly without crashes (`pytest`)
