# Lens: Serving & Model API

## When it applies

Deploying a model or scoring logic as an HTTP/gRPC API, batch scorer, CLI service, or microservice—or deciding *how* downstream consumers should invoke a model. Keep engineering proportional: the user is a data scientist first—prefer the simplest reliable pattern and 1–2 high-signal checks over full software-engineering ceremony.

## Evidence to gather first

- Read existing API/serving code, training/scoring scripts, model artifact schemas, `src/`, `tests/`, and any deployment specs in `specs/`.
- Inspect input/output fields, artifact format (`models/`), preprocessing steps, and where feature values come from at inference time.
- Check whether the repo already has an API or serving pattern to follow.

## Design-tree branches

1. **Batch vs. online (premise check):** Do consumers actually need synchronous per-request predictions, or does scheduled batch scoring into a table/cache cover the use case?
   - *Typical default:* Prefer batch scoring when predictions are consumed on a schedule or latency tolerates minutes/hours—far simpler to test, monitor, and backfill.
   - *Deviate when:* Decisions depend on live request context not available ahead of time, or strict interactive latency applies.
2. **Latency, throughput & minimal deploy path:** Expected QPS/volume, p95/p99 latency target, cold-start constraints, and simplest runtime.
   - *Typical default:* Match the simplest runtime that satisfies SLA (e.g., thin FastAPI wrapper loading one bundle in memory) before adding queues, autoscaling fleets, or feature stores.
3. **Versioned model bundle & contract:** How are model weights, preprocessing, schema, feature order, thresholds, and metadata packaged and versioned together?
   - *Typical default:* One versioned, immutable bundle (no loose unpinned pickles + hand-copied constants); API returns prediction + model version.
4. **Training/serving parity:** How do we prove inference transforms produce the exact same outputs as training?
   - *Typical default:* Share transformation code in `src/` and add a golden-fixture parity test (training pipeline vs. serving entrypoint within numeric tolerance).
5. **Input validation & corrupt-input fallback:** Behavior on missing fields, bad dtypes, unseen categories, out-of-range values, or model load failure.
   - *Typical default:* Reject structurally corrupt/malformed requests clearly (4xx/halt); define explicit fallback (safe rule, abstention flag, or previous good version) for recoverable missing optional inputs or dependency timeouts.
6. **Freshness, shadow runs & rollout:** How is a new model rolled out and rolled back without risking live decisions?
   - *Typical default:* Shadow-run new version against live traffic (comparing score distributions and latency) before switching decisions, with one-step rollback to the prior version.
7. **Logging & monitoring hooks:** What does each response log for offline debugging, drift, and feedback-loop tracking?
   - *Typical default:* Log request ID, model version, input summary/missingness flags, output score/decision, and latency (respecting privacy/PII rules)—not raw sensitive payloads.

## Common traps

- Building a real-time API for a workflow that actually refreshes daily or weekly.
- Re-implementing feature/preprocessing logic separately in the API (silent train/serve skew).
- Serving raw model weights without bundled preprocessing, schema version, or decision threshold.
- Returning silent defaults (`0.0` or median-filled junk) on corrupt payloads instead of failing loudly.
- Shipping live with no shadow comparison, version logging, or rollback path.

## Playbook refs

- `.claude/skills/ds-playbook/references/06-deployment.md`
- `.claude/skills/ds-playbook/references/07-monitoring.md`

## Spec-ready output must pin

- Serving mode (batch vs. online) and why the simpler option was chosen or rejected
- Request/response contract, error semantics, and SLA targets (latency, throughput, freshness)
- Versioned model bundle layout and rollback strategy
- Training/serving parity check (shared module + golden-fixture test)
- Corrupt-input halt vs. safe-fallback policy
- Shadow/rollout gate and minimum monitoring/logging fields
