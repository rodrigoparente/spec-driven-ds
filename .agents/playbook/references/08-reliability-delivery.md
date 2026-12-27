# 08 — Reliability, Parity & Delivery

Deliver reproducible, re-run-safe, parity-checked software with safe rollout, rollback, and proportional high-signal verification.

## Key Questions

- **Re-runs & backfills:** How is execution parameterized by logical date/window so retries overwrite cleanly without duplicates, and how are backfills handled if upstream data changes?
- **Parity & versioning:** How do we prove production runs the exact same transforms/definitions as analysis/training, and what version/metadata is bundled and stamped on outputs?
- **Rollout & rollback:** How does a new version validate safely (shadow/parallel comparison when decisions are live) and revert in one step if wrong?
- **Minimum high-signal checks:** Which 1–2 cheap checks on tiny fixtures prove idempotency, parity, and resource bounds without heavy test ceremony?

## Standards & Traps

- **Idempotent, parameterized execution:** Parameterize runs by logical execution date/window (no hidden wall-clock state). Key outputs on `(entity_id, decision_date, version)` and use atomic/staging overwrites so retries never duplicate rows. If upstream is append-only/non-reproducible, capture snapshots or state backfill limits explicitly.
- **Single versioned bundle / manifest:** Package preprocessing, estimator/logic, frozen lookup/prior tables, thresholds/rules, expected input schema, and `version` together (for LLM steps: prompt template + model version + output schema). Stamp `version` and freshness metadata on every output.
- **Train/serve & metric parity:** Import shared transforms, scope/eligibility filters, and metric/denominator definitions directly from `src/`—never re-implement separately. Verify `np.allclose` (or exact class/rank match) against offline outputs on a golden fixture plus row-order invariance.
- **Decision-time freshness & eligibility re-check:** Verify label-maturation cutoffs for historical inputs and re-check live eligibility/operational constraints (active status, capacity, policy caps, freshness SLA) before surfacing outputs.
- **Shadow rollout & one-step rollback:** Maintain a minimal deploy path that reverts cleanly to the prior version. When outputs drive live actions, shadow-compare score distributions and latency against the current baseline before switching decisions.
- **Proportional verification:** Prefer 1–2 cheap, high-signal smoke/idempotency/parity checks on tiny synthetic fixtures over broad unit-test suites; confirm latency, peak memory, and cost stay within spec budgets.

## Spec & Checks

- Logical date/window parameterization, idempotent atomic overwrite, and backfill/snapshot contract defined (`specs/<NN-name>.md`)
- Versioned bundle/manifest contents, output version/freshness stamp, shadow plan, and one-step rollback path documented (`specs/<NN-name>.md`)
- Re-running twice on the same fixture produces identical output (idempotency check) (`pytest`)
- Production output matches offline pipeline on a golden fixture and is row-order invariant (`pytest`)
- Latency, peak memory, and cost remain within spec budget (`user run`)
