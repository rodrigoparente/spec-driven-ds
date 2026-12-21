---
name: crisp-ml
description: "Companion CRISP-ML(Q) playbook (6 phases with risk-based QA) consulted inside brainstorm, spec, code, or report to sharpen ML framing, prep, modeling, QA, and monitoring. Never standalone or for non-ML work."
user-invocable: false
---

# CRISP-ML(Q) Playbook

Companion ML playbook for active workflow stages (`brainstorm`, `spec`, `code`, `report`) per `CLAUDE.md`—never standalone, and never overriding `specs/<NN-name>.md` or `user run` boundaries.

Skip this playbook for non-ML work. When ML applies, read **only the 1–2 phase references** relevant to the current task:

| Phase & Reference | Load when working on… | Typical workflow stages |
|---|---|---|
| `references/01-business-data.md` | Problem framing, feasibility, success bar, data/grain/label audit | `brainstorm`, early `spec`, `report` |
| `references/02-data-preparation.md` | Splits, leakage boundaries, cleaning, features, train/serving parity | `brainstorm`, `spec`, `code` |
| `references/03-model-engineering.md` | Baseline ladder, algorithm/loss choice, tuning budget, reproducibility | `brainstorm`, `spec`, `code` |
| `references/04-ml-qa.md` | Holdout validation, error slices, calibration, robustness, explainability | `brainstorm`, `spec`, `code`, `report` |
| `references/05-deployment.md` | Inference contracts, model bundles, parity checks, safe fallbacks | `brainstorm`, `spec`, `code` |
| `references/06-monitoring.md` | Scoring logs, input/prediction drift, staleness, retrain checks | `brainstorm`, `spec`, `code` |

## Cross-Phase Principles
- **Continuous risk-based QA:** Pair every phase decision with its top failure mode and a concrete check (`assert`, `pytest`, or `user run`) in `specs/<NN-name>.md`.
- **Iterate backward on gate failure:** If Phase 4 QA or Phase 6 monitoring misses requirements, diagnose upstream data, framing, or features before adding model complexity.
- **Earn complexity:** Benchmark a naive/heuristic baseline and a simple interpretable model before training complex architectures or ensembles.
