# Phase 5: Evaluation, QA & Backward Triage

Verify generalization, calibration, robustness, and error patterns on unseen data—and route failures to the right upstream phase before tuning.

## Traps & Framing
- **Single-use holdout & uncertainty:** Evaluate the frozen test set once after model, features, and threshold are locked. Report CV variance or bootstrap CIs alongside raw sample counts—never tune against holdout scores.
- **Slice & error-category audit:** Break down metrics by key cohorts (time periods, entity sizes, cold-start, minority/high-cost slices) and inspect top FP/FN or worst-residual examples to classify root causes (label noise, missing signal, edge case, proxy mismatch).
- **Calibration, robustness & grounded explainability:** Plot reliability curves and compute Brier score / ECE whenever probabilities drive decisions (fit Platt/isotonic on validation folds only). Test prediction bounds, ID invariance, perturbation, and NaN/empty-batch handling. Use permutation importance or SHAP to spot leakage proxies; state explicitly in `report` that attributions are correlational, not causal.

## Backward-Iteration Triage

| Observed symptom | Upstream phase to revisit |
|---|---|
| Offline metric improves, but business/proxy fit or actionability fails | **Phase 1 (Framing):** revisit target, proxy label, formulation, or error costs. |
| Top errors are noisy/contradictory labels, censored outcomes, or leakage proxies | **Phase 2 (Data Audit):** fix labels, maturity window, or source coverage. |
| Large train/val gap, fold instability, or train/test shift | **Phase 3 (Data Prep):** audit leakage, split structure, or simplify/regularize features. |
| Train and val both weak on clean labels with verified signal | **Phase 4 (Modeling):** engineer stronger features first, then higher-capacity model or better loss. |
| Strong ranking (AUC/PR) but poor thresholded precision/recall or miscalibrated scores | **Phase 4–5 (Calibration & Decisioning):** post-hoc calibration, cost-weighted threshold, or abstention band. |

## Spec Checks
- Held-out test set meets acceptance bar with raw counts and uncertainty (`user run`: metrics & confusion table)
- No critical slice falls below minimum guardrail threshold (`user run`: slice audit table)
- Top error categories and root causes documented (`user run` / `report`)
- Inference outputs satisfy shape, finite, range, perturbation, invariance, and NaN/empty-batch checks (`pytest`)
- Calibration curve and Brier/ECE logged when probabilities drive decisions (`user run`: plot & metrics)
