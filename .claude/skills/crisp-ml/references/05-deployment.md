# Phase 5: Inference & Delivery

Package the validated model into a deterministic, parity-checked batch job or lightweight API with clear input validation and safe fallbacks.

## Traps & Framing
- **Single versioned bundle:** Package preprocessing, estimator, threshold, expected input schema, and `model_version` together; attach `model_version` to every prediction output.
- **Train/inference parity:** Reuse `src/` feature modules directly in scoring code and verify `np.allclose` against training-pipeline outputs on a golden fixture (avoid re-implementing transforms separately).
- **Validate boundaries & fallback:** Reject or quarantine malformed inputs with explicit schema errors rather than silently coercing bad values to `0`. Define a simple fallback (e.g., prior version, heuristic rule, or abstain) if scoring fails.
- **Idempotent batch or thin API:** Key batch outputs on `(entity_id, score_date, model_version)` so retries overwrite cleanly; load API models once at startup and expose `/health` + version metadata. Prefer shadow/dry-run comparison before replacing an existing baseline.

## Spec Checks
- Scoring predictions match offline pipeline on a golden fixture (pytest: parity test)
- Malformed or missing-schema payloads fail cleanly with explicit errors (pytest)
- Batch scoring is idempotent on re-run, or API `/health` + predict smoke test passes (pytest)
- Scoring latency and peak memory stay within spec budget (user run: benchmark output)
