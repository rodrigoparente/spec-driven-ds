# Phase 1: Problem Framing & Formulation

Frame the decision, verify whether ML is warranted, and translate the ideal outcome into a testable formulation before auditing or modeling.

## Traps & Framing

- **ML vs. non-ML gate:** Start from the decision, who acts on it, and what happens without ML. Prefer heuristics, rules, descriptive analytics, A/B tests, or deterministic optimization when they meet the bar; turn strong heuristics into baselines, features, or external guardrails.
- **Decision unit & eligibility boundary:** Define *what actually competes or is actionable at decision time* (e.g., eligible inventory for a user/region/channel, open accounts at scoring time). Never train, normalize, or evaluate over a broader pool than the eligible choice set without flagging the gap explicitly.
- **Automation vs. augmentation & error costs:** Decide whether the system acts autonomously or assists a human (preserving agency when correctness is ambiguous). Map FP vs. FN user and business costs before selecting metrics or thresholds.
- **Direct vs. proxy labels:** Prefer direct outcomes. When using proxies (e.g., clicks for satisfaction, historical action under past policy), state the proxy's bias and Goodhart risk explicitly and pair it with a guardrail metric.
- **Offline-to-online / exposure-bias gap:** Logged historical outcomes reflect past exposure, routing, or selection policies and **do not** measure the causal lift of changing the decision. Separate offline predictive fit (*eval metric*) from online incremental impact (*product KPI*), and plan online validation (`08-experimentation.md`) before promising business lift.
- **Worked mini-example:** Ground abstract trade-offs with a concrete 2–3 line illustrative example (e.g., three candidates trading off cost, speed, or risk) before writing formulas, weights, or thresholds.
- **4-way ownership split:** Explicitly separate (1) *Fixed brief constraints*, (2) *DS working proposals* (target, ruler, assumptions), (3) *Product trade-offs to negotiate* (cost vs. quality caps, tie-breaks, minimum lift), and (4) *Data Engineering provenance audits* (cutoff timestamps, eligibility rules, label maturity).

| Paradigm | Formulation focus & primary trap |
|---|---|
| Tabular classification / regression | Default supervised baseline; avoid accuracy under imbalance and RMSE on skewed residuals. |
| Time-series forecasting | Pin horizon, origin cadence, and future-known vs. unknown exogenous features; beat seasonal naive. |
| Ranking / recommendations | Use ranking metrics (Hit@K, NDCG/MAP@K); watch position/exposure bias, cold start, and eligible set definition. |
| Unsupervised / anomaly / clustering | Tie outputs to concrete operational actions and stability checks—no direct labels to validate against. |
| Causal / uplift / experimentation | Prediction != intervention; specify treatment assignment, confounding, and randomization or counterfactual assumptions. |
| LLM / RAG / GenAI | Justify over deterministic or small-model baselines; pin golden eval sets, grounded rubrics, abstention, and latency/token budgets. |

## Framing Gates (Spec & Context)

- Non-ML or heuristic baseline explicitly defined before ML modeling (`specs/<NN-name>.md`)
- Decision unit, eligibility assumptions, and 4-way ownership split documented (`specs/<NN-name>.md`)
- Target/proxy definition, offline exposure limits, and FP/FN cost guardrails pinned (`specs/<NN-name>.md`)
- Durable framing choices (target, holdout, primary metric + denominator) proposed for `specs/context.md` `## Key Decisions`
