# Phase 4: Baseline Ladder & Modeling

Progress systematically from a simple end-to-end baseline to tuned candidates with locked validation discipline and reproducible artifacts.

## Traps & Framing
- **Simple end-to-end baseline first:** Verify data flow, split, and metric end to end on a naive/heuristic baseline and a simple interpretable model before adding model complexity. Turn strong heuristics into baseline benchmarks, features, or external guardrails.
- **Follow the model ladder:** (1) naive/heuristic/seasonal-naive or prompt baseline → (2) fast interpretable model (linear/logistic/ridge/shallow tree/BM25) → (3) strong domain default (e.g., GBDT, structured or fine-tuned model) → (4) ensembles or heavier architectures only when lift justifies latency, cost, and maintenance.
- **Separate scoring from decisioning:** Match training loss to the goal (log-loss for probabilities, Huber/MAE/quantile for skewed targets, pairwise/listwise for ranking). Tune thresholds, top-K cutoffs, or abstention bands on out-of-fold validation predictions—never on the test set.
- **Lock CV, budget & reproducible bundle:** Fix fold definitions, candidate list, tuning budget, and seeds in `specs/<NN-name>.md` before running. Save preprocessing + estimator + threshold/calibrator metadata + input schema as one versioned artifact in `models/` with `SEED`, config, dataset hash/path, feature list, and package versions.

## Spec Checks
- All candidates evaluate on identical CV fold indices (`assert` identical fold IDs)
- Pipeline fits deterministically on a tiny synthetic fixture with fixed seed (`pytest`)
- Serialized model bundle loads cleanly and reproduces pre-save predictions (`pytest` roundtrip)
- Selected candidate beats naive and simple baselines within latency, size, and cost limits (`user run`: comparison table)
