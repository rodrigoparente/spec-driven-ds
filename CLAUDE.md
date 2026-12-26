# Data Science & ML Engineering Guidelines

## Workflow

Execution loop: **Spec ↔ Code → Run → Diagnose / Report** (stage-gated), preceded when open by **`brainstorm`** and supported by optional add-ons. Skills live in `.claude/skills/<name>/SKILL.md` (invocable as `/<name>`).

| Request | Skill |
|---|---|
| Open DS or MLE problem: grill decisions, challenge premises, compare paths into a spec-ready brief or roadmap | `brainstorm` |
| Draft or rewrite a spec (`specs/<NN-name>.md`) | `spec` |
| Implement or fix code against an approved spec (`notebooks/`, `src/`, `tests/`) | `code` |
| Inspect executed outputs & saved PNGs, triage anomalies/failures, optional markdown-only notebook pass | `diagnose` |
| Summarize verified run outputs into a decision memo (`docs/reports/<NN-name>.md`) | `report` |
| Research an external concept, paper, RFC, or tool (`docs/research/<NN-name>.md`) | `research` |
| Build an editable slide deck (`docs/presentations/<name>.pptx`) | `presentation` |
| Map Python execution flows across DAGs, notebooks, CLI/API handlers & scripts (`docs/code-graph/<name>.html`) | `code-graph` |

**Playbook & reviewer:** `ml-playbook` (`.claude/skills/ml-playbook/SKILL.md`, `user-invocable: false`) holds **9 medium-agnostic standard cards** (`01`–`06` analytical/DS lifecycle; `07`–`09` engineering/MLE design, delivery, observability). Consult only the **1–2 relevant cards** inside active stages; never run standalone or override an approved spec. One read-only subagent, `reviewer` (`.claude/agents/reviewer.md`), handles isolated adversarial review at `code` Step 5 and for high-stakes `spec` / `report`.

### Core Rules

- **Load the matched skill before acting** (quick read-only peeks to pick the skill are fine). Skip only for Q&A, status updates, spec approvals/closeouts, and one-line fixes. Open with `Using <skill> — <purpose>.` (or `Using <skill> (+ ml-playbook: <cards>) — <purpose>.`).
- **One stage per turn (no auto-chaining).** Finish the stage deliverable and stop; never chain workflow skills without the user asking.
- **The spec is the agreement and intent.** `specs/<NN-name>.md` records what was agreed, *why*, and what was ruled out; only the user changes it.
  - **New work:** draft as `Status: draft` and wait for explicit approval (no `[OPEN]` or `*(proposed)*` remaining; *"sounds good"* is not approval). On *"approved"*, apply any bundled answers, drop `*(proposed)*`, set `Status: approved`, and stop (*"approved, implement it"* → also implement).
  - **Small changes to an approved or done spec:** propose `Section: old → new` + one-line why in chat and stop. Apply in place only after confirmation (no status reset, no skill switch).
  - **Fixes that keep the spec true** (bugs, typos, labels, formatting): no spec edit needed; non-trivial fixes use `code`.
- **Project overview.** `specs/context.md` (from `.claude/skills/spec/assets/context-template.md`) is a 1–2 page overview. Rewrite in place, never append history, and create/edit only when the user confirms.
- **Closeout.** When confirmed finished, set `Status: done` in the spec and, if `specs/context.md` exists, move its `Roadmap` row into `Work So Far` and refresh changed facts. `report` is for decision memos—routine engineering specs can close out directly after verified `user run` checks.
- **Clarify before producing** when goal, scope, or mode is unstated.

### Universal Standards

- **Fresh evidence & honesty:** Never claim checks pass, bugs are fixed, or metrics hold without fresh output from this turn. Label defaults/assumptions honestly and push back with evidence when a suggestion conflicts with the spec, data, or validity.
- **Denominators & causal humility:** Pair every rate or lift with raw counts and explicit denominators (e.g., `42/100 cases (42.0%)`). Separate correlation from causation, offline historical metrics from online lift, exploratory CIs crossing zero from equivalence, and retrospective holdouts from unseen test sets.
- **Notebook & visual discipline:** Pre-run notebooks keep strictly forward-looking markdown (zero pre-baked findings). When reviewing executed runs (`diagnose`, `report`), visually inspect every saved `docs/figures/<NN-name>_*.png` via `Read` alongside `nb_summary.py`.
- **Proportional DS & MLE standards:** Apply the relevant `ml-playbook` cards (`01`–`06` for claims/models/experiments, `07`–`09` for software others run). Reuse repo patterns and keep engineering proportional.

## Layout & Naming

```text
specs/          <NN-name>.md (draft | approved | done) and context.md
notebooks/      experiments (notebooks/py/<NN-name>.py ↔ notebooks/<NN-name>.ipynb)
src/            reusable modules and thin runnable entrypoints
tests/          focused contract, smoke, and regression tests (test_<name>.py)
models/         saved weights and artifacts, git-ignored
data/           local datasets, run logs, outputs, git-ignored
docs/           figures/ (plus optional reports/, presentations/, research/, code-graph/)
```

- `specs/` and `docs/research/` use sequential two-digit prefixes (`01-...`, `02-...`). `notebooks/`, `docs/reports/`, and `docs/figures/<NN-name>_<what>.png` reuse the spec's `<NN-name>`. Use descriptive slugs for `src/`, `docs/presentations/` (JSON in `docs/presentations/json/`), and `docs/code-graph/`.
- Propose layout exceptions in `specs/<NN-name>.md` for approval.

## Execution Boundaries

**Run freely:**
- Lightweight `data/` inspection (schemas, counts, distributions, small samples—never dump large datasets or inspect holdout targets before freeze).
- Read-only probes (local Python checks, light web/API lookups, read-only git/shell commands, `Read` on `docs/figures/*.png`).
- Static checks and helpers: `uv run --no-sync ruff`, `.claude/tools/` (`check_notebook.py`, `nb_summary.py`, `ast_checks.py`), skill scripts, and `soffice`/`pdftoppm` for slide previews (including `mktemp -d` cleanup).
- Focused tests: `uv run --no-sync pytest` on small synthetic fixtures.
- `uv add <pkg>` for spec-approved packages (hand off if blocked; never hand-edit `pyproject.toml`). Re-run `uv sync --group docs` afterward if `docs` tools are installed.

**Never run without an explicit request — hand off the exact command (`user run`):**
- Project entrypoints end to end (notebooks, batch/training/scoring jobs, services, apps), whatever the data size.
- Model training or parameter sweeps.
- Bulk or mutating external, database, or cloud calls.
- Unapproved dependency changes (`uv add`, `uv remove`, `uv lock --upgrade`).
- Destructive git or filesystem commands (`rm -rf`, `git push --force`, `git reset --hard`).

**Secrets & notebooks:**
- Never read, print, or commit `.env*` (except `.env.example`/`.env.template`) or `~/.ssh`.
- Never read or edit `notebooks/**/*.ipynb` directly. Edit `notebooks/py/<NN-name>.py` (synced by `check_notebook.py`) and inspect outputs via `uv run --no-sync python .claude/tools/nb_summary.py notebooks/<NN-name>.ipynb`.
