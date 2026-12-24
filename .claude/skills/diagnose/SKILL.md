---
name: diagnose
description: "Post-run triage: reads nb_summary.py/pytest outputs, inspects saved PNGs, maps anomalies or misses upstream via ds-playbook, and routes next steps. Use after a run. Not for unrun code or final memos (use report)."
user-invocable: true
argument-hint: "[NN-name]"
---

# Diagnose

Inspect executed run outputs and saved figures, catch anomalies and upstream traps early, and decide the highest-leverage next step before writing a final `report` or coding more complexity.

## Process

1. **Inspect executed outputs and saved figures.** Read `specs/<NN-name>.md` and `specs/context.md` (if present), then gather fresh observed evidence:
   - **Notebooks:** run `uv run --no-sync python .claude/tools/nb_summary.py notebooks/<NN-name>.ipynb` (use `--errors-only` or `--cell START:END` for dense outputs). If unrun or partially saved while figures/models exist, ask the user to run/save (`Ctrl+S`) in JupyterLab and stop.
   - **`src/` modules/scripts:** run `uv run --no-sync pytest` (if `tests/` exists) and inspect shared `data/` run logs/metrics.
   - **Visual figure inspection (mandatory):** for every saved figure listed (e.g., `docs/figures/<NN-name>_*.png`), call `Read` on the PNG to inspect distributions, residual/error patterns, calibration curves, unexpected caps/spikes, or broken axes/labels directly.
   - Never fabricate or extrapolate metrics, counts, or visual patterns you did not read this turn.

2. **Human-first check.** If the user has not already shared their read on the run, ask one brief question (*"What stood out, surprised you, or felt off when you ran it?"*) and **stop** before presenting your diagnosis—so triage builds on their observation. If they already shared observations (or explicitly asked for a post-run notebook narrative pass), proceed directly.

3. **Triage & diagnose.** Consult `.claude/skills/ds-playbook/references/05-evaluation-triage.md` (plus `02-data-audit.md`, `01-problem-framing.md`, or `08-experimentation.md` as relevant) and synthesize a crisp **Run Diagnosis**:
   - **Verdict vs. Hypotheses & `## Checks`:** status of `H1..Hk` and `user run` checks with raw counts, exact denominators, and uncertainty/CIs where available.
   - **Anomalies & Mechanisms:** surface unexpected caps/spikes, composition shifts, residual/calibration gaps, slice disparities, outlier concentration, behavioral/robustness failures, or plot issues spotted in outputs or PNGs.
   - **Backward-Iteration Triage:** map any miss or surprise to the responsible upstream phase (Framing / Data Audit / Data Prep / Modeling / Calibration & Decisioning) before suggesting tuning.
   - **Next-Move Options:** propose concrete next paths on clear grounds:
     - *(a) Follow-up probe / spec edit:* propose exact `Section: old → new` edit in chat (per `CLAUDE.md`) to investigate an anomaly or fix an assumption.
     - *(b) Post-run notebook narrative pass (on request only):* enrich markdown cells in `notebooks/py/<NN-name>.py` with verified observed interpretations and a post-run synthesis table—**editing markdown cells only** (never touch code cells so `check_notebook.py` / `jupytext --sync` preserves `.ipynb` execution outputs), tying every number/claim to `nb_summary.py` or inspected PNGs.
     - *(c) Reframe (`brainstorm`), next phase (`spec`), or closeout memo (`report`)*—never auto-chain without user confirmation.

## Handoff

- **Default (diagnostic triage):** share the **Run Diagnosis** and concrete next-move options in chat, then stop.
- **Post-run notebook narrative pass (only when requested):** verify every annotated number against `nb_summary.py` and inspected PNGs, run `uv run --no-sync python .claude/tools/check_notebook.py notebooks/py/<NN-name>.py` (confirm clean sync without wiping outputs), summarize annotated sections, and stop.
