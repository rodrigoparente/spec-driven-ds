---
name: report
description: "Turns verified run outputs and inspected figures into a decision-first report in docs/reports/<NN-name>.md and closes out the spec on confirmation. Use for final summaries. Not for unrun code or raw triage (use diagnose)."
user-invocable: true
argument-hint: "[NN-name]"
---

# Report

Write a focused, scannable, decision-first memo from verified outputs in `docs/reports/<NN-name>.md`. Never report unrun code, uninspected figures, or numbers from memory.

## Process

1. **Inspect observed outputs and figures.** Read `specs/<NN-name>.md`, check `models/` / `data/` artifacts, and gather fresh evidence:
   - **Notebooks:** run `uv run --no-sync python .claude/tools/nb_summary.py notebooks/<NN-name>.ipynb`. If unrun or unsaved (`Ctrl+S`), stop and ask the user to run/save it first.
   - **`src/` modules, scripts, or apps:** run `uv run --no-sync pytest` (if `tests/` exists) and inspect user-shared outputs and `data/` logs.
   - **Visual figure inspection (mandatory):** call `Read` on every saved `docs/figures/<NN-name>_*.png` referenced or produced by the run before interpreting it.
   - Consult `.claude/skills/ds-playbook/references/05-evaluation-triage.md` (plus `01-problem-framing.md` and `08-experimentation.md` if recommending shadow/pilot/A/B validation) to verify denominators, CIs, behavioral checks, causal limits, and backward triage.
   - **Human-first check:** if the user hasn't shared their observations yet (including in a prior `diagnose` turn), ask one brief question (*"What stood out, surprised you, or felt off when you ran it?"*) and stop before drafting.

2. **Draft `docs/reports/<NN-name>.md`** from `assets/report-template.md` (~1–2 pages, no padding):
   - Lead with a clear decision verdict (`Deploy`, `Shadow / Parallel`, `Iterate`, or `Do Not Deploy`) in `## TL;DR`.
   - Document split hygiene honestly (label any touched holdout as *retrospective verification*) and pair every rate/lift with raw counts, exact denominators, and cluster-aware CIs (explicitly noting when CIs cross zero).
   - Pair compact comparison tables/charts with slice/error decomposition (plus paired decision flips when comparing policies), reproducible non-cherry-picked examples, equal-weight behavioral/epistemic caveats, and **Open Validations** split by owner (*Stakeholders/Product*, *Data/Engineering*, and *DS / Online validation prerequisites*).

3. **Verify every claim (and optional review).** Tie every number, lift, and figure takeaway to a source inspected this turn (`nb_summary.py`, `data/` log, `pytest`, or `Read` PNG) and strip anything unsupported. For high-stakes launch or stakeholder reports, optionally run the read-only `ds-reviewer` subagent (`.claude/agents/ds-reviewer.md`), passing the report path and the spec and outputs it cites, to audit epistemic humility and consistency.

4. **Optional `.docx` export** (only if requested; requires `uv sync --group docs`): `uv run --no-sync python .claude/skills/report/scripts/to_docx.py docs/reports/<NN-name>.md`. Markdown remains the source of truth.

## Handoff

Share the TL;DR verdict, key observations, and report path, and note that `.docx` export is available on request. Ask whether to iterate or close out; close out per `CLAUDE.md` only once the user confirms the spec is finished, then stop.
