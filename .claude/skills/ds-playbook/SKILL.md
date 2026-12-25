---
name: ds-playbook
description: "Companion DS/ML playbook (8 phases: framing, data audit, prep, modeling, eval/triage, deploy, monitor, experimentation) consulted inside brainstorm, spec, code, diagnose, or report. Not for standalone use."
user-invocable: false
---

# DS & ML Playbook

Companion methodology playbook for analytical and ML work consulted inside active workflow stages (`brainstorm`, `spec`, `code`, `diagnose`, `report`) per `CLAUDE.md`.

Skip for pure software or infrastructure chores. Never run standalone, replace a workflow skill, add its own handoff, or override `specs/<NN-name>.md` or `user run` boundaries. Load **only the 1–2 phase references** relevant to the current task:

| Phase & Reference | Load when working on… | Typical workflow stages |
|---|---|---|
| `references/01-problem-framing.md` | ML vs. non-ML gate, decision unit & scope, proxy labels, exposure bias, error costs, ownership split | `brainstorm` (analysis, modeling, experiment), `spec`, `diagnose`, `report` |
| `references/02-data-audit.md` | Discovery quarantine, grain, point-in-time provenance, target balance, Simpson's paradox, denominators | `brainstorm` (analysis, modeling), early `spec`, `code`, `diagnose` |
| `references/03-data-preparation.md` | Structure splits, anti-leakage proof, scope-before-transform, cold-start priors, robust scaling, parity | `brainstorm` (modeling), `spec`, `code` |
| `references/04-modeling.md` | Baseline ladder, information vs. complexity isolation, tuning skepticism, ablations, policy guardrails | `brainstorm` (modeling), `spec`, `code` |
| `references/05-evaluation-triage.md` | Paired block uncertainty, slice/error decomposition, behavioral robustness QA, launch gate, backward triage | `brainstorm` (modeling, fix), `spec`, `code`, `diagnose`, `report` |
| `references/06-deployment.md` | Versioned bundles, parity checks, corrupt-input halt vs. safe fallback, freshness, shadow runs | `brainstorm` (pipeline, serving), `spec`, `code` |
| `references/07-monitoring.md` | Expected structural shift vs. real drift, layered alerts, failure isolation, retrain gates, feedback loops | `brainstorm` (pipeline, serving), `spec`, `code`, `diagnose` |
| `references/08-experimentation.md` | Online A/B design, randomization unit, denominators, power/MDE, interference/SRM, rollout criteria | `brainstorm` (experiment), `spec`, `code`, `diagnose`, `report` |

## Cross-Phase Principles

- **Earn ML & earn complexity:** Test non-ML, heuristic, or analytics levers first; isolate *information value* from *algorithm complexity* on the identical feature set before upgrading models.
- **Forensic skepticism & epistemic honesty:** Verify temporal provenance before trusting labels or historical fields, quarantine holdouts, pair every rate with raw counts and explicit denominators, and separate offline association from causal lift.
- **Continuous risk-based QA:** Pair every modeling or pipeline decision with its top failure modes (leakage, behavioral fragility, lag, cold-start) and executable checks (`assert`, `pytest`, or `user run`) in `specs/<NN-name>.md`.
- **Data-centric backward iteration:** When evaluation, diagnostics, or monitoring misses a gate, inspect error slices and failure categories to route back to the responsible upstream phase before tuning models.
