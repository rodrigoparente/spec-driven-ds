# 01 — Problem Framing & Formulation

Frame the decision, verify whether ML is warranted, and translate the real goal into a testable formulation before auditing or modeling.

## Key Questions

- **Decision served & *"what changes your mind"*:** What concrete action or next question depends on this work, and what result confirms, overturns, or redirects it?
- **ML vs. non-ML gate:** What happens without ML? Does a rule, heuristic, descriptive cut, A/B test, or deterministic optimization meet the bar?
- **Decision unit & actionable scope:** What exact unit is acted on, who is eligible at decision time, and what is the denominator for every rate or average?
- **Automation vs. augmentation & error costs:** Does the output act autonomously or assist a human? What are the relative FP vs. FN business/user costs?
- **Ownership & constraints:** Which pieces are *Fixed constraints*, *DS working proposals*, *Stakeholder/product trade-offs* (thresholds, risk caps, min lift), and *Upstream data/engineering provenance checks* (cutoffs, eligibility, label maturity)?

## Standards & Traps

- **Premise check before modeling:** Question premature ML and propose 1–2 alternative framings when narrow. Turn strong heuristics into baselines, features, or external guardrails.
- **Actionable population alignment:** Never train, normalize, or evaluate over a broader pool than the eligible decision-time population without flagging the gap explicitly.
- **Direct vs. proxy labels:** Prefer direct outcomes. For proxies (e.g., clicks, historical actions under past policy), name Goodhart/bias risks and pair with a guardrail metric.
- **Offline exposure-bias gap:** Historical logged outcomes reflect past policy/routing and **do not** measure causal lift of changing decisions. Separate offline predictive fit (*eval metric*) from online incremental impact (*product KPI*).
- **Worked mini-examples:** Ground abstract trade-offs with 2–3 concrete illustrative cases where primary metric and guardrail conflict before writing formulas, weights, or thresholds.
- **Pre-register expectations:** Draft 2–4 falsifiable expectations or thresholds (`H1..Hk`, riskiest assumption first) before plotting or modeling.

| Paradigm | Formulation focus & primary trap |
|---|---|
| Tabular classification / regression | Default supervised baseline; avoid accuracy under imbalance and RMSE on skewed residuals. |
| Time-series forecasting | Pin horizon, origin cadence, and future-known vs. unknown exogenous features; beat seasonal naive. |
| Ranking / recommendations | Use ranking metrics (Hit@K, NDCG/MAP@K); watch position/exposure bias, cold start, and actionable pool. |
| Unsupervised / anomaly / clustering | Tie outputs to concrete operational actions and stability checks—no direct labels to validate against. |
| Causal / uplift / experimentation | Prediction != intervention; specify treatment assignment, confounding, and identifying assumptions. |
| LLM / RAG / GenAI | Justify over deterministic or small-model baselines; pin golden eval sets, grounded rubrics, abstention, and latency/token budgets. |

## Spec & Checks

- Non-ML or heuristic baseline explicitly defined before ML modeling (`specs/<NN-name>.md`)
- Decision served, *"what changes your mind"*, unit, eligible scope, exact denominators (raw counts), and 2–3 mini-cases when trade-offs are abstract (`specs/<NN-name>.md`)
- Risk-ordered `H1..Hk`, ownership split, target/proxy limits, exposure-bias note, and FP/FN cost guardrails (`specs/<NN-name>.md`)
- Durable framing choices (target, holdout boundary, primary metric + denominator) captured in `specs/<NN-name>.md` (promoted to `specs/context.md` `## Key Decisions` at closeout)
