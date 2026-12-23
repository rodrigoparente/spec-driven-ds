# Phase 3: Data Preparation & Leakage Control

Construct clean, versioned, leakage-free datasets and transforms that preserve the true decision structure and behave identically in training and inference.

## Traps & Framing

- **Match split to structure:** Use chronological, expanding, or rolling splits for time-ordered data (adding an embargo gap when label window > 0), entity-grouped splits (`GroupKFold`) when entities recur, and stratified splits only for i.i.d. data. Lock an untouched holdout set first.
- **Executable anti-leakage proof:** Whenever engineering rolling, expanding, or historical features, write a programmatic test that flips/corrupts target labels at `t >= current` and asserts that features generated for `t` remain bit-identical (`pd.testing.assert_frame_equal`).
- **Eligibility-before-transform ordering:** Always filter to the eligible decision set *before* computing relative ranks, group minimums, medians, or normalized scores. Never compute group-relative features on a broader pool and filter afterward.
- **Fit on train only & causal priors:** Fit imputers, scalers, encoders, selectors, and resamplers strictly inside training folds (`Pipeline` / `ColumnTransformer`). For cold-start or sparse entities, use empirical-Bayes shrinkage `(successes + k * mu_past) / (n + k)` anchored strictly to past global rates `mu_past`, keeping "unobserved" distinct from "poor quality", and test sensitivity to initial-period defaults and `k`.
- **Normalization & scale stress-testing:** Compare candidate scales (rank vs. min-max vs. ratio vs. relative excess) on stability against irrelevant extreme options (IIA / decoy stress test) — e.g., min-max can flip winners when an uncompetitive outlier widens range.
- **Exact arithmetic, deterministic ties & validated joins:** Use integer units (e.g., cents) when floating-point rounding affects rankings/thresholds, define explicit deterministic tie-breakers (e.g., ascending entity ID), use `validate=` on `merge` and `direction="backward"` on `merge_asof`, and reuse shared transforms from `src/` for train/inference parity.

## Spec Checks

- Train, validation, and holdout splits respect time/embargo or group boundaries (`assert`)
- Label-inversion perturbation (`t >= current`) produces bit-identical features (`assert` / `pytest`)
- Joins preserve expected row grain and original values (`assert` + `validate=`)
- Eligibility filtering runs before relative/group feature computation when scoped (`pytest`)
- Unseen categories, cold-start entities, nulls, and boundary inputs transform cleanly without crashes (`pytest`)
