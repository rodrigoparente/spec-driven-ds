# Phase 2: Data Preparation (CRISP-ML Data Engineering)

Scoped to ML dataset construction, cleaning, splitting, feature engineering, and train/serving parity (not general warehouse orchestration).

## Key Questions
- What dependence structure governs the rows (time order, repeated entity IDs, hierarchical clusters, or true i.i.d.)?
- Could any join introduce fan-out (1:many explosion), duplicate keys, or point-in-time leakage?
- Which missing values carry signal vs. corruption, and how should unseen categories or out-of-range inputs behave at inference?
- Are all feature transforms reproducible identically at both training and scoring time from shared `src/` code?

## Rules & Failure Modes
- **Match split to structure:** Use chronological/expanding-window splits for time-ordered problems, `GroupKFold`/entity-grouped splits when entities recur, and stratified splits only for i.i.d. data; lock an untouched holdout test set first.
- **Strict fit-on-train boundary:** Fit imputers, scalers, encoders, target/frequency stats, feature selectors, and resamplers inside training folds only (`sklearn.pipeline.Pipeline` / `ColumnTransformer`) — avoid pre-split preprocessing on the full dataset before splitting.
- **Imbalance without synthetic distortion by default:** Prefer class weights, proper scoring rules, and validation threshold tuning over SMOTE/oversampling unless ablation proves lift on untouched validation.
- **Preserve missingness signal:** Add binary missingness indicators when missingness is informative; never silently drop rows without logging and checking bias.
- **Validated joins & snapshots:** Specify `validate=` on `merge` and `direction="backward"` (checking `allow_exact_matches`) on `merge_asof`, and pin dataset snapshots via file hash or versioned paths — avoid silent join fan-out or row loss from inner joins or unvalidated merges.
- **Guard against train/serving skew & training-only filtering:** Share feature logic from `src/` rather than duplicating transforms with slightly different defaults or timezones across training notebooks and inference scripts, and avoid training-only outlier filtering rules that cannot execute—or crash—on single-row production payloads.

## Spec Checks & QA Gates
- `Train, validation, and test splits are disjoint by time/group` · `notebooks/py/<NN-name>.py` or `src/` · `assert max(train.ts) < min(val.ts) and max(val.ts) < min(test.ts)` (or group set intersection empty)
- `Joins preserve expected row grain without fan-out` · `src/features.py` · `tests/test_features.py::test_join_cardinality`
- `Preprocessing fits on training fold only (no leakage)` · `src/features.py` · `tests/test_features.py::test_no_leakage_synthetic`
- `Unseen categories, nulls, and boundary values transform without NaNs/crashes` · `src/features.py` · `tests/test_features.py::test_edge_cases`
- `Prepared dataset satisfies schema, dtype, and non-null target invariants` · `notebooks/py/<NN-name>.py` or `src/` · `assert schema & target checks`
