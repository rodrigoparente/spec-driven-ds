---
name: report
description: "Turns observed run outputs into a scannable report in docs/reports/<NN-name>.md and closes out the spec on confirmation. Use when summarizing results or executed outputs. Not for unrun code or plans."
argument-hint: "[NN-name]"
---

# Report

Write a focused, scannable, verified report from observed outputs in `docs/reports/<NN-name>.md`. Never report unrun code or numbers from memory.

## Process

1. **Inspect observed outputs.** Read `specs/<NN-name>.md`, list `docs/figures/<NN-name>_*.png` and any `models/` artifacts, and check real outputs:
   - **Notebooks:** run `uv run --no-sync python .claude/tools/nb_summary.py notebooks/<NN-name>.ipynb`. If it shows missing or partial outputs: when figures or models for `<NN-name>` already exist, ask the user to save the notebook (`Ctrl+S`) in JupyterLab; otherwise stop and ask them to run it first.
   - **`src/` modules, scripts, or apps:** run `uv run --no-sync pytest` (if `tests/` exists) and review user-shared outputs, `data/` logs/metrics, and `docs/figures/`.
   - For DS/ML work, consult `.claude/skills/ds-playbook/references/05-evaluation-triage.md` (plus `01-problem-framing.md` for business/proxy fit) to check holdout, slice, calibration, and causal caveats and use the backward-iteration triage table to ground `Next Steps`.
   - **Human-first check:** If the user hasn't already shared their reaction to the run, ask one brief question (*"What stood out, surprised you, or felt off when you ran it?"*) and stop before drafting—so the report builds on and stress-tests their read instead of replacing it. If they already shared observations, proceed directly.

2. **Draft `docs/reports/<NN-name>.md`** from `assets/report-template.md` (~1–2 pages, no padding). Follow the template's structure: decision-first TL;DR, compact tables/charts for numbers (never re-narrated in prose), and short interpretive paragraphs covering *why/how*, *why not*, caveats given equal weight to wins, and honest limits on causal claims. Compare outcomes directly against the spec's `Success criteria` and `## Checks`, pairing relative figures with raw counts.

3. **Verify every claim.** Tie every number, lift, and comparison to a source read this turn (e.g., a `nb_summary.py` cell, `data/` log, or chart) and remove anything unsupported.

4. **Optional `.docx` export** (only if requested; needs `uv sync --group docs`): `uv run --no-sync python .claude/skills/report/scripts/to_docx.py docs/reports/<NN-name>.md`. Markdown stays the source of truth.

## Handoff

Share the TL;DR, key observations, and report path, and note that `.docx` export is available on request. Ask whether to iterate or close out; close out per `CLAUDE.md` only once the user confirms the spec is finished, then stop.
