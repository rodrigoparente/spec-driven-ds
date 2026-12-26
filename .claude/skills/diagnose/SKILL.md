---
name: diagnose
description: "Post-run triage: reads nb_summary.py/pytest outputs, inspects saved PNGs, maps anomalies upstream via ml-playbook, and routes next steps. Use after a run. Not for unrun code or final memos (use report)."
user-invocable: true
argument-hint: "[NN-name]"
---

# Diagnose

Inspect executed run outputs and saved figures, catch anomalies and upstream traps early, and route the highest-leverage next step before writing a `report` or coding more complexity.

## Process

1. **Inspect executed outputs and saved figures.** Read `specs/<NN-name>.md` and `specs/context.md` (if present), then gather fresh observed evidence:
   - **Notebooks:** run `uv run --no-sync python .claude/tools/nb_summary.py notebooks/<NN-name>.ipynb` (use `--errors-only` or `--cell START:END` for dense outputs). If unrun or unsaved while figures/models exist, ask the user to run/save (`Ctrl+S`) in JupyterLab and stop.
   - **`src/` modules/scripts:** run `uv run --no-sync pytest` (if `tests/` exists) and inspect shared `data/` run logs/metrics.
   - **Visual figure inspection (mandatory):** call `Read` on every saved `docs/figures/<NN-name>_*.png` to inspect distributions, residuals, calibration, caps/spikes, and axes/labels directly.
   - Never fabricate or extrapolate metrics, counts, or visual patterns not read this turn.

2. **Human-first check.** If the user has not shared their read on the run yet, ask one brief question (*"What stood out, surprised you, or felt off when you ran it?"*) and **stop** before presenting the diagnosis. If they already shared observations (or explicitly asked for a post-run notebook narrative pass), proceed directly.

3. **Triage & diagnose.** Consult the relevant `ml-playbook` cards (`.claude/skills/ml-playbook/SKILL.md`: typically `05-evaluation-triage.md`, plus `01`/`02`/`06` for analytical runs or `08`/`09` for execution, parity, or monitoring failures) and deliver a crisp **Run Diagnosis**:
   - **Verdict vs. `H#`/`AC#` & `## Checks`:** status with raw counts, exact denominators, and uncertainty/CIs where available.
   - **Anomalies & Mechanisms:** caps/spikes, composition shifts, residual/calibration gaps, slice disparities, outlier concentration, behavioral/contract failures, or plot issues observed in outputs/PNGs.
   - **Backward-Iteration Triage:** map any miss or surprise to the responsible upstream `ml-playbook` card before suggesting tuning or rewrites.
   - **Next-Move Options:**
     - *(a) Follow-up probe / spec edit:* propose exact `Section: old → new` in chat (per `CLAUDE.md`).
     - *(b) Post-run notebook narrative pass (on request only):* enrich markdown cells in `notebooks/py/<NN-name>.py` with verified interpretations and a synthesis table—**markdown cells only** (never edit code cells so `.ipynb` outputs stay intact), tying every number to `nb_summary.py` or inspected PNGs.
     - *(c) Reframe (`brainstorm`), next spec (`spec`), or decision memo (`report`)*—never auto-chain.

## Handoff

- **Default (triage):** share the **Run Diagnosis** and concrete next-move options in chat, then stop.
- **Post-run notebook narrative pass (only when requested):** verify every number against `nb_summary.py` and inspected PNGs, run `uv run --no-sync python .claude/tools/check_notebook.py notebooks/py/<NN-name>.py` (confirm clean sync without wiping outputs), summarize annotated sections, and stop.
