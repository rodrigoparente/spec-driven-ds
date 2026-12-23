# Phase 3: Data Preparation & Leakage Control

Construct clean, versioned, leakage-free datasets and transforms that behave identically during training and inference.

## Traps & Framing
- **Match split to structure:** Use chronological, expanding, or rolling splits for time-ordered data (adding an embargo gap when label window > 0), entity-grouped splits (`GroupKFold`) when entities recur, and stratified splits only for i.i.d. data. Lock an untouched holdout test set first.
- **Fit on train only:** Fit imputers, scalers, encoders, selectors, target encoders, and resamplers strictly inside training folds (`Pipeline` / `ColumnTransformer`). Prefer class weights and threshold tuning over SMOTE unless ablation proves lift.
- **Missingness, validated joins & snapshots:** Add missingness indicators when informative and log dropped rows with reasons. Use `validate=` on `merge` and `direction="backward"` on `merge_asof` to prevent fan-out or point-in-time leakage. Pin dataset snapshots via hash or versioned path.
- **Train/inference parity:** Reuse shared feature logic from `src/` so training and scoring apply identical transforms. Avoid training-only outlier filters or batch statistics that fail on single-row or cold-start inputs.

## Spec Checks
- Train, validation, and test splits are disjoint by time (with embargo) or group (`assert max(train.ts) + embargo < min(val.ts) < min(test.ts)`)
- Joins preserve expected row grain without fan-out (`pytest`: join cardinality check)
- Preprocessing fits on training fold only (`pytest`: synthetic leakage check)
- Unseen categories, nulls, and boundary values transform without NaNs/crashes (`pytest`: edge-case test)
- Prepared dataset satisfies schema, dtype, and non-null target invariants (`assert` checks)
