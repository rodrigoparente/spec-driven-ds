---
name: ds-playbook
description: "Companion DS/ML playbook (7 phases: framing, data audit/prep, modeling, QA & error triage, deployment, monitoring) consulted inside brainstorm, spec, code, or report. Never standalone."
user-invocable: false
---

# DS & ML Playbook

Companion methodology playbook for analytical and ML work consulted inside active workflow stages (`brainstorm`, `spec`, `code`, `report`) per `CLAUDE.md`.

Skip for pure software or infrastructure chores. Never run standalone, replace a workflow skill, add its own handoff, or override `specs/<NN-name>.md` or `user run` boundaries. Load **only the 1–2 phase references** relevant to the current task:

| Phase & Reference | Load when working on… | Typical workflow stages |
|---|---|---|
| `references/01-problem-framing.md` | ML vs. non-ML gate, automation vs. augmentation, outcome→goal→formulation, proxy labels, metrics & error costs | `brainstorm` (1, 3), `spec`, `report` |
| `references/02-data-audit.md` | Grain, decision-time availability, label maturity/censoring, selection bias, signal/predictive power, analytics denominators | `brainstorm` (2), early `spec`, `code` |
| `references/03-data-preparation.md` | Structure-matched splits, leakage boundaries, fit-on-train-only, validated joins, snapshots, train/serving parity | `brainstorm` (2–3), `spec`, `code` |
| `references/04-modeling.md` | Baseline ladder (heuristic → simple end-to-end → domain default), loss vs. decisioning, locked CV/budget, bundles | `brainstorm` (3–4), `spec`, `code` |
| `references/05-evaluation-triage.md` | Holdout validation, slice & error-category audit, calibration, robustness/explainability, backward-iteration triage | `brainstorm` (3), `spec`, `code`, `report` |
| `references/06-deployment.md` | Inference contracts, versioned bundles, parity checks, boundary validation & safe fallbacks, shadow/idempotent runs | `brainstorm` (3), `spec`, `code` |
| `references/07-monitoring.md` | Input/score/ground-truth & proxy drift, scoring logs, halt-on-corrupt-feed, retrain QA gates, feedback loops | `brainstorm` (3), `spec`, `code` |

## Cross-Phase Principles

- **Earn ML & earn complexity:** Test non-ML, heuristic, or analytics levers first; when ML is warranted, ship a naive/heuristic benchmark and a simple end-to-end model before complex architectures or ensembles.
- **Continuous risk-based QA:** Pair every phase decision with its top failure mode and a concrete check (`assert`, `pytest`, or `user run`) in `specs/<NN-name>.md`.
- **Data-centric backward iteration:** When evaluation or monitoring misses a gate, inspect error slices and failure categories to route back to the responsible upstream phase (framing, data/labels, prep, modeling, or thresholding) before tuning models.
