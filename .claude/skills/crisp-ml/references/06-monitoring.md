# Phase 6: Monitoring & Maintenance

Continuously verify live data integrity, distribution stability, and predictive efficacy to catch model staleness before business KPIs degrade.

## Key Questions
- How long is the delay between prediction and ground-truth outcome, and what leading proxy signals exist while labels are pending?
- Which upstream schema breaks, missingness spikes, or covariate shifts happen first in this domain?
- What concrete threshold separates normal noise from actionable data drift, concept drift, or model staleness?
- When an alert fires, is the action rollback/fallback, upstream data fix, or scheduled retraining—and what QA gate blocks bad retrains?

## Rules & Failure Modes
- **Monitor four layers with tiered alerts:** Track (1) system health (latency, error rate, timeouts), (2) input quality & covariate drift (schema, null rates, unseen categories, PSI/KS/Wasserstein on top features), (3) prediction/calibration drift, and (4) ground-truth performance + leading proxies — avoid monitoring only HTTP 200s (missing silent feature corruption, unit changes, or all-constant predictions) and avoid alert fatigue by using severity tiers, persistence windows, and runbook actions rather than alerting on every minor feature.
- **Log every prediction immutably:** Persist `(request_or_entity_id, timestamp, model_version, feature_snapshot_or_hash, prediction, outcome_join_key)` so production errors and covariate shifts can be reproduced and future training sets avoid leakage — avoid unlogged inference inputs.
- **Guard against blind auto-retraining:** Never trigger automatic retraining when input schema checks fail or upstream null rates spike — halt/fallback and fix upstream data first to avoid retraining on poisoned data from broken feeds or unverified label shifts.
- **Gate every retrain with Phase 4 QA:** Treat retrained models as challengers that must pass offline holdout, slice guardrails, and parity tests against the current champion before promotion.
- **Watch feedback loops:** Account for selection bias/censoring when a deployed model changes which entities receive interventions or observed labels.

## Spec Checks & QA Gates
- `Prediction log records id, timestamp, model_version, features/hash, and score` · `src/monitor.py` · `tests/test_monitor.py::test_prediction_log_schema`
- `Drift detector flags synthetic distribution shift and stays quiet on baseline fixture` · `src/monitor.py` · `tests/test_monitor.py::test_drift_sensitivity`
- `Outage/schema-break guard blocks auto-retrain and triggers fallback` · `src/monitor.py` · `tests/test_monitor.py::test_no_retrain_on_corrupt_input`
- `Retrain promotion gate blocks challenger worse than current champion` · `src/monitor.py` · `tests/test_monitor.py::test_challenger_promotion_gate`
