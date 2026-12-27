# 07 — System Design & Contracts

Design the simplest reliable software architecture and interface contracts for pipelines, services, jobs, CLIs, and reusable modules. Keep engineering proportional to consumer risk.

## Key Questions

- **Consumers & contract:** Who runs, calls, reads, or views this? What is the exact input/output contract (schema, grain, interface) and required freshness or latency?
- **Simplest architecture:** Does an existing repo pattern or managed tool cover it? If serving predictions or outputs, does scheduled batch suffice instead of online serving?
- **Config, secrets & boundaries:** Where does config live (single source, secrets via env, no hardcoded paths), and how do entrypoints stay thin over `src/`?
- **Failure policy:** On missing fields, bad dtypes, empty inputs, incomplete groups, unseen categories, or stale upstream data, should the system halt loudly or apply an explicit safe fallback?

## Standards & Traps

- **Split incompatible SLAs:** When consumers require conflicting grains, freshness, or latency guarantees, split contracts cleanly rather than overloading one interface.
- **Reuse before inventing:** Follow established repo patterns and locations. Prefer batch over online when latency tolerates minutes/hours, and thin wrappers over custom frameworks (queues, fleets, custom feature stores).
- **Thin entrypoints over testable `src/`:** Keep runnable entrypoints minimal so core transforms, validation, and scoring live in importable `src/` functions testable on tiny fixtures.
- **Central config & secret hygiene:** Keep parameters in one config place, read secrets from environment variables (never hardcoded), and avoid hardcoded local paths.
- **Validate boundaries & fail loudly:** Reject or quarantine malformed, duplicate, incomplete-group (when grouped), non-finite/out-of-bounds, or outcome-leaking payloads with clear schema errors—never publish poisoned outputs or coerce corrupt inputs to `0.0`.
- **Halt vs. explicit safe fallback:** Fall back to stale-last-good or an approved simple baseline *only* when the model or an optional enrichment feed fails while core inputs and scope/eligibility remain intact—always with alerting and a freshness stamp. If core inputs or eligibility are corrupted, **halt publication**.

## Spec & Checks

- Consumers, interface contract (schema, grain, freshness/latency SLA), and reused repo pattern (or justified exception) stated (`specs/<NN-name>.md`)
- Thin-entrypoint vs. `src/` module split, trigger/arrival gate, and config/env secret names documented (`specs/<NN-name>.md`)
- Explicit halt vs. safe-fallback policy defined for corrupt, empty, incomplete-group, or stale inputs (`specs/<NN-name>.md`)
- Malformed, missing-schema, incomplete-group, or outcome-leaking payloads fail loudly (`pytest`)
- Corrupt-core-input halt vs. enrichment/model-only fallback verified (`pytest`)
