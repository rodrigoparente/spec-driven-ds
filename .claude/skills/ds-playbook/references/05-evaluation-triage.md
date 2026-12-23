# Phase 5: Evaluation, QA & Backward Triage

Verify generalization, behavioral robustness, and uncertainty on unseen data — and route failures to the right upstream phase before tuning or recommending deployment.

## Traps & Framing

- **Single-use holdout & dependence-aware uncertainty:** Evaluate the frozen test set once after model, features, and rules are locked (never tune on holdout; label any revisited holdout as *retrospective*). Report paired differences with **cluster/block bootstrap CIs** at the true independent unit (e.g., user, item, group, or time block keeping repeated observations and comparators paired) alongside raw counts — and state explicitly that exploratory CIs crossing zero do not prove equivalence.
- **Slice & error decomposition & reproducible case inspection:** Break down residuals, confusion categories, or metric deltas across key slices, worst cohorts, and top-K outlier concentration (plus paired win/loss/tie flips and secondary guardrail impact when comparing policies/rankings). Pick inspection examples **reproducibly** (seeded sample, worst-error slice, or sorted ID), never cherry-picked.
- **Behavioral, coherence & robustness checks:** Offline metrics alone miss operational traps. Select checks matched to the task:
  - *Directional & invariance:* Verify monotonicity under clearly favorable/unfavorable feature shifts and invariance to semantically equivalent input reformulations where domain semantics require it.
  - *Operational fragility:* Test label-maturity lag (drop/delay recent labels), cold-start or missing-enrichment masking, OOD/boundary inputs, and row-order determinism.
  - *Paradigm-specific checks (as applicable):* Dominance and decoy (IIA) stability for ranking/choice sets; horizon & seasonal stability for forecasting; prompt/paraphrase robustness for NLP/LLM; confounding sensitivity for causal inference.
- **Calibration, explainability & honest launch gate:** Check reliability curves + Brier/ECE whenever probabilities drive decisions (fit Platt/isotonic on validation only). State explicitly that SHAP/permutation attributions are correlational, not causal. An offline win justifies **shadow/parallel evaluation**, not immediate rollout, if behavioral, freshness, or causal gaps remain.

## Backward-Iteration Triage

| Observed symptom | Upstream phase to revisit |
|---|---|
| Offline metric improves, but business KPI, behavioral sanity, or actionability fails | **Phase 1 (Framing):** revisit decision unit, target/proxy, or policy guardrails. |
| Top errors show noisy/censored labels, point-in-time provenance flaws, or structural nulls | **Phase 2 (Data Audit):** fix provenance quarantine, maturity window, or denominators. |
| Large train/val gap, fold instability, scope/filter-order mismatch, or fragile feature scaling | **Phase 3 (Data Prep):** fix scope-before-transform, leakage, or fragile transforms. |
| Train and val both weak on clean labels with verified signal | **Phase 4 (Modeling):** engineer stronger domain features first, then capacity/loss. |
| Strong ranking/AUC but poor thresholded precision/recall or miscalibrated scores | **Phase 4–5 (Calibration & Decisioning):** post-hoc calibration, cost threshold, or abstention. |

## Spec Checks

- Held-out / dev windows report raw counts, denominators, and cluster-paired CIs (`user run`)
- Slice/error decomposition, guardrail metrics, and reproducible error examples logged (`user run`)
- Relevant behavioral & robustness stress tests (directional/invariance, lag, cold-start, task-specific) pass or risk-quantified (`pytest` / `user run`)
- Inference outputs pass finite, bounds, row-order determinism, and malformed-payload checks (`pytest`)
- Calibration curve and Brier/ECE logged when probabilities drive decisions (`user run`)
