# Phase 4: Baseline Ladder & Modeling

Progress systematically from a simple end-to-end baseline to tuned candidates, proving whether gains come from better information or model complexity.

## Traps & Framing

- **Simple end-to-end baseline first:** Verify data flow, split, and evaluation ruler end to end on a naive/heuristic benchmark and a simple interpretable model before adding model complexity. Turn strong heuristics into baselines, features, or external guardrails.
- **Follow the model ladder:** (1) naive/domain heuristic or seasonal-naive → (2) fast interpretable model (linear/logistic/ridge/shallow tree) → (3) strong domain default (e.g., GBDT, structured/ranking/forecasting model) → (4) ensembles or heavy architectures only when verified lift justifies latency, cost, and maintenance.
- **Isolate information value from algorithm complexity:** Compare heuristic vs. simple model vs. complex model on the *identical* feature set first, then add new feature blocks (e.g., historical aggregates or external signals) to all candidates together. Never credit an algorithm for lift that came from an added feature.
- **Tuning & complexity skepticism:** Separate model capacity (depth, leaves, min samples, regularization) from HPO search when diagnosing train–val gaps. Treat hyperparameter sweeps and early stopping as falsifiable hypotheses: evaluate the winning config on a fresh validation window and **reject tuning** when lift fades or train–val overfitting widens.
- **Ablation & stability discipline:** Run retraining feature-block and leave-one-out ablations (single-run importances miss correlated substitutes), target/label sensitivity tests under one fixed primary evaluation ruler, multi-seed checks, and training-window length checks.
- **Separate scoring from policy guardrails:** Match training loss to the goal (log-loss for calibrated probabilities, MAE/quantile for skewed targets, pairwise/listwise for ranking). Express hard policy/operational caps, abstention bands, or business overrides as explicit external layers — never buried implicitly in model weights.
- **Lock CV, budget & reproducible bundle:** Fix fold definitions, candidates, tuning budget, and seeds in `specs/<NN-name>.md` before running. Save preprocessing + estimator + lookup/encoding tables and thresholds + schema + `SEED` + package versions in one versioned `models/` bundle.

## Spec Checks

- All comparators evaluate on identical split/fold indices and decision/tie-break rules where applicable (`assert`)
- Information vs. complexity isolation runs on matched feature sets (`user run`: comparison table)
- Pipeline fits deterministically on a tiny synthetic fixture with fixed seed (`pytest`)
- Serialized model bundle loads cleanly and reproduces pre-save predictions (`pytest` roundtrip)
- Selected candidate beats heuristic and simple baselines within latency, cost, and complexity bounds (`user run`)
