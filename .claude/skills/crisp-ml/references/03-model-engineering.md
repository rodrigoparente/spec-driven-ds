# Phase 3: Modeling

Progress systematically from simple baselines to tuned candidates with fixed validation discipline and reproducibility.

## Traps & Framing
- **Follow the model ladder:** Benchmark (1) naive/heuristic baseline → (2) fast interpretable model (linear/logistic/ridge/shallow tree) → (3) strong tabular/domain default (e.g., GBDT) → (4) ensembles only when lift justifies added complexity.
- **Separate scoring from decisioning:** Match training loss to the goal (e.g., log-loss for probabilities, Huber/MAE for skewed residuals). Tune decision thresholds or top-K cutoffs on out-of-fold validation predictions, never on the test set.
- **Lock CV & budget in the spec:** Fix fold definitions, candidate list, and tuning budget in `specs/<NN-name>.md` before running experiments to avoid overfitting validation noise.
- **Reproducible bundle:** Save preprocessing + estimator (+ threshold/calibrator metadata) as one versioned artifact in `models/`. Record `SEED`, config, dataset hash/path, feature list, and package versions.

## Spec Checks
- All candidates evaluate on identical CV fold indices (`assert` identical fold IDs)
- Pipeline fits deterministically on a tiny synthetic fixture with fixed seed (pytest)
- Serialized model bundle loads cleanly and reproduces pre-save predictions (pytest roundtrip)
- Selected candidate beats naive and simple baselines within latency/size limits (user run: comparison table)
