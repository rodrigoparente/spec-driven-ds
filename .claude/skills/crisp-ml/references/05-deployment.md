# Phase 5: Deployment

Package the validated model into a deterministic, parity-checked batch or online serving interface with safe fallbacks and staged rollout.

## Key Questions
- What is the serving contract (batch scoring table/file vs. synchronous REST API vs. edge) and its hard latency, memory, and availability budget?
- How is offline-to-online feature parity guaranteed and mechanically tested before serving live traffic?
- What happens when an upstream dependency fails, features are missing/malformed, or the model errors—what is the safe fallback?
- What rollout strategy (shadow, canary, A/B) and rollback trigger govern production promotion?

## Rules & Failure Modes
- **Single versioned inference bundle:** Package preprocessing, estimator, decision threshold, expected input schema, and `model_version` together; return `model_version` on every prediction.
- **Enforce train/serving parity:** Reuse `src/` feature modules directly in serving and assert `np.allclose` between training-pipeline outputs and serving outputs on a frozen golden fixture — avoid re-implementing transforms separately in SQL/serving code without golden-fixture parity tests (train/serving skew).
- **Validate boundaries & define fallback:** Reject or quarantine malformed inputs with explicit schema errors at the API/batch boundary and define a safe fallback (e.g., previous champion, rule heuristic, or abstain) for runtime outages — avoid silent degradation on bad payloads such as silently coercing missing or out-of-schema fields to `0`.
- **Idempotent batch or stateless API:** Key batch outputs on `(entity_id, score_date, model_version)` so re-runs overwrite/upsert cleanly (avoid non-idempotent batch scoring that appends duplicate prediction rows on job retries or partial re-runs); load API models once at startup and expose `/health` + version metadata.
- **Stage the rollout:** Prefer shadow scoring (log-only comparison) → canary or controlled A/B test with pre-agreed promotion and instant rollback criteria before 100% traffic cutover — avoid big-bang cutovers with no shadow check, latency test, or instant rollback path.

## Spec Checks & QA Gates
- `Serving predictions match offline pipeline on golden fixture` · `src/serve.py` · `tests/test_serve.py::test_train_serving_parity`
- `Malformed or missing-schema payloads fail cleanly with explicit errors` · `src/serve.py` · `tests/test_serve.py::test_input_validation`
- `Batch scoring is idempotent on re-run (or API /health + predict smoke passes)` · `src/serve.py` · `tests/test_serve.py::test_idempotent_or_smoke`
- `Serving p95 latency and peak memory stay within spec budget` · `src/serve.py` · `user run: benchmark output`
- `Fallback path activates cleanly on model or upstream feature failure` · `src/serve.py` · `tests/test_serve.py::test_fallback_on_failure`
