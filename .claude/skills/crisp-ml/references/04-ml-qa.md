# Phase 4: Quality Assurance & Evaluation

Verify generalization, calibration, robustness, and software contracts on unseen data before closeout or inference handoff.

## Traps & Framing
- **Single-use holdout:** Evaluate the frozen test set once after model, features, and threshold are locked. Report CV variance or bootstrap CIs alongside raw sample counts—never tune against holdout scores.
- **Slice & error audit:** Break down metrics by key cohorts (time periods, entity sizes, minority/high-cost slices) and inspect top FP/FN errors so aggregate metrics don't mask localized collapse.
- **Calibration:** Plot reliability curves and compute Brier score / ECE whenever probabilities drive thresholds; fit post-hoc calibration (Platt/isotonic) on validation folds only.
- **Robustness & grounded explainability:** Test prediction bounds, ID invariance, and noisy/missing inputs. Use permutation importance or SHAP to spot leakage proxies; state explicitly in `report` that attributions are correlational, not causal.

## Spec Checks
- Held-out test set meets acceptance bar with raw counts and uncertainty (user run: metrics & confusion/slice table)
- No critical slice falls below minimum guardrail threshold (user run: slice audit table)
- Inference outputs satisfy shape, finite, and range invariants (pytest)
- Perturbation, invariance, and NaN/empty-batch checks pass (pytest)
- Calibration curve and Brier/ECE logged when probabilities drive decisions (user run: plot & metrics)
