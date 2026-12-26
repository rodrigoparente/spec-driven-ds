---
name: code
description: "Implements or fixes code against an approved spec step by step, then verifies with Ruff, pytest, AST checks, and review. Use for approved specs or non-trivial bugs. Not for drafting specs or triage."
user-invocable: true
argument-hint: "[NN-name]"
---

# Code

Implement or fix code for `specs/<NN-name>.md` cleanly, reproducibly, and strictly in scope (Python by default, or the language set in the spec).

## Process

1. **Check the gate and load context.**
   - New work needs an approved spec (apply a just-given approval per `CLAUDE.md` first).
   - Read `specs/context.md` (if present), the spec, target files, and prior outputs (`nb_summary.py`, `data/` logs).
   - Load the **1–2 relevant `ml-playbook` cards** (`.claude/skills/ml-playbook/SKILL.md`, `02`–`09`) for standards and traps.
   - **Map before editing:** state in 3–8 short lines (in chat, not a file) each `## Approach` step → files to touch → `## Checks` item(s).

2. **Implement step by step, simply and in scope.** Write flat, direct code serving the spec's `H#`/`AC#` and checks (propose unrequested extras in chat). Install spec-approved `Packages:` first per `CLAUDE.md` Execution Boundaries. Work one `Approach` step at a time, running its quickest relevant check (`assert`, `check_notebook.py`, focused `pytest`, or `ruff`) before moving on; stop after 2–3 failed fixes on the same issue. *(AST hooks in `.claude/hooks/post_edit.py` automatically enforce lint, formatting, and common DS/MLE traps on both `notebooks/py/` and `src/`.)*
   - **Notebooks** (`notebooks/py/<NN-name>.py`): start from `assets/skeleton.py`.
     - **Setup & shared helpers:** pin config, `SEED`, and `ROOT`-anchored paths (`DATA`, `MODELS`, `FIGURES`) at the top; list third-party packages in cell 1 as `# # %pip install -q ...`; put shared ruler/metric/transform helpers at the top (or in `src/` when reused across 2+ files).
     - **Forward-looking, question-driven markdown:** heading format `## N. <Question from spec>`; open each section with the question, 1-line intuition/mini-case when introducing a formula, exact denominator & split scope, and what signal to check—**strictly zero pre-baked findings on unrun outputs**.
     - **Focused cells & figures:** one logical step per cell; prefer `display(df.round(...))` over cramped `print(...)` dumps. Save figures to `FIGURES / f"{NAME}_<what>.png"` **before** `plt.show()` (`dpi=150, bbox_inches="tight"`) with denominators/sample size in titles, labeled units, legends, reference lines, log scales for heavy tails, and matched axes across side-by-side panels.
   - **`src/` modules & entrypoints:** keep reusable logic importable in `src/` and entrypoints thin, following existing repo patterns and active `ml-playbook` `07`–`09` standards (single config source, env secrets, idempotent parameterized runs, loud validation/explicit fallbacks, shared transforms, versioned outputs). Group/round printed outputs with units and raw counts.
   - **When fixing broken behavior:** reproduce via the spec's `Repro` first; fix the root cause (no blanket `fillna(0)` / `dropna()` patches); park unrelated refactors in chat.

3. **Verify with high signal, low volume.** Proportional testing tied directly to `## Checks`:
   - **Notebooks:** inline `assert`s (contracts, anti-leakage perturbation where temporal, behavioral/sanity checks) + `check_notebook.py`.
   - **`src/`:** focused tests in `tests/test_<name>.py` at the highest public seam using tiny hand-checked fixtures (determinism, idempotency, parity, boundary failures, and regression test for bug fixes when practical).

4. **Follow the spec; do not edit it.** If an assumption breaks (missing column, anomaly, better approach), stop and propose the exact spec edit per `CLAUDE.md`. If it invalidates the direction itself, suggest a focused `brainstorm`.

5. **Review the diff (read-only).** Audit changes against the spec and active `ml-playbook` cards. For multi-file, modeling, evaluation, or production-serving work, delegate this read-only audit to `.claude/agents/reviewer.md`, passing the spec path and changed files.

6. **Run final static checks (never run entrypoints):**
   - `uv run --no-sync python .claude/tools/check_notebook.py notebooks/py/<NN-name>.py` (when notebooks exist — fix errors, review `WARNING:` lines)
   - `uv run --no-sync ruff check && uv run --no-sync ruff format --check`
   - `uv run --no-sync pytest` (when `tests/` exists)
   Read full output and fix root causes (stop after 2–3 failed attempts on the same issue).

## Handoff

Reply with four parts, then stop:
1. **Changes & judgment calls:** changed files, 2–4 tight bullets on *how* the core logic works, non-trivial micro-decisions, *why not* alternatives, and cost if wrong.
2. **Checks:** every `## Checks` item — ✅ verified (how), ⏳ needs `user run`, ❌ not done, or ⚠️ blocked (include before/after status for bug fixes).
3. **Verification:** exact commands run after the final edit and observed results.
4. **Run command:** exact command for the user (`uv run jupyter lab` or `uv run python -m src.<script>`), prefixed with `uv add <pkg> && ` if approved packages could not be installed here.
