# Phase 2: Data Preparation

Scoped to ML dataset construction, cleaning, splitting, feature engineering, and train/inference parity.

## Traps & Framing
- **Match split to structure:** Use chronological/expanding splits for time-ordered data, entity-grouped splits (`GroupKFold`) when entities recur, and stratified splits only for i.i.d. data. Lock an untouched holdout test set first.
- **Fit on train only:** Fit imputers, scalers, encoders, selectors, and resamplers inside training folds only (`Pipeline` / `ColumnTransformer`). Prefer class weights and threshold tuning over SMOTE unless ablation proves lift.
- **Missingness & validated joins:** Add missingness indicators when informative; log any dropped rows. Use `validate=` on `merge` and `direction="backward"` on `merge_asof` to prevent fan-out or point-in-time leakage. Pin dataset snapshots via hash or versioned path.
- **Train/inference parity:** Reuse shared feature logic from `src/` so training and scoring apply identical transforms (avoid training-only outlier filtering that crashes on single-row inputs).

## Spec Checks
- Train, validation, and test splits are disjoint by time or group (`assert max(train.ts) < min(val.ts) < min(test.ts)`)
- Joins preserve expected row grain without fan-out (pytest: join cardinality check)
- Preprocessing fits on training fold only (pytest: synthetic leakage check)
- Unseen categories, nulls, and boundary values transform without NaNs/crashes (pytest: edge-case test)
- Prepared dataset satisfies schema, dtype, and non-null target invariants (`assert` checks)
