---
name: code
description: "Implements or fixes code in notebooks/, src/, or tests/ against an approved spec, then verifies with Ruff, pytest, and DS diff review. Use for approved specs or non-trivial bugs. Not for drafting specs or post-run triage."
user-invocable: true
argument-hint: "[NN-name]"
---

# Code

Implement or fix code for `specs/<NN-name>.md` as clean, reproducible, verifiable code (Python by default, or the language set in the spec), following `CLAUDE.md`.

## Process

1. **Check the gate and load context.**
   - New work needs an approved spec (apply a just-given approval per `CLAUDE.md` first).
   - Read `specs/context.md` (if present), the spec, target files, and prior outputs (`nb_summary.py`, `data/` logs).
   - Consult 1–2 relevant phase references in `.claude/skills/ds-playbook/references/` (`02`–`08`; index in `.claude/skills/ds-playbook/SKILL.md`) for implementation guardrails and trap checks.

2. **Implement simply, reproducibly, and in scope.** Write flat, direct code that serves the spec's hypotheses and checks—every transform, metric, or figure must trace to an explicit intent in the spec (propose unrequested extras in chat rather than sneaking them in). No speculative abstractions; handle errors only at I/O or schema boundaries and never swallow them (`except Exception: pass`).
   - **Packages & top setup:** install spec-approved `Packages:` via `uv add <pkg>` first (hand off if blocked; re-run `uv sync --group docs` if `docs` tools are installed). Pin config, `SEED`, and `ROOT`-anchored paths (`DATA`, `MODELS`, `FIGURES`) at the top.
   - **Shared ruler & join/leakage discipline:**
     - Put shared metric, threshold/tie-break (where applicable), bootstrap, and transform helpers at the top (or in `src/` when reused across 2+ files) so every baseline and model uses the exact same evaluation ruler.
     - Always pass `validate=` on `.merge()` and `direction="backward"` on `merge_asof()`, followed by row-count and key/value integrity `assert`s.
     - Whenever building temporal/historical features, include an executable **future-target perturbation test** (flip binary targets or permute/corrupt continuous targets at `t >= current` and assert features at `t` stay bit-identical).
     - Apply scope/eligibility filtering *before* computing population- or group-relative transforms when scoped, and pick concrete inspection cases reproducibly (e.g., seeded sample, worst-error slice, or deterministic sorted ID) rather than cherry-picking.
   - **Figures:** save to `FIGURES / f"{NAME}_<what>.png"` **before** `plt.show()` (`dpi=150, bbox_inches="tight"`), with descriptive titles/subtitles showing the denominator or sample size, axis labels with units, legends, baseline/zero reference lines, log scales for heavy tails, and matched axes across side-by-side panels.
   - **Notebooks** (`notebooks/py/<NN-name>.py`): start from `assets/skeleton.py`.
     - **Question-driven, forward-looking markdown:** use question-framed section headings (`## N. <Question from spec>`). Open each section with the question, a 1-line intuition or concrete mini-case when introducing a formula/transform, the exact denominator & split scope, and what signal or check to look for—**strictly zero pre-baked findings or conclusions about unrun outputs** (post-run interpretations belong in `diagnose` or `report`).
     - **Focused cells & scannable outputs:** one logical step/diagnostic per code cell; prefer `display(df.round(...))` with explicit column names and bounded slices over cramped single-line `print(...)` dumps. List third-party pip packages in cell 1 (`# # %pip install -q ...`).
   - **`src/`:** reusable logic in importable modules; thin CLI/app entrypoints with cleanly grouped, rounded outputs and units/raw counts.

3. **Test with high signal, low volume.**
   - **Notebooks:** inline `assert`s (data contracts, anti-leakage, behavioral/sanity checks) plus `check_notebook.py`.
   - **`src/`:** focused tests in `tests/test_<name>.py` at the highest public seam using tiny hand-checked fixtures, covering behavioral/determinism/row-order/boundary-failure checks (and regression tests for bug fixes).

4. **Follow the spec; don't edit it.** If an assumption breaks (missing column, anomaly, better approach), stop and propose the exact spec edit per `CLAUDE.md` rather than coding around it.

5. **Review the diff (read-only).** Audit changes across two axes—**`Spec`** (missing steps/checks, scope creep, contradictions) and **`DS Traps & Epistemic Hygiene`** (consulted `ds-playbook` failure modes, `merge` without `validate=`, missing anti-leakage or behavioral assertions, inconsistent rulers, cherry-picked examples, unreadable output dumps, pre-baked conclusions on unrun cells). For multi-file, modeling, or evaluation specs, delegate this read-only review to the `ds-reviewer` subagent (`.claude/agents/ds-reviewer.md`), passing the spec path and changed files.

6. **Verify after the final edit (never run entrypoints).** For Python:
   - `uv run --no-sync python .claude/tools/check_notebook.py notebooks/py/<NN-name>.py` (when notebooks exist — fix errors, review `WARNING:` lines)
   - `uv run --no-sync ruff check && uv run --no-sync ruff format --check`
   - `uv run --no-sync pytest` (full suite, when `tests/` exists)
   Read full output; trace root causes before fixing (if 2–3 targeted fixes fail, stop and share the issue).

## Handoff

Reply with four parts, then stop:
1. **Changes & judgment calls:** changed files, 2–4 tight bullets on *how* the core logic works, plus non-trivial micro-decisions, *why not* alternatives, and cost if wrong.
2. **Checks:** walk every item in `specs/<NN-name>.md`'s `## Checks` — ✅ verified (how), ⏳ needs `user run`, ❌ not done, or ⚠️ blocked.
3. **Verification:** exact commands run after the final edit and their observed results.
4. **Run command:** exact command for the user (`uv run jupyter lab` or `uv run python -m src.<script>`), prefixed with `uv add <pkg> && ` if approved packages couldn't be installed here.
