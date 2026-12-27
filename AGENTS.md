# Data Science & ML Engineering Guidelines

## Workflow

Execution loop: **`[Brainstorm]` → Spec → Code ↔ Run → Closeout** (stage-gated), with on-demand **`review`** and add-ons (`report`, `research`, `presentation`, `code-graph`). Skills live in `.agents/skills/<name>/SKILL.md` (invocable as `/<name>` where supported; symlinked at `.claude/skills` for Claude Code).

| Request | Skill |
|---|---|
| Open DS or MLE problem: grill decisions with recommendations, challenge premises, compare paths (ends in chat, single spec brief, or optional numbered `plans/<NN-name>.md`) | `brainstorm` |
| Draft or rewrite a verifiable spec (`specs/<NN-name>.md`) | `spec` |
| Implement or fix code against an approved spec (`notebooks/py/`, `src/`, `tests/`) | `code` |
| Independent read-only audit of a spec, code diff, notebook, or report | `review` |
| Optional add-on decision memo from verified run outputs (`docs/reports/<NN-name>.md`) | `report` |
| Research an external concept, paper, RFC, or tool (`docs/research/<NN-name>.md`) | `research` |
| Build an editable slide deck (`docs/presentations/<name>.pptx`) | `presentation` |
| Map Python execution flows across DAGs, notebooks, CLI/API handlers & scripts (`docs/code-graph/<name>.html`) | `code-graph` |

**Playbook:** `ml-playbook` (`.agents/playbook/README.md`) holds **9 medium-agnostic standard cards** (`01`–`06` analytical/DS lifecycle; `07`–`09` engineering/system design, reliability, and observability). Consult whichever cards apply to the live task (typically 1–3; skip cards that don't fit). Treat them as a rigor floor, not a ceiling, and never override an approved spec.

### Core Rules

- **Load the matched skill before acting** (quick read-only peeks to pick the skill are fine). Skip *only* for Q&A, status updates, run checks/triage, spec approvals/closeouts, and **zero-behavior-change edits** (typos, comments, formatting, plot labels, doc tweaks). Any change to logic, transforms, metrics, contracts, or bug fixes uses `code`. Open with `Using <skill> — <purpose>.` (or `Using <skill> (+ ml-playbook: <cards>) — <purpose>.`).
- **One stage per turn (no auto-chaining).** Finish the stage deliverable and stop; never chain workflow skills without the user asking.
- **The spec is the agreement and intent.** `specs/<NN-name>.md` records what was agreed, *why*, and what was ruled out; only the user changes it.
  - **New work:** draft as `Status: draft` and wait for explicit approval (no `[OPEN]` or `*(proposed)*` remaining; *"sounds good"* is not approval). On *"approved"*, apply any bundled answers, drop `*(proposed)*`, set `Status: approved`, and stop (*"approved, implement it"* → also implement).
  - **Localized amendment to an `approved` spec** (parameter, path, threshold, or package — goal, ruler, and core contracts unchanged): propose `Section: old → new` + one-line why in chat and stop. Apply in place only after confirmation (no status reset, no skill switch).
  - **Scope, goal, ruler, or contract change — or any follow-up to a `done` spec:** use `spec`. Never mutate a `done` spec; follow-up work gets a new numbered spec with `Builds on:`.
  - **Bug fix (code disagrees with the spec):** spec is already true, code is wrong — no spec edit needed; fix via `code`.
- **Plans & project overview.**
  - `plans/<NN-name>.md` *(optional, from `.agents/skills/brainstorm/assets/plan-template.md`)*: numbered rolling plan (`active | done | dropped`) for multi-spec initiatives — keeps the next step concrete and downstream stages rough/provisional with gates/pivot triggers. Single-step work skips `plans/` completely and goes straight to `specs/<NN-name>.md`.
  - `specs/context.md` *(optional, from `.agents/skills/spec/assets/context-template.md`)*: 1–2 page **evergreen** project overview (`Summary`, `Goal`, `Data`, `Architecture`, `Glossary`, `Key Decisions`, `Work So Far`). Rewrite in place, never append history, and create/edit only on confirmation.
- **Run check & triage (inside `Code ↔ Run`).** When inspecting an executed run in chat (before deciding whether to iterate, report, or close out), inspect fresh outputs (`nb_summary.py` + visually inspect every saved `docs/figures/<NN-name>_*.png` for notebooks; `pytest`, shared outputs, and `data/` logs for `src/`), consult `05-evaluation-triage.md` (and `.agents/skills/brainstorm/references/challenge.md` *"When something is broken"* on errors), report findings honestly, and recommend the next move (`code` fix, `spec` revision, `brainstorm` pivot, `report`, or closeout).
- **Closeout (single path for all specs).** When confirmed finished, set `Status: done` in `specs/<NN-name>.md`; if `specs/context.md` exists, add a `Work So Far` row and refresh changed evergreen facts; if linked to an active `plans/<NN-name>.md`, mark that stage `done` with its 1-line outcome and check whether downstream stages should proceed, change, or be dropped. (`report` is an optional add-on before closeout whenever a written decision memo is wanted.)
- **Clarify before producing** when goal, scope, or mode is unstated.

### Universal Standards

- **Fresh evidence & honest claims:** Never claim checks pass, bugs are fixed, or metrics hold without fresh output from this turn. Pair every rate or lift with raw counts and explicit denominators (e.g., `42/100 cases (42.0%)`), and separate correlation or offline fit from causal/online lift, exploratory CIs crossing zero from equivalence, and retrospective holdouts from unseen test sets. Label assumptions honestly and push back with evidence when a suggestion conflicts with the spec, data, or validity.
- **Simple, direct code:** Prefer flat control flow, small single-purpose functions, pure logic separated from thin I/O entrypoints, explicit validation at boundaries, and existing repo patterns. Avoid speculative abstractions, unused knobs, dead code, and unrelated changes in diffs.
- **Proportional DS & MLE standards:** Apply the `ml-playbook` cards relevant to the task as a rigor floor and add task-specific engineering or domain checks as needed.
- **Interactive questions:** Use plain text for open-ended reasoning/trade-offs (`brainstorm`); use an interactive multiple-choice prompt tool if available (otherwise concise plain text) for discrete mode/option picks (`research`, `presentation`).

## Layout & Naming

```text
plans/          <NN-name>.md (optional rolling multi-spec plans: active | done | dropped)
specs/          <NN-name>.md (draft | approved | done) and context.md (evergreen overview)
notebooks/      experiments (notebooks/py/<NN-name>.py ↔ notebooks/<NN-name>.ipynb)
src/            reusable modules and thin runnable entrypoints
tests/          focused contract, smoke, and regression tests (test_<name>.py)
models/         saved weights and artifacts, git-ignored
data/           local datasets, run logs, outputs, git-ignored
docs/           figures/ (plus optional reports/, presentations/, research/, code-graph/)
```

- `plans/`, `specs/`, and `docs/research/` use sequential two-digit prefixes (`01-...`, `02-...`). `notebooks/`, `docs/reports/`, and `docs/figures/<NN-name>_<what>.png` reuse the spec's `<NN-name>`. Use descriptive slugs for `src/`, `docs/presentations/` (JSON in `docs/presentations/json/`), and `docs/code-graph/`.
- Propose layout exceptions in `specs/<NN-name>.md` for approval.

## Execution Boundaries

**Run freely:**
- Lightweight `data/` inspection (schemas, counts, distributions, small samples—never dump large datasets or inspect holdout targets before freeze).
- Read-only probes (local Python checks, light web/API lookups, read-only git/shell commands, visual inspection of `docs/figures/*.png`).
- Static checks and helpers: `uv run --no-sync ruff`, `.agents/tools/` (`check_notebook.py`, `nb_summary.py`, `ast_checks.py`), skill scripts, and `soffice`/`pdftoppm` for slide previews (including `mktemp -d` cleanup).
- Focused tests: `uv run --no-sync pytest` on small synthetic fixtures.
- `uv add <pkg>` for spec-approved packages (hand off if blocked; never hand-edit `pyproject.toml`). Re-run `uv sync --group docs` afterward if `docs` tools are installed.

**Never run without an explicit request — hand off the exact command (`user run`):**
- Project entrypoints end to end (notebooks, batch/training/scoring jobs, services, apps), whatever the data size. Local bug reproduction uses focused `pytest` or isolated checks on tiny fixtures; hand off full entrypoint repros as `user run`.
- Model training or parameter sweeps.
- Bulk or mutating external, database, or cloud calls.
- Unapproved dependency changes (`uv add`, `uv remove`, `uv lock --upgrade`).
- Destructive git or filesystem commands (`rm -rf`, `git push --force`, `git reset --hard`).

**Secrets & notebooks:**
- Never read, print, or commit `.env*` (except `.env.example`/`.env.template`) or `~/.ssh`.
- Never read or edit `notebooks/**/*.ipynb` directly. Edit `notebooks/py/<NN-name>.py` (synced by `check_notebook.py`) and inspect outputs via `uv run --no-sync python .agents/tools/nb_summary.py notebooks/<NN-name>.ipynb`. If asked to annotate an executed notebook, edit markdown cells only so Jupytext preserves outputs.
