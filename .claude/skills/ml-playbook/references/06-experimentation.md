# 06 — Experimentation & Causal Validation

Design controlled online experiments or explicit quasi-experimental validations to measure true incremental impact when historical data carries exposure or selection bias.

## Key Questions

- **Intervention & counterfactual:** What is the exact treatment vs. counterfactual control, and what promote/hold/rollback rule decides the outcome?
- **Randomization unit & interference:** What unit matches the decision without flipping experiences or violating SUTVA through shared resources?
- **Denominators, power & duration:** What intent-to-treat primary KPI (exact denominator), guardrails, MDE/sample size, label-maturation wait, and full-cycle duration apply?
- **If randomization is impossible:** What quasi-experimental design is used, and which untestable identifying assumptions must stakeholders accept?

## Standards & Traps

- **Offline != online:** Historical outcomes come from a *past* policy. Changing decisions alters user behavior, cannibalizes alternatives, or shifts downstream quality—validate online (after shadow/parallel confirms safety) before claiming causal lift.
- **Randomization unit & persistence:** Match the unit to the decision (e.g., persistent user ID across sessions rather than page-view flips). Analyze strictly by assigned group (**intent-to-treat**) and verify observed splits match planned ratios (**Sample Ratio Mismatch / SRM**).
- **Primary metric & exact denominator:** Pin primary KPI, attribution window, and denominator anchored at assignment (e.g., conversions / *all eligible exposed units*, never conditioned on post-assignment clicks). Pair with guardrails (cost, defects, latency, subgroup concentration) and wait for full label maturation.
- **Power, MDE & stopping discipline:** Compute required sample sizes across realistic baselines and MDEs before launch. Run full weekly cycles to cover day-of-week seasonality, and forbid peeking / early stopping on the first significant p-value.
- **Interference & SUTVA:** Flag shared-resource spillover (shared inventory, capacity, or budget caps); use cluster/geo/entity randomization or switchbacks when interference is material.
- **Pre-registered rollout bar:** Require clear lift above zero (e.g., 95% CI excluding 0 and meeting minimum practical impact) with all guardrails respected. If inconclusive or guardrail-violating, keep control. Never present observational correlation or offline metrics as proven causation.

## Spec & Checks

- Treatment vs. control, randomization unit, persistence rule, eligibility trigger, and attribution window pinned (`specs/<NN-name>.md`)
- Intent-to-treat denominator, guardrails, label-maturation wait, and interference mitigation (or quasi-experimental assumptions) stated (`specs/<NN-name>.md`)
- Power/MDE sample-size scenario table, full-cycle duration, and no-peeking/sequential rules documented (`user run` / `specs/<NN-name>.md`)
- SRM, logging-parity, novelty, and pre-trend checks specified (`pytest` / `diagnose`)
- Promotion, hold, and rollback criteria agreed before launch (`specs/<NN-name>.md`)
