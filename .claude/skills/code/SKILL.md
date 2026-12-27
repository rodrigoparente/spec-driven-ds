---
name: code
description: "Implements or fixes code against an approved spec step by step, then verifies with Ruff, pytest, AST checks, and diff audit. Use for approved specs or non-trivial bugs. Not for drafting specs or reports."
user-invocable: true
argument-hint: "[NN-name]"
---

# Code

Implement or fix code for `specs/<NN-name>.md` cleanly, reproducibly, and strictly in scope (Python by default, or the language set in the spec).

## Process

1. **Check the gate & load context.**
   - New work needs an `approved` spec (apply a just-given approval per `CLAUDE.md` first).
   - Read `specs/context.md` (if present), the spec, target files and callers (suggest `/code-graph` if multi-module flow is unclear), and prior outputs (`nb_summary.py`, `data/` logs).
   - Consult `.claude/skills/ml-playbook/SKILL.md` for whichever cards apply (typically 1–3; skip irrelevant ones).
   - If the spec touches a notebook, read `references/notebooks.md`.
   - Map `Approach` step → files to touch → `## Checks` item(s) in 3–8 short lines in chat before editing.

2. **Implement step by step, in scope.**
   - Install spec-approved `Packages:` first per `CLAUDE.md` Execution Boundaries.
   - Work one `Approach` step at a time, running its quickest relevant check (`pytest`, `ruff`, `check_notebook.py`, or `ast_checks.py`) before moving on; stop after 2–3 failed fixes on the same issue.
   - *Notebooks:* follow `references/notebooks.md` and `assets/skeleton.py`.
   - *Bug fixes:* reproduce first via a focused `pytest` or isolated check on small inputs (if reproducing requires running a full project entrypoint, hand off as `user run` per `CLAUDE.md`); fix the root cause (no blanket `fillna(0)` / `dropna()` patches); add a regression test when practical.
   - *AST checks:* `.claude/hooks/post_edit.py` runs Ruff and `.claude/tools/ast_checks.py` automatically on edits; suppress genuine non-pandas or intentional logging-timestamp false positives inline with `# ast-checks: ignore`.

3. **Verify proportionally to `## Checks`.** Add or update focused tests in `tests/test_<name>.py` (for `src/`) and inline `assert`s (for notebooks) tied directly to `## Checks`.

4. **Follow the spec; do not edit it.** If an assumption or contract breaks (missing column, anomaly, better approach), stop and propose the exact spec edit per `CLAUDE.md`. If it invalidates the direction itself, suggest `/brainstorm`.

5. **Diff self-audit.** Audit `git diff` read-only against the spec, `## Standards`, and active `ml-playbook` cards. For high-stakes modeling, evaluation, or serving changes, note in the handoff that `/review` is available for an isolated read-only audit.

6. **Run final static checks (never run entrypoints):**
   - `uv run --no-sync python .claude/tools/check_notebook.py notebooks/py/<NN-name>.py` (when notebooks exist — fix errors, review `WARNING:` lines)
   - `uv run --no-sync python .claude/tools/ast_checks.py src` (when `src/` exists — fix warnings or justify with `# ast-checks: ignore`)
   - `uv run --no-sync ruff check && uv run --no-sync ruff format --check`
   - `uv run --no-sync pytest` (when `tests/` exists)
   Read full output and fix root causes (stop after 2–3 failed attempts on the same issue).

## Standards

- **Separate pure logic from I/O:** Keep reusable transforms, validation, scoring, and domain logic importable in `src/` (testable on tiny fixtures) and keep CLI, job, and app entrypoints thin.
- **Simple, direct code:** Favor flat control flow and small single-purpose functions over deep nesting or premature abstractions. Reuse existing repo patterns; avoid speculative config knobs, unused parameters, and dead code.
- **Explicit boundaries & error handling:** Add type hints on public functions. Validate untrusted inputs at boundaries and fail loudly with clear errors (or explicit spec-approved fallbacks). Never silently swallow exceptions or coerce bad values to defaults, and skip redundant defensive clutter inside already-validated internals.
- **Readable, scoped diffs:** Use clear domain names aligned with `specs/context.md` `Glossary` (if present). Comment *why* (invariants, non-obvious edge cases) rather than *what*, and touch only what the spec requires (park unrelated refactors in chat).
- **High-signal tests:** Test behavior and contracts at public seams (happy path, boundary/empty/bad inputs, determinism/idempotency/parity) with small deterministic fixtures rather than fragile internal mocks. On bug fixes, write a failing repro test first when practical.

## Handoff

Reply with four parts (keep concise on small bug fixes), then stop:
1. **Changes & judgment calls:** changed files, 2–4 tight bullets on *how* the core logic works, non-trivial micro-decisions, *why not* alternatives, and cost if wrong.
2. **Checks:** every `## Checks` item — ✅ verified (how), ⏳ needs `user run`, ❌ not done, or ⚠️ blocked (include before/after status for bug fixes).
3. **Verification:** exact commands run after the final edit and observed results.
4. **Run command:** exact command for the user (`uv run jupyter lab` or `uv run python -m src.<script>`), prefixed with `uv add <pkg> && ` if approved packages could not be installed here.
