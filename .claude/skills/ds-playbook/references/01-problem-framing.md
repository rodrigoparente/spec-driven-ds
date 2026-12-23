# Phase 1: Problem Framing & Formulation

Frame the decision, verify whether ML is warranted, and translate the ideal outcome into a testable formulation before auditing or modeling.

## Traps & Framing
- **ML vs. non-ML gate:** Start from the decision, who acts on it, and what happens without ML. Prefer heuristics, rules, descriptive analytics, A/B tests, or deterministic optimization when they meet the bar; turn strong heuristics into baselines, features, or external guardrails.
- **Automation vs. augmentation & error costs:** Decide whether the system acts autonomously or assists a human (preserving agency when correctness is ambiguous). Map FP vs. FN user and business costs before selecting metrics or thresholds.
- **Ideal outcome → model goal → formulation:** Decouple the product outcome from the model output. Start with the simplest formulation that serves the decision and compare genuinely distinct options before locking one.
- **Direct vs. proxy labels:** Prefer direct outcomes. When using proxies (e.g., clicks for satisfaction), state the proxy's bias and Goodhart risk explicitly and pair it with a guardrail metric.
- **Objective vs. metric vs. business KPI & feedback loops:** Separate training loss (*objective*), offline *eval metric*, and downstream *product KPI*. Flag performative feedback loops (predictions changing future training data) upfront.

| Paradigm | Formulation focus & primary trap |
|---|---|
| Tabular classification / regression | Default supervised baseline; avoid accuracy under imbalance and RMSE on skewed residuals. |
| Time-series forecasting | Pin horizon, origin cadence, and future-known vs. unknown exogenous features; beat seasonal naive. |
| Ranking / recommendations | Use ranking metrics (NDCG/MAP@K); watch position bias and cold start; separate retrieval from reranking. |
| Unsupervised / anomaly / clustering | Tie outputs to concrete operational actions and stability checks—no direct labels to validate against. |
| Causal / uplift / experimentation | Prediction ≠ intervention; specify treatment assignment, confounding, and randomization or counterfactual assumptions. |
| LLM / RAG / GenAI | Justify over deterministic or small-model baselines; pin golden eval sets, grounded rubrics, abstention, and latency/token budgets. |

## Framing Gates (Spec & Context)
- Non-ML or heuristic baseline explicitly defined before ML modeling (`specs/<NN-name>.md` Goal & Scope)
- Target or proxy label definition and known proxy biases documented (`specs/<NN-name>.md` Data & Contracts)
- FP/FN cost asymmetry tied to primary eval metric and guardrail metrics (`specs/<NN-name>.md` Goal & Scope)
- Durable framing decisions (target, holdout, primary metric) proposed for `specs/context.md` `## Key Decisions` (applied only after user confirmation)
