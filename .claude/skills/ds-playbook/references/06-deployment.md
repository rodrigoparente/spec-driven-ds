# Phase 6: Inference Contracts & Delivery

Package the validated solution into a deterministic, parity-checked batch job or lightweight API with explicit validation, freshness guarantees, and safe fallbacks.

## Traps & Framing

- **Single versioned bundle:** Package preprocessing, estimator, frozen lookup/prior tables, threshold/rules, expected input schema, and `model_version` together in a manifest; stamp `model_version` on every prediction output. For GenAI/LLM steps, pin prompt template, model version, and output schema together.
- **Train/inference parity:** Reuse `src/` feature and scope/eligibility modules directly in scoring code and verify `np.allclose` (or exact class/rank match where applicable) against offline pipeline outputs on a golden fixture — never re-implement transforms separately.
- **Validate boundaries & halt vs. safe fallback:** Reject or quarantine malformed, duplicate, incomplete-group (when grouped), out-of-bounds/infinite, or outcome-leaking payloads with explicit schema errors rather than silently coercing bad values to `0`. Fall back to the approved simple baseline **only** when the model or optional enrichment feed fails while core inputs and scope/eligibility remain intact; if core inputs or scope/eligibility are corrupted, **halt publication** rather than serving broken baseline outputs.
- **Decision-time freshness & re-validation:** Verify label-maturation cutoffs for historical tables and re-check live eligibility and operational constraints (active status, capacity, policy/compliance rules, freshness SLAs) before surfacing predictions.
- **Idempotent batch, thin API & shadow runs:** Key batch outputs on `(entity_id, decision_date, model_version)` using atomic/staging writes so retries overwrite cleanly; load API models once at startup with `/health` + version metadata. Run in **shadow/parallel mode** against the operational baseline before exposing users.

## Spec Checks

- Scoring predictions match offline pipeline on a golden fixture and are row-order invariant (`pytest`)
- Malformed, incomplete-group (when grouped), missing-schema, or outcome-leaking payloads fail loudly (`pytest`)
- Corrupt-core-input halt vs. enrichment/model-only baseline fallback tested (`pytest`)
- Batch scoring is idempotent on re-run, or API `/health` + predict smoke test passes (`pytest`)
- Scoring latency, peak memory, and inference cost stay within spec budget (`user run`)
