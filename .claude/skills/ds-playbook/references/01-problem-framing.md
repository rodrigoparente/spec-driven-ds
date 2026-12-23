# Phase 1: Problem Framing & Formulation

Frame the decision, verify whether ML is warranted, and translate the ideal outcome into a testable formulation before auditing or modeling.

## Traps & Framing

- **ML vs. non-ML gate:** Start from the decision, who acts on it, and what happens without ML. Prefer heuristics, rules, descriptive analytics, A/B tests, or deterministic optimization when they meet the bar; turn strong heuristics into baselines, features, or external guardrails.
- **Decision unit & actionable scope:** Define the exact unit acted on and the actionable/eligible population at decision time (e.g., active accounts at scoring time, eligible patients, or available candidates in a ranking pool). Never train, normalize, or evaluate over a broader pool than the actionable population without flagging the gap explicitly.
- **Automation vs. augmentation & error costs:** Decide whether the system acts autonomously or assists a human (preserving agency when correctness is ambiguous). Map FP vs. FN user and business costs before selecting metrics or thresholds.
- **Direct vs. proxy labels:** Prefer direct outcomes. When using proxies (e.g., clicks for satisfaction, historical actions under past policy), state the proxy's bias and Goodhart risk explicitly and pair it with a guardrail metric.
- **Offline-to-online / exposure-bias gap:** Logged historical outcomes reflect past exposure, routing, or selection policies and **do not** measure the causal lift of changing the decision. Separate offline predictive fit (*eval metric*) from online incremental impact (*product KPI*), and plan online validation (`08-experimentation.md`) before promising business lift.
- **Worked mini-example:** Ground abstract trade-offs with 2–3 concrete illustrative cases where the primary metric and a guardrail conflict before writing formulas, weights, or thresholds.
- **Ownership & validation split:** Explicitly separate (1) *Fixed constraints*, (2) *DS working proposals* (target, evaluation ruler, assumptions), (3) *Stakeholder/product trade-offs* (thresholds, risk/cost caps, operational rules, minimum lift), and (4) *Upstream data/engineering provenance checks* (cutoffs, eligibility rules, label maturity).

| Paradigm | Formulation focus & primary trap |
|---|---|
| Tabular classification / regression | Default supervised baseline; avoid accuracy under imbalance and RMSE on skewed residuals. |
| Time-series forecasting | Pin horizon, origin cadence, and future-known vs. unknown exogenous features; beat seasonal naive. |
| Ranking / recommendations | Use ranking metrics (Hit@K, NDCG/MAP@K); watch position/exposure bias, cold start, and actionable pool definition. |
| Unsupervised / anomaly / clustering | Tie outputs to concrete operational actions and stability checks—no direct labels to validate against. |
| Causal / uplift / experimentation | Prediction != intervention; specify treatment assignment, confounding, and randomization or counterfactual assumptions. |
| LLM / RAG / GenAI | Justify over deterministic or small-model baselines; pin golden eval sets, grounded rubrics, abstention, and latency/token budgets. |

## Framing Gates (Spec & Context)

- Non-ML or heuristic baseline explicitly defined before ML modeling (`specs/<NN-name>.md`)
- Decision unit, actionable scope, and stakeholder/data-owner split documented (`specs/<NN-name>.md`)
- Target/proxy definition, offline exposure limits, and FP/FN cost guardrails pinned (`specs/<NN-name>.md`)
- Durable framing choices (target, holdout, primary metric + denominator) proposed for `specs/context.md` `## Key Decisions`
