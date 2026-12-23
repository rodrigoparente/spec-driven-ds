---
name: code
description: "Implements or fixes code in notebooks/, src/, or tests/ against an approved spec, then verifies with Ruff and pytest. Use when building an approved spec or fixing non-trivial bugs. Not for one-line typos or label edits."
argument-hint: "[NN-name]"
---

# Code

Implement or fix code for `specs/<NN-name>.md` as clean, simple, verifiable code (Python by default, or the language set in the spec), following `CLAUDE.md`.

## Process

1. **Check the gate and load context.**
   - New work needs an approved spec (apply a just-given approval per `CLAUDE.md` first).
   - Read `specs/context.md` (if present), the spec, target files, and prior outputs (e.g., `nb_summary.py`, `data/` logs).
   - For DS/ML work, consult `.claude/skills/ds-playbook/references/` (`02`–`07`; index in `.claude/skills/ds-playbook/SKILL.md`) for phase-specific implementation guardrails and diff review.

2. **Implement simply and in scope.** Write flat, direct code that does what the spec says and nothing more—every transform, metric, or figure must trace to an explicit intent in the spec (never silently add "nice-to-have" charts or unrequested analyses; propose them in chat instead). No speculative abstractions, extra config layers, or unrequested flags. Handle errors only at I/O or API boundaries; never swallow them (e.g., `except Exception: pass`).
   - **Packages:** install any new `Packages:` already approved in the spec via `uv add <pkg>` before running tests (hand off the command if blocked, and re-run `uv sync --group docs` afterward if `docs` tools are installed, per `CLAUDE.md`).
   - **Setup at the top:** config, seeds (when used), and `ROOT`-anchored paths (`DATA`, `MODELS`, `FIGURES`)—no scattered magic numbers or bare relative paths.
   - **Fail fast:** turn the spec's `## Checks` into inline `assert`s or explicit validation.
   - **Figures:** save to `FIGURES / f"{NAME}_<what>.png"` with descriptive titles, axis labels/units, legends, and reference/baseline lines when helpful so the takeaway reads at a glance (matplotlib: save before `plt.show()`, `dpi=150, bbox_inches="tight"`).
   - **Notebooks** (`notebooks/py/<NN-name>.py`): start from `assets/skeleton.py` and keep the experiment self-contained top to bottom, written as a readable line of reasoning for a human rather than a dense dump for a model.
     - **Forward-looking narrative:** open each section with a short markdown cell drawn from the spec's `*(intent: …)*`: state the question or purpose, why the step exists, and what signal or check to look for in the output. Never write pre-baked findings or conclusions about unrun outputs (conclusions belong after execution, e.g., in `report`).
     - **Focused cells:** one logical step, question, or diagnostic per code cell instead of monolithic cells that dump multiple unrelated outputs together.
     - **Scannable outputs:** prefer `display(df)` (with clear column names, sensible rounding, and bounded slices) over `print(df)` or cramped single-line `print(...)` metric dumps; keep any printed output short, labeled, and grouped with units/raw counts.
     - **Structure:** extract to `src/` only when reused across 2+ files. List third-party pip packages in the first code cell (`# # %pip install -q ...`).
   - **`src/`:** reusable logic in importable modules (e.g., `src/features.py`); runnable scripts and apps (e.g., `src/train.py`, `src/app.py`) stay thin. Format human-facing CLI/run outputs as grouped labeled blocks or compact aligned tables with rounded numbers and units/raw counts—never cramming metrics onto a single line.

3. **Test with high signal, low volume.**
   - **Notebooks:** inline `assert`s plus `check_notebook.py` (no unit tests for notebook experiments).
   - **`src/`:** focused tests in `tests/test_<name>.py` for the checks that name them, plus a regression test for non-trivial bug fixes. Test external behavior and contracts at the highest public seam rather than private helpers, using tiny hand-checked fixtures with independently worked-out expected values.

4. **Follow the spec; don't edit it.** If it can't be followed as written, stop and propose the exact edit per `CLAUDE.md` instead of coding around it.

5. **Review the diff (read-only).** Check findings under two separate axes—**`Spec`** (missing requirements, scope creep, contradictions with the spec) and **`DS Traps & Standards`** (the consulted `ds-playbook` phase failure modes, documented repo standards not caught by Ruff/`check_notebook.py`, human-unreadable single-line output dumps, and pre-baked conclusions about unrun code). For multi-file or high-stakes changes, you may delegate the read-only diff review to parallel subagents with fresh context; for small fixes, apply both axes directly in-context.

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
