# 04 — Baseline Ladder & Modeling

Progress systematically from a simple end-to-end baseline to tuned candidates, proving whether gains come from better information or model complexity.

## Key Questions

- **Simplest baseline & directions:** What naive/heuristic/existing mechanism serves as the floor, and what 2–3 genuinely distinct directions (rule vs. model, target/grain reformulation, data investment vs. capacity) compete?
- **Information vs. complexity:** How will we isolate gains from added features vs. stronger algorithms on the identical feature set?
- **Loss, guardrails & budget:** Does the training loss match the decision goal? Which operational rules belong in an external policy layer? What CV folds, candidates, tuning budget, and seeds are locked upfront?

## Standards & Traps

- **Simple end-to-end baseline first:** Verify data flow, splits, and evaluation ruler end to end on a naive/heuristic benchmark and a simple interpretable model before adding capacity or tuning.
- **Follow the model ladder:** (1) naive/domain heuristic or seasonal-naive → (2) fast interpretable model (linear/logistic/ridge/shallow tree) → (3) strong domain default (GBDT, structured/ranking/forecasting model) → (4) ensembles or heavy architectures only when verified lift justifies latency, cost, and maintenance.
- **Isolate information from complexity:** Compare heuristic vs. simple vs. complex models on the *identical* feature set first, then add new feature blocks to all candidates together. Never credit an algorithm for lift caused by an added feature.
- **Tuning & complexity skepticism:** Separate model capacity (depth, leaves, min samples, regularization) from HPO search when diagnosing train–val gaps. Evaluate winning tuned configs on a fresh validation window and **reject tuning** when lift fades or overfitting widens.
- **Ablation & stability discipline:** Run retraining feature-block and leave-one-out ablations (single-run importances miss correlated substitutes), target/label sensitivity under one fixed primary ruler, multi-seed checks, and training-window length checks.
- **Separate scoring from policy guardrails:** Match loss to the goal (log-loss for calibrated probabilities, MAE/quantile for skewed targets, pairwise/listwise for ranking). Express hard policy caps, abstention bands, or overrides as explicit external layers—never buried inside model weights.
- **Lock reproducible bundle:** Fix folds, candidates, tuning budget, and seeds in `specs/<NN-name>.md` before running. Bundle preprocessing + estimator + lookup/encoding tables + thresholds + schema + seed + package versions in one versioned `models/` artifact.

## Spec & Checks

- All comparators share identical split/fold indices, primary metric + denominator, guardrails, and decision/tie-break rules (`assert`)
- Simplest baseline, chosen direction, rejected alternatives (*why-not*), and information-vs-complexity isolation table pinned (`user run`)
- Pipeline fits deterministically on a tiny synthetic fixture with fixed seed (`pytest`)
- Serialized model bundle round-trips and reproduces pre-save predictions (`pytest`)
- Selected candidate beats heuristic and simple baselines within latency, cost, and complexity bounds (`user run`)
