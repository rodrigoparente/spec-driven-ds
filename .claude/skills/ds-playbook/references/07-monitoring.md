# Phase 7: Monitoring, Drift & Retraining

Verify live data integrity, distribution stability, and predictive quality over time — separating pipeline incidents and structural window growth from real model decay.

## Traps & Framing

- **Layered monitoring cadence:** Monitor at four distinct horizons:
  1. *Pre-publish gate:* source delay, missing required fields, duplicate keys, incomplete decision groups, non-finite outputs (halt before publishing).
  2. *Per-run operational:* runtime, failures, P95/P99 latency, and winner/decision churn vs. previous run or baseline.
  3. *Daily distribution & fairness:* input PSI/KS, score drift, entity concentration (top-K share), and cold-start / new-entity exposure rate.
  4. *Post-maturation outcome:* offline-logged quality (e.g., AUC/RMSE/Hit@K, calibration, error slices) and downstream product guardrails after labels mature.
- **Structural cohort maturation vs. real drift:** Distinguish expected structural drift from model failure. For example, expanding historical counters naturally inflate feature PSI as cohorts age over time; always inspect window age, source freshness, and slice-level performance *before* triggering a retrain.
- **Isolate coverage, eligibility, pipeline & model failures:** Separate how many cases failed due to missing candidates/eligibility, stale feeds, feature-parity bugs, or degraded scoring so alerts route to the right owner.
- **Reproducible scoring logs:** Persist `(entity_id, decision_ts, model_version, feature_hash_or_snapshot, eligible_pool_id, prediction)` so errors and shifts can be diagnosed without leakage.
- **Fix bad data before retraining & guard feedback loops:** Halt retraining when schema checks or maturity windows fail. Treat every retrain as a candidate that must pass Phase 5 QA (holdout + behavioral stress tests + parity) and rollback checks before replacing production. Guard performative feedback loops (predictions shaping future training labels) via randomized holdout/control slices or policy logging.

## Spec Checks

- Scoring log records id, timestamp, `model_version`, snapshot/hash, and score (`pytest`)
- Drift check flags synthetic distribution shift and distinguishes structural cohort growth or stays quiet on baseline (`pytest`)
- Corrupt-input / unmatured-label check halts retraining cleanly (`pytest`)
- Candidate retrain must pass Phase 5 QA + behavioral stress gate before overwriting active artifact (`pytest`)
