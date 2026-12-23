# Phase 7: Monitoring, Drift & Retraining

Verify live data integrity, distribution stability, and predictive quality over time to catch staleness, corrupt feeds, and feedback loops early.

## Traps & Framing
- **Track what breaks first:** Monitor (1) input quality & drift (schema, null rates, unseen categories, PSI/KS on top features), (2) prediction/score distribution drift, and (3) ground-truth performance plus leading proxy signals while labels are delayed.
- **Reproducible scoring logs:** Persist `(entity_id, timestamp, model_version, feature_hash_or_snapshot, prediction)` so errors and shifts can be diagnosed without leakage.
- **Fix bad data before retraining:** Halt scheduled or manual retraining when input schema checks fail or null rates spike—fix upstream data first instead of fitting on corrupted feeds.
- **Re-validate retrains & guard feedback loops:** Treat every retrained model as a candidate that must pass Phase 5 QA (holdout, slice guardrails, parity) before replacing the active model. Watch for performative feedback loops where predictions alter observed labels, and mitigate via holdout/exploration slices or separate policy layers.

## Spec Checks
- Scoring log records id, timestamp, `model_version`, features/hash, and score (`pytest`)
- Drift check flags synthetic distribution shift and stays quiet on baseline fixture (`pytest`)
- Corrupt-input / schema-break check halts retraining cleanly (`pytest`)
- Candidate retrain must pass Phase 5 comparison gate before overwriting active artifact (`pytest`)
