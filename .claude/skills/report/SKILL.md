---
name: report
description: "Turns observed run outputs into a focused, scannable report in docs/reports/<NN-name>.md and closes out the spec once the user confirms. Use when asked to summarize results, analyze executed outputs, or write up findings. Not for unrun code or pre-execution plans."
argument-hint: "[NN-name]"
---

# Report

Write a focused, scannable, verified report from observed outputs in `docs/reports/<NN-name>.md`. Never report unrun code or numbers from memory.

## Process

1. **Inspect observed outputs.** Read `specs/<NN-name>.md`, list `docs/figures/<NN-name>_*.png` and any `models/` artifacts, and check real outputs:
   - **Notebooks:** run `uv run --no-sync python .claude/tools/nb_summary.py notebooks/<NN-name>.ipynb`. If it shows missing or partial outputs: when figures or models for `<NN-name>` already exist, ask the user to save the notebook (`Ctrl+S`) in JupyterLab; otherwise stop and ask them to run it first.
   - **`src/` modules, scripts, or apps:** run `uv run --no-sync pytest` (if `tests/` exists) and review user-shared outputs, `data/` logs/metrics, and `docs/figures/`.
   - For ML work, consult `crisp-ml` (Phase 4 QA and Phase 1 business criteria) for missing caveats or acceptance gaps.
   - **Human-first check:** If the user hasn't already shared their reaction to the run, ask one brief question (*"What stood out, surprised you, or felt off when you ran it?"*) and stop before drafting—so the report builds on and stress-tests their read instead of replacing it. If they already shared observations, proceed directly.

2. **Draft `docs/reports/<NN-name>.md`** from `assets/report-template.md` as a tight explanatory memo (~1–2 pages, without padding):
   - **Format follows job (scannable spine + interpretive prose):** Put structured facts—headline verdict points, setup parameters, metrics, caveats, and next steps—in compact tables or tight bullets. Let tables and charts carry the numbers—don't repeat them in prose. Spend the prose budget (short 2–4 sentence paragraphs) on **why and how**: the mechanism in the data or model that produced the observed pattern, *why* alternative explanations or approaches were ruled out (*why not*), and what trade-offs or error modes mean for the decision.
   - **Decision-first TL;DR:** Open with a 1-sentence verdict followed by 2–3 tight bullets: headline evidence (metric vs. baseline, raw counts, or deliverable status), main caveat, and recommended next step.
   - **Honest, interpretive analysis:** Compare directly against the spec's `Success criteria` and `## Checks` and state plainly when a target was not met. Pair relative figures with raw counts, give caveats equal weight to wins, separate observed patterns from causal claims, and flag uncertainty or guesses plainly.
   - **Concise visual & table takeaways:** Keep tables compact and embed saved charts as `../figures/<NN-name>_<what>.png`. Follow each table or figure with 1–3 sentences highlighting the non-obvious mechanism and *why* it matters—do not surround visuals with prose or narrate every row.

3. **Verify every claim.** Tie every number, lift, and comparison to a source read this turn (e.g., a `nb_summary.py` cell, `data/` log, or chart) and remove anything unsupported.

4. **Optional `.docx` export** (only if requested; needs `uv sync --group docs`): `uv run --no-sync python .claude/skills/report/scripts/to_docx.py docs/reports/<NN-name>.md`. Markdown stays the source of truth.

## Handoff

Share the TL;DR, key observations, and report path, and note that `.docx` export is available on request. Ask whether to iterate or close out; close out per `CLAUDE.md` only once the user confirms the spec is finished, then stop.
