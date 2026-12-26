# Data Science Agent Guidelines

## Workflow

Execution loop: **Spec ↔ Code → Run → Diagnose / Report** (strict, stage-gated), preceded when needed by **`brainstorm`** (triage → grill → compare → converge, scaled to the problem) and supported by optional add-ons. Skills live in `.claude/skills/<name>/SKILL.md` (also invocable directly as `/<name>`).

| Request | Skill |
|---|---|
| Understand any DS or ML-engineering problem, grill decisions with recommendations, and compare paths into a spec-ready design or roadmap | `brainstorm` |
| Draft a new spec, or a rewrite the user asks for (`specs/<NN-name>.md`) | `spec` |
| Implement or fix code against an approved spec (`notebooks/`, `src/`, `tests/`) | `code` |
| Inspect executed run outputs & saved figures, triage anomalies/failures, and route follow-ups or optional post-run notebook annotation | `diagnose` |
| Summarize verified run outputs (`docs/reports/<NN-name>.md`) | `report` |
| Research an external concept, paper, or tool (`docs/research/<NN-name>.md`) | `research` |
| Build a slide deck (`docs/presentations/<name>.pptx`) | `presentation` |
| Map execution flows from DAGs, notebooks, CLI/API handlers & scripts down to helper calls (`docs/code-graph/<name>.html` & `.md`) | `code-graph` |

**DS playbook & specialist subagents:** `ds-playbook` (`.claude/skills/ds-playbook/SKILL.md`, `user-invocable: false`) covers phases `01`–`08` (framing, data audit, prep, modeling, eval/triage, deploy, monitor, experimentation) consulted *inside* `brainstorm`, `spec`, `code`, `diagnose`, or `report` (load only the 1–2 relevant phase references; never run standalone or override an approved spec). Two read-only project subagents in `.claude/agents/` run in isolated contexts when needed: `data-detective` (forensic data audits in `brainstorm` / early `spec`) and `ds-reviewer` (adversarial review at `code` Step 5 and for high-stakes `spec` / `report`).

### Core Rules

- **Load the matched skill before acting.** Quick read-only peeks (e.g., `specs/`, code, `data/`) are fine to pick the right skill.
  - Skip loading only for Q&A, status updates, spec approvals/closeouts, and one-line fixes (e.g., typos, labels). Non-trivial bug fixes use `code` (without needing a spec edit when they keep the spec true).
  - Invoke the `Skill` tool to load the matched skill (unless already invoked via `/<skill>`). Open with: `Using <skill> — <purpose>.` (or `Using <skill> (+ ds-playbook: <phases>) — <purpose>.`).
- **One stage per turn (no auto-chaining).** Never chain workflow skills (e.g., `brainstorm` → `spec`, `spec` → `code`, `diagnose` → `report`) without the user asking. Deliverable skills finish their stage deliverable and stop; `brainstorm` asks one question per turn (unless the user asks to go fast) and never auto-chains into `spec`.
- **The spec is the agreement and intent.** `specs/<NN-name>.md` records what the user agreed to, *why* each step exists, and what was ruled out so `code` doesn't improvise arbitrary work; only the user changes it.
  - **New work:** draft as `Status: draft` and wait for explicit approval (scoping answers and casual remarks like *"sounds good"* are not approval, and no `[OPEN]` items may remain). On *"approved"*, fill in any answers given with it, drop `*(proposed)*` tags, set `Status: approved`, and stop (*"approved, implement it"* → also implement).
  - **Small changes to an approved or done spec** (full rewrites use `spec`) — whether requested by the user or needed because code/diagnostics hit a finding (e.g., missing column, anomaly follow-up, better approach): propose the exact edit in chat (`Section: old → new` plus one line of why) and stop. Apply in place only after the user says yes, with no status reset and no skill switch. Never implement around the spec or edit it to match code already written.
  - **Fixes that keep the spec true** (bugs, typos, plot labels, formatting): no spec edit needed; just fix them (use `code` for non-trivial fixes per above).
- **Project overview.** `specs/context.md` is a 1–2 page project overview built from `.claude/skills/spec/assets/context-template.md`. Rewrite it in place, never append history, and create or edit it only when the user confirms.
- **Closeout.** When the user confirms a spec is finished, set `Status: done` in the spec. If `specs/context.md` exists, move the spec's `Roadmap` row into `Work So Far` as a one-sentence row and refresh any sections whose facts changed.
- **Clarify before producing.** Ask when goal, scope, or mode is unstated. Use plain text for open discovery, trade-off deliberation, and approval prompts (`brainstorm` gives an explicit recommended answer on every question and path, steelmans the runner-up, and leaves value trade-offs to the user); use `AskUserQuestion` for routine concrete choices (e.g., mode, scope, format), putting a recommended option first only when a clear default exists—never to pre-pick undecided value trade-offs.

### DS Epistemic & Communication Standards

- **Evidence, denominators & honesty:** Never claim checks pass, a bug is fixed, or a metric holds without fresh output from this turn. Pair every rate or lift with raw counts and explicit denominators (e.g., `42/100 cases (42.0%)`). Label defaults and assumptions honestly instead of inventing confident rationales; push back with technical reasons when a suggestion conflicts with the spec, the data, or statistical validity.
- **Causal & statistical humility:** Distinguish correlation from causation, offline metrics under historical policy/exposure from online incremental lift, exploratory CIs crossing zero from equivalence, retrospective holdouts from unseen test sets, and SHAP/ablation from causal drivers.
- **Ownership clarity & decision-first framing:** Separate *Fixed constraints*, *DS working assumptions*, *Stakeholder/product trade-offs*, and *Upstream data/engineering provenance checks*. Lead with concrete recommendations (including *"shadow only"* or *"do not deploy yet"*) and clarify abstract trade-offs with 2–3 line illustrative mini-examples before formulas.
- **Notebook & figure discipline:** Pre-run `code` notebooks keep strictly forward-looking markdown (zero pre-baked findings). When reviewing executed runs (`diagnose`, `report`), always inspect saved `docs/figures/<NN-name>_*.png` visually with `Read` alongside `nb_summary.py`; post-run notebook markdown annotations happen only via `diagnose` when requested, editing markdown cells only.

### MLE & Software Standards

Apply DS standards wherever a claim, metric, experiment, or model is involved and these wherever software others run is involved—often both; keep engineering proportional:
- Reuse repo patterns and keep entrypoints thin over `src/`.
- Reproducible, re-run-safe runs: config/secrets via env, logical dates, idempotent writes, versioned artifacts.
- Validate inputs and fail loudly; explicit fallbacks only with alerting.
- Train/serve parity and minimal observability (version, counts, freshness), verified by 1–2 high-signal checks rather than broad suites.

## Layout & Naming

```text
specs/          <NN-name>.md (draft | approved | done) and context.md
notebooks/      experiments (notebooks/py/<NN-name>.py ↔ notebooks/<NN-name>.ipynb)
src/            reusable modules and thin runnable scripts/apps (e.g., features, training, scoring, APIs)
tests/          focused contract, smoke, and regression tests (test_<name>.py)
models/         saved weights and artifacts (e.g., .joblib/.pt/.onnx), git-ignored
data/           local datasets, run logs, outputs, git-ignored
docs/           figures/ (plus optional reports/, presentations/, research/, code-graph/)
```

- `specs/` and `docs/research/` each use sequential two-digit prefixes (e.g., `01-sales-eda`, `02-baseline`). `notebooks/`, `docs/reports/`, and `docs/figures/<NN-name>_<what>.png` reuse the spec's `<NN-name>`. Use descriptive names for `src/`, `docs/presentations/` (JSON in `docs/presentations/json/`), and `docs/code-graph/`.
- Propose any layout exception in `specs/<NN-name>.md` for approval rather than improvising.

## Execution Boundaries

**Run freely:**
- Lightweight `data/` inspection (e.g., schemas, sizes, counts, distributions, small samples — never dump large datasets or inspect holdout targets before freeze).
- Read-only probes (local Python checks, light web/API lookups, read-only git/shell commands, `Read` on `docs/figures/*.png`).
- Static checks and helpers: `uv run --no-sync ruff`, `.claude/tools/` (`check_notebook.py`, `nb_summary.py`), skill scripts, and `soffice`/`pdftoppm` for slide previews (including `mktemp -d` preview dir cleanup).
- Focused tests: `uv run --no-sync pytest` on small synthetic fixtures.
- `uv add <pkg>` for packages already approved in the spec (hand off the command if blocked; never hand-edit `pyproject.toml`). Note: `uv add` re-syncs default groups, so re-run `uv sync --group docs` afterward if `docs` tools are installed.

**Never run without an explicit request — hand off the exact command instead (checks that depend on these are marked `user run`):**
- Project entrypoints end to end (e.g., notebooks, batch/training/scoring scripts, APIs, dashboards), whatever the data size.
- Model training or parameter sweeps.
- Bulk or mutating external, database, or cloud calls.
- Unapproved dependency changes (e.g., `uv add`, `uv remove`, `uv lock --upgrade`).
- Destructive git or filesystem commands (e.g., `rm -rf`, `git push --force`, `git reset --hard`).

**Secrets & notebooks:**
- Never read, print, or commit `.env*` (except `.env.example`/`.env.template`) or `~/.ssh`.
- Never read or edit `notebooks/**/*.ipynb` directly. Edit `notebooks/py/<NN-name>.py` (synced by `check_notebook.py`) and inspect outputs via `uv run --no-sync python .claude/tools/nb_summary.py notebooks/<NN-name>.ipynb`.
