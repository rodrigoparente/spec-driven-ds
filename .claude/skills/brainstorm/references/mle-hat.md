# MLE Hat

Standards of proportional engineering judgment for software others use. Keep engineering proportional: the user is a data scientist first—prefer the simplest reliable pattern and 1–2 high-signal checks over full software-engineering ceremony.

## When this hat leads

Applies whenever the output is software someone else runs, schedules, calls, or looks at (a repeatable job, a service, a dashboard, a tool). Both hats often apply together—for example, MLE owns reliability, contracts, and re-run safety while DS owns whether the numbers and model behavior are valid.

## Evidence to gather first

- Read existing entrypoints, modules, configs, and tests in `src/`, `tests/`, and any relevant `specs/` to reuse established repo conventions (don't invent a new pattern if one already exists).
- Check upstream/downstream schemas, input/output locations, model bundles (`models/`), partitioning columns, and preprocessing code used during training.
- Respect execution boundaries: never start servers, run project entrypoints end to end, or run mutating/bulk external calls.

## Core questions

Use only the questions live for this problem; add problem-specific ones the hat doesn't cover.

1. **Consumers & contract:** Who runs, calls, reads, or views this? What is the interface (table, endpoint, dashboard, CLI) and the required freshness or latency?
   - *Typical default:* Reuse an existing repo pattern and define one clear input/output contract. *Deviate when:* Consumers have incompatible SLAs or grains—split cleanly.
2. **Simplest architecture that works:** What is the smallest reliable design? If serving predictions, does scheduled batch work instead of online? Does an existing or managed tool cover it?
   - *Typical default:* Prefer batch over online when latency tolerates minutes/hours, and a thin wrapper over custom infrastructure (queues, fleets, feature stores). *Deviate when:* Live request context or strict interactive latency genuinely requires online serving.
3. **Reproducibility & re-runs:** Config in one place, secrets via env (never hardcoded), no hardcoded paths, logical run date (no `now()`), idempotent overwrite-partition writes, backfill plan, and versioned artifacts.
   - *Typical default:* Parameterize by logical execution date and overwrite the target partition/artifact atomically so retries never duplicate rows. *Deviate when:* Upstream is non-reproducible/append-only—capture snapshots or state backfill limits explicitly.
4. **Failure behavior:** How are missing fields, bad dtypes, empty inputs, unseen categories, or stale upstream data handled?
   - *Typical default:* Validate inputs and fail loudly on corrupt or empty data instead of publishing poisoned outputs or silent defaults (`0.0`). *Deviate when:* Downstream prefers stale-last-good or a safe rule—only with explicit alerting and freshness stamping.
5. **Parity with DS code:** How do we guarantee production uses the exact same logic as training/analysis?
   - *Typical default:* Import shared transforms from `src/` (never re-implement features), bundle weights + preprocessing + schema + threshold together, expose the artifact/model version, and run one golden-row parity check.
6. **Observability (proportional):** What minimum logs/alerts prove it is healthy?
   - *Typical default:* Log run/request ID, version, row counts, missingness flags, and latency (respecting privacy/PII); alert an owner on failure or staleness. *For dashboards:* pull metric definitions and denominators from the DS hat, and state refresh cadence + a *"last updated"* stamp.
7. **Deploy & rollback:** How does a new version roll out safely and revert if wrong?
   - *Typical default:* Minimal deploy path with one-step rollback to the prior version; when a model drives live actions, shadow-compare score distributions and latency before switching decisions.
8. **Maintainability & local check:** Keep entrypoints thin (DAG file, app, dashboard script, CLI) calling testable functions in `src/`.
   - *Typical default:* 1–2 cheap high-signal smoke checks on tiny fixtures (e.g., run twice → identical output; golden-row parity) rather than broad test suites.

## Common traps

- Building a real-time service or custom framework when a batch job or existing repo pattern suffices.
- Using `datetime.now()` or non-idempotent appends, breaking retries and backfills.
- Re-implementing feature/preprocessing logic separately at serving time, or shipping weights without version/threshold/preprocessing.
- Returning silent defaults on corrupt/empty inputs instead of failing loudly.
- Putting heavy logic directly inside DAG files, apps, or dashboards where it can't be checked on tiny fixtures.
- Hardcoding paths/secrets or skipping a rollback path when live decisions depend on the output.

## Playbook refs

Load only what the live problem needs:
- `.claude/skills/ds-playbook/references/06-deployment.md`
- `.claude/skills/ds-playbook/references/07-monitoring.md`

## Spec must pin

Include only the concerns live for this work:
- Consumers, interface contract (table/endpoint/dashboard/CLI), and freshness/latency needs
- Reused repo pattern (or justified new one) and thin-entrypoint vs. `src/` split
- Trigger/schedule, upstream freshness/arrival gate, and late-data behavior
- Idempotency, partitioning/overwrite, and backfill contract (with no `now()` dependencies)
- Halt vs. explicit safe-fallback policy on corrupt/empty/stale inputs
- Parity check (shared `src/` transforms + golden row) and versioned bundle / rollback path
- Minimal logging/alerting owner (plus dashboard refresh cadence / *"last updated"* stamp when applicable)
- The 1–2 high-signal verification checks (smoke / idempotency / parity)
