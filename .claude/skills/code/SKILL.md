---
name: code
description: "Implements, updates, or fixes code in notebooks/, src/, or tests/ against an approved spec, then verifies it with static checks and tests. Use when building an approved spec, approving and implementing in one turn, or applying bug fixes and tweaks that keep the spec true. Not for trivial one-line fixes (e.g., typos or plot labels)."
argument-hint: "[NN-name]"
---

# Code

Implement or fix code for `specs/<NN-name>.md` as clean, simple, verifiable code (Python by default, or the language set in the spec), following `CLAUDE.md`.

## Process

1. **Check the gate and load context.**
   - New work needs an approved spec (apply a just-given approval per `CLAUDE.md` first).
   - Read `specs/context.md` (if present), the spec, target files, and prior outputs (e.g., `nb_summary.py`, `data/` logs).
   - For ML work, consult `crisp-ml` (1–2 relevant phases) for implementation guardrails and diff review.

2. **Implement simply and in scope.** Write flat, direct code that does what the spec says and nothing more—every transform, metric, or figure must trace to an explicit intent in the spec (never silently add "nice-to-have" charts or unrequested analyses; propose them in chat instead). No speculative abstractions, extra config layers, or unrequested flags. Handle errors only at I/O or API boundaries; never swallow them (e.g., `except Exception: pass`).
   - **Setup at the top:** config, seeds (when used), and `ROOT`-anchored paths (`DATA`, `MODELS`, `FIGURES`)—no scattered magic numbers or bare relative paths.
   - **Fail fast:** turn the spec's `## Checks` into inline `assert`s or explicit validation.
   - **Figures:** save to `FIGURES / f"{NAME}_<what>.png"` with clear titles and labels (matplotlib: save before `plt.show()`, `dpi=150, bbox_inches="tight"`).
   - **Notebooks** (`notebooks/py/<NN-name>.py`): start from `assets/skeleton.py` and keep the experiment self-contained top to bottom. Extract to `src/` only when reused across 2+ files or productionizing. List third-party pip packages in cell 1 (`# # %pip install -q ...`).
   - **`src/`:** reusable logic in importable modules (e.g., `src/features.py`); runnable scripts and apps (e.g., `src/train.py`, `src/app.py`) stay thin.

3. **Test with high signal, low volume.**
   - **Notebooks:** inline `assert`s plus `check_notebook.py` (no unit tests for notebook experiments).
   - **`src/`:** focused tests in `tests/test_<name>.py` for the checks that name them, plus a regression test for non-trivial bug fixes. Test external behavior and contracts at the highest public seam rather than private helpers, using tiny hand-checked fixtures with independently worked-out expected values.

4. **Follow the spec; don't edit it.** If it can't be followed as written, stop and propose the exact edit per `CLAUDE.md` instead of coding around it.

5. **Review the diff.** Run a two-axis **read-only** review keeping findings separated under `Spec` and `Standards & Traps` (do not merge or rerank across axes). For multi-file, non-trivial, or high-stakes changes, spawn two parallel read-only subagents, each with a **fresh context window**; for tiny single-file fixes, apply both axes directly in-context.
   - **Axis 1 — Spec Compliance:** receives only the spec and the diff (`git diff` plus untracked files). Reports (a) missing or partial requirements, (b) unrequested scope creep, and (c) behavior contradicting the spec, quoting the relevant spec line for each finding.
   - **Axis 2 — DS/MLE Traps & Standards:** receives `CLAUDE.md` (plus loaded `crisp-ml` guardrails if applicable) and the diff. Reports (a) hard violations of documented repo standards (skipping anything Ruff or `check_notebook.py` already enforces), and (b) labelled judgement calls for DS/MLE traps (leakage, join fan-out, row-grain drift, silent NaN/row drops, non-idempotent writes, train/serving skew) and structural smells (speculative generality, duplicated logic, mysterious names, data clumps). Documented repo standards override generic smells.
   - **Traceability:** Reviewers are strictly read-only. Fix bugs or deviations to keep the spec true; if any finding requires changing the spec itself, stop and propose the exact edit in chat per `CLAUDE.md` (never code around or silently edit the spec).

6. **Verify after the final code edit (never run entrypoints).** For Python:
   - `uv run --no-sync python .claude/tools/check_notebook.py notebooks/py/<NN-name>.py` (when notebooks exist — fix errors, review `WARNING:` lines)
   - `uv run --no-sync ruff check && uv run --no-sync ruff format --check`
   - `uv run --no-sync pytest` (full suite, when `tests/` exists)

   Read the full output. For other languages, run the checks in the spec. Trace root causes before editing; if 2–3 targeted fixes fail, stop and share the issue.

## Handoff

Reply with four parts, then stop:
1. **Changes & judgment calls:** changed files, 2–4 tight bullets explaining *how* the core analytical logic works in plain language, plus any non-trivial micro-decisions made, *why not* the alternative, and their cost if wrong.
2. **Checks:** walk every item in the spec's `## Checks` — ✅ verified (how), ⏳ needs the user's run, ❌ not done, or ⚠️ blocked (proposed spec edit or pre-existing drift). For bug fixes, list only the checks touched.
3. **Verification:** exact commands run after the final edit and their observed results.
4. **Run command:** exact command for the user (e.g., `uv run jupyter lab`, `uv run python -m src.<script>`, `uv run streamlit run ...`, `uv run uvicorn ...`), prefixed with `uv add <pkg> && ` if approved packages couldn't be installed here.
