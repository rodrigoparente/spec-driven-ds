# Phase 5: Evaluation, QA & Backward Triage

Verify generalization, behavioral coherence, and uncertainty on unseen data — and route failures to the right upstream phase before tuning or recommending deployment.

## Traps & Framing

- **Single-use holdout & dependence-aware uncertainty:** Evaluate the frozen test set once after model, features, and rules are locked (never tune on holdout; label any revisited holdout as *retrospective*). Report paired differences with **cluster/block bootstrap CIs** at the true independent unit (e.g., entity/item keeping periods and comparators paired) alongside raw counts — and state explicitly that exploratory CIs crossing zero do not prove equivalence.
- **Mechanistic swap/error decomposition & unbiased case inspection:** Decompose changed decisions into paired win/loss/tie counts, secondary cost/quality impact, and top-K/slice concentration (checking whether an average delta is driven by a few outliers or subgroup mismatches). When inspecting individual disputes or errors, select examples **deterministically** (e.g., first sorted ID matching each condition), never cherry-picked.
- **Behavioral, coherence & adversarial stress tests:** Offline accuracy/AUC/NDCG alone misses operational traps. Run relevant stress tests before launch:
  - *Monotonicity:* Does improving a clearly favorable feature (e.g., lower cost, lower risk) ever *hurt* the predicted score/rank?
  - *Dominance / sanity:* Does the model pick options strictly dominated on core criteria, and why?
  - *Gaming / relabeling invariance:* Can splitting or relabeling equivalent components (e.g., splitting a total into sub-components) flip decisions?
  - *Decoy / IIA stability:* Does adding an irrelevant inferior option flip winners?
  - *Operational fragility:* Simulate label-maturity lag (drop latest period), cold-start / missing-feed masking, and row-order permutation.
- **Calibration, explainability & honest launch gate:** Check reliability curves + Brier/ECE whenever probabilities drive decisions (fit Platt/isotonic on validation only). State explicitly that SHAP/permutation attributions are correlational, not causal. An offline win justifies **shadow/parallel evaluation**, not immediate rollout, if behavioral, freshness, or causal gaps remain.

## Backward-Iteration Triage

| Observed symptom | Upstream phase to revisit |
|---|---|
| Offline metric improves, but business KPI, dominance, or actionability fails | **Phase 1 (Framing):** revisit decision unit, target/proxy, or policy guardrails. |
| Top errors show noisy/censored labels, static-snapshot reliance, or structural nulls | **Phase 2 (Data Audit):** fix provenance quarantine, maturity window, or denominators. |
| Large train/val gap, fold instability, filter-order mismatch, or gaming flip | **Phase 3 (Data Prep):** fix eligibility-before-transform, leakage, or fragile ratios. |
| Train and val both weak on clean labels with verified signal | **Phase 4 (Modeling):** engineer stronger causal features first, then capacity/loss. |
| Strong ranking (AUC/NDCG) but poor thresholded precision/recall or miscalibration | **Phase 4–5 (Calibration & Decisioning):** post-hoc calibration, cost threshold, or abstention. |

## Spec Checks

- Held-out / dev windows report raw counts, denominators, and cluster-paired CIs (`user run`)
- Paired win/loss/tie decomposition, slice guardrails, and deterministic error examples logged (`user run`)
- Relevant behavioral stress tests (monotonicity, invariance, decoy, lag, cold-start) pass or risk-quantified (`pytest` / `user run`)
- Inference outputs pass finite, bounds, row-order invariance, and malformed-payload checks (`pytest`)
- Calibration curve and Brier/ECE logged when probabilities drive decisions (`user run`)
