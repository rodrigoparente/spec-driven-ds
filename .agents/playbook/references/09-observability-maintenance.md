# 09 — Observability & Maintenance

Verify live data integrity, distribution stability, and outcome quality over time—separating pipeline incidents and expected structural shifts from real model or system decay.

## Key Questions

- **Health signals & owners:** What minimum logs, stamps, and alerts prove the system is healthy and route failures to the right owner?
- **Expected shift vs. real decay:** Which natural changes (seasonality, cohort maturation, expanding windows) shift distributions without signaling broken logic or decay?
- **Auditability:** What minimal run/scoring log (respecting privacy/PII) lets us diagnose incidents and shifts without leakage?
- **Update & retrain safety:** What gate must every data/code/model update pass before replacing the active version, and how are feedback loops guarded?

## Standards & Traps

- **Layered monitoring cadence:**
  1. *Pre-publish gate:* source freshness/delay, required fields, duplicate keys, incomplete groups (when grouped), non-finite outputs—halt before publishing.
  2. *Per-run operational:* run/request ID, version, runtime, failures, P95/P99 latency, row counts, missingness flags, freshness stamp, and prediction/decision churn vs. prior run or baseline.
  3. *Distribution, fairness & coverage drift:* input PSI/KS, score drift, class/prediction balance, subgroup/entity concentration, and unseen/cold-start rate.
  4. *Post-maturation outcome:* logged quality metrics (AUC/RMSE/Hit@K, calibration, error slices) and downstream guardrails after labels mature.
- **Expected structural shift vs. real drift:** Seasonality, cohort maturation, and expanding historical windows naturally shift feature distributions. Always check window age, source freshness, and slice-level performance *before* triggering a retrain or rollback.
- **Isolate failure classes:** Separate missing/ineligible coverage, stale upstream feeds, feature-parity bugs, and true quality decay so alerts reach the right owner instead of triggering blind retrains.
- **Reproducible audit logs (PII-safe):** Persist `(entity_id, decision_ts, version, feature_hash_or_snapshot, output[, group_or_pool_id])` so incidents and drift can be reproduced without leakage or leaking sensitive data.
- **Fix data first & gate retrains:** Halt retraining when schema or label-maturity checks fail. Require every candidate update/retrain to pass `05-evaluation-triage.md` QA, behavioral stress tests, parity (`08-reliability-delivery.md`), and rollback checks before overwriting production. Guard performative feedback loops via randomized holdout/control slices or policy logging.

## Spec & Checks

- Minimum log/alert schema (version, counts, missingness, freshness stamp, latency, owner) and privacy/PII bounds defined (`specs/<NN-name>.md`)
- Audit/scoring log records id, timestamp, version, snapshot/hash, and output (`pytest`)
- Drift check flags synthetic distribution shift while tolerating expected structural shifts or baseline noise (`pytest`)
- Corrupt-input or unmatured-label check halts update/retraining cleanly (`pytest`)
- Candidate retrain passes `05-evaluation-triage.md` QA + parity gate before replacing active artifact (`pytest`)
