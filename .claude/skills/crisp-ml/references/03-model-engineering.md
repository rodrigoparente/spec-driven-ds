# Phase 3: ML Model Engineering

Systematically progress from simple baselines to tuned candidates with fixed validation discipline and full reproducibility.

## Key Questions
- What is the simplest interpretable model that tests whether signal exists before introducing GBDTs or neural nets?
- Does the training loss match the evaluation goal (e.g., log-loss for calibrated probabilities, pinball/Huber/MAE vs. MSE for skewed residuals)?
- What is the fixed CV scheme, tuning search budget, and compute/latency ceiling for candidate selection?
- What exact artifacts must be saved so any run can be reproduced bit-for-bit or contract-verified?

## Rules & Failure Modes
- **Follow the model ladder:** Progress from (1) naive/heuristic baseline → (2) fast interpretable baseline (linear/logistic/ridge/shallow tree) → (3) strong domain default (e.g., GBDT for tabular) → (4) ensembles or model compression (pruning/quantization/distillation) only when constraints justify them — avoid skipping simple baselines straight to deep nets or stacked ensembles before checking linear lift.
- **Separate scoring from decisioning:** Train with a proper loss and tune decision thresholds or top-K cutoffs on out-of-fold validation predictions against business costs (never on the test set) — avoid metric/loss mismatch like tuning on ROC-AUC while deploying a fixed 0.5 threshold or ignoring heavy-tail errors.
- **Lock CV and budget in the spec:** Fix fold definitions, candidate list, and HPO trial/time budget in `specs/<NN-name>.md` before running experiments — avoid validation overfitting from unbounded HPO sweeps or iteratively hand-picking features against a single validation split until noise is memorized.
- **Bundle everything needed to predict:** Save preprocessing + estimator (+ threshold/calibrator metadata) as one versioned artifact in `models/` rather than loose weights plus manual steps.
- **Reproducibility hygiene:** Pin `SEED`, record config, dataset hash/path, feature list, and package versions alongside saved artifacts — avoid mutable notebook state, unpinned random seeds, or overwriting `models/` artifacts without metadata.

## Spec Checks & QA Gates
- `All candidate models evaluate on identical CV fold indices` · `src/train.py` or `notebooks/py/<NN-name>.py` · `assert identical fold ids across candidates`
- `Pipeline fits deterministically on tiny synthetic fixture with fixed seed` · `src/train.py` · `tests/test_train.py::test_reproducible_fit`
- `Serialized model bundle loads cleanly and matches pre-save predictions` · `src/train.py` · `tests/test_train.py::test_bundle_roundtrip`
- `Selected candidate beats naive & simple baselines within latency/size limits` · `notebooks/py/<NN-name>.py` or `src/train.py` · `user run: printed candidate comparison table`
