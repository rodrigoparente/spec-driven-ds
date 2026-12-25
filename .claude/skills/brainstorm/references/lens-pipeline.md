# Lens: Pipeline, ETL & Airflow DAG

## When it applies

Airflow DAGs, scheduled batch pipelines, feature/scoring jobs, data ingestion/transformation workflows, or automating an existing notebook/script into a recurring job. Keep engineering proportional: the user is a data scientist first—prefer the simplest reliable pattern and 1–2 high-signal checks over full software-engineering ceremony.

## Evidence to gather first

- Read existing DAGs, pipeline modules, configs, and tests in `src/` and `tests/` to spot established repo conventions (don't invent a new pattern if one already exists).
- Check upstream/downstream schemas, input locations, partitioning columns, and expected output destinations (`data/`, warehouse tables, artifacts).
- Verify whether any project code or DAG runs locally vs. against external services (respect execution boundaries—never run mutating or bulk calls).

## Design-tree branches

1. **Purpose, grain & consumers:** Who reads the output table/artifact, at what grain, and how do they tell it is ready?
   - *Typical default:* Reuse an existing repo DAG/pipeline pattern with a single clear output contract.
   - *Deviate when:* No existing pattern fits or consumers have incompatible SLAs/grains—split tasks or pipelines cleanly.
2. **Schedule vs. data arrival & freshness:** When does upstream data actually land (and finish updating), versus when the cron fires?
   - *Typical default:* Gate execution on data-arrival checks/sensors or explicit freshness assertions rather than hoping a fixed cron offset suffices.
   - *Deviate when:* Upstream guarantees strict wall-clock completion or has no signal file—document the lag buffer and stale-input check.
3. **Idempotency, re-runs & backfills:** What happens when a run is retried or re-run for an older date?
   - *Typical default:* Parameterize by logical execution window (`ds` / date partition), write atomically (overwrite partition or temp-then-swap), and avoid hidden `now()` dependencies.
   - *Deviate when:* Source is non-reproducible/append-only snapshot—capture immutable snapshots or explicitly state backfill limits.
4. **Partitioning & incremental vs. full refresh:** Full rebuild each run or incremental partition processing?
   - *Typical default:* Start with the simplest reliable strategy that fits data volume (often partitioned incremental for large histories, full rebuild for small lookup tables).
5. **Retries, failure isolation & orchestration:** Task boundaries, retries/timeouts, concurrency, and what happens on partial failure.
   - *Typical default:* Keep DAG files as thin orchestration wrappers delegating testable Python logic to `src/`; isolate independent steps so retries don't redo expensive work.
6. **Data contracts & corrupt-input behavior:** Schema, uniqueness, null-rate, and row-count checks—halt vs. safe fallback?
   - *Typical default:* Fail loudly on contract breaches (bad schema, duplicate keys, empty/corrupt upstream) rather than silently publishing poisoned outputs.
   - *Deviate when:* Downstream strictly prefers stale-last-good over outage—only with explicit alerting and freshness stamping.
7. **SLAs, alerting & local testability:** Who gets paged on failure/staleness, and how is the pipeline unit-tested locally without production dependencies?
   - *Typical default:* One cheap smoke check on a tiny fixture (and a DAG import check if the repo already has DAG tests), with failure alerts wired to the owning channel/team.

## Common traps

- Using wall-clock `datetime.now()` inside tasks, breaking retries and historical backfills.
- Non-idempotent appends that duplicate rows on retry.
- Putting heavy transformation logic directly inside DAG files where it can't be unit-tested cleanly.
- Silently writing empty or half-baked partitions when upstream arrives late.
- Ignoring existing DAG conventions and introducing a one-off orchestration pattern.

## Playbook refs

- `.claude/skills/ds-playbook/references/06-deployment.md`
- `.claude/skills/ds-playbook/references/07-monitoring.md`

## Spec-ready output must pin

- Pipeline purpose, consumers, output path/table, and grain
- Repo pattern reused (or justified new pattern) and thin-DAG vs. `src/` split
- Schedule/trigger, upstream freshness/arrival gate, and late-data behavior
- Idempotency, partitioning, and backfill contract
- Data-contract checks and halt vs. safe-fallback policy
- Retries/timeouts, alerting/SLA owner, and local synthetic-fixture verification plan
