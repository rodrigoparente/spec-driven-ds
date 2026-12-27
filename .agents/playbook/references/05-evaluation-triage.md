# 05 — Evaluation, QA & Backward Triage

Verify generalization, behavioral robustness, and uncertainty on unseen data—and route failures to the right upstream card before tuning or recommending launch.

## Key Questions

- **Shared ruler & disqualifiers:** Which primary metric + denominator, guardrails, threshold/tie-break rule, and uncertainty method judge all comparators? Which behavioral/robustness failure disqualifies a model even if offline metrics win?
- **Slices & errors:** Where do errors or metric deltas concentrate across key slices, worst cohorts, and top-K outliers?
- **Launch readiness:** Does the evidence support `Iterate`, `Shadow / Parallel`, `Deploy`, or `Do Not Deploy`—and what causal/freshness/behavioral gaps remain?

## Standards & Traps

- **Single-use holdout & dependence-aware CIs:** Evaluate the frozen test set once after locking features, models, and rules (label any revisited holdout as *retrospective*). Report paired differences with **cluster/block bootstrap CIs** at the true independent unit (user, item, group, or time block) alongside raw counts and denominators—CIs crossing zero do **not** prove equivalence.
- **Slice/error decomposition & reproducible cases:** Break down residuals, confusion categories, or metric deltas across key slices, worst cohorts, top-K outlier concentration, and paired win/loss/tie flips. Inspect concrete cases reproducibly (seeded sample, worst-error slice, or sorted ID), never cherry-picked.
- **Behavioral, coherence & robustness checks:**
  - *Directional & invariance:* Verify monotonicity under favorable/unfavorable shifts and invariance to semantically equivalent reformulations.
  - *Operational fragility:* Test label-maturity lag, cold-start/missing-enrichment masking, OOD/boundary inputs, and row-order determinism.
  - *Paradigm-specific (as applicable):* Dominance and decoy (IIA) stability for ranking/choice; horizon & seasonal stability for forecasting; prompt/paraphrase robustness for NLP/LLM; confounding sensitivity for causal inference.
- **Calibration, explainability & honest launch gate:** Log reliability curves + Brier/ECE whenever probabilities drive decisions (fit Platt/isotonic on validation only). State that SHAP/permutation attributions are correlational, not causal. An offline win justifies **shadow/parallel evaluation**, not direct rollout, when behavioral, freshness, or causal gaps remain.

| Observed symptom | Upstream card to revisit |
|---|---|
| Offline metric improves, but business KPI, behavioral sanity, or actionability fails | `01-problem-framing.md` — revisit decision unit, target/proxy, or policy guardrails |
| Top errors show noisy/censored labels, provenance flaws, or structural nulls | `02-data-audit.md` — fix provenance quarantine, maturity window, or denominators |
| Large train/val gap, fold instability, filter-order bug, or fragile scaling | `03-data-preparation.md` — fix scope-before-transform, leakage, or transforms |
| Train and val both weak on clean labels with verified signal | `04-modeling.md` — stronger domain features first, then capacity/loss |
| Strong ranking/AUC but poor precision/recall or miscalibrated scores | `04-modeling.md` / `05-evaluation-triage.md` — calibration, cost threshold, or abstention |

## Spec & Checks

- Held-out/dev windows report raw counts, exact denominators, and cluster-paired CIs (`user run`)
- Slice/error decomposition, guardrails, paired flips, and reproducible error examples logged (`user run`)
- Relevant behavioral & robustness stress tests (directional/invariance, lag, cold-start, task-specific) pass or risk-quantified (`pytest` / `user run`)
- Inference outputs pass finite, bounds, row-order determinism, and malformed-payload checks (`pytest`)
- Calibration curve and Brier/ECE logged when probabilities drive decisions (`user run`)
