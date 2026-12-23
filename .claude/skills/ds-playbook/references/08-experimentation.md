# Phase 8: Experimentation & Causal Validation

Design controlled online experiments or causal validations to measure true incremental impact when offline historical outcomes suffer from exposure or selection bias.

## Traps & Framing

- **Why offline != online:** Offline metrics evaluate against outcomes generated under a *past* policy. Changing what a user sees or receives can alter behavior, cannibalize alternatives, or shift downstream quality — requiring an online experiment (after shadow/parallel validation confirms pipeline safety).
- **Randomization unit & persistence:** Choose the unit that matches the decision and limits interference (e.g., persistent user ID across sessions rather than page-view randomization that flips experiences). Verify actual observed assignment matches planned split (**Sample Ratio Mismatch / SRM** check) and analyze strictly by assigned group (**intent-to-treat**).
- **Primary metric & exact denominator:** Define primary KPI, attribution window, and denominator upfront (e.g., conversions / *all eligible exposed units*, never conditioned on intermediate clicks or post-assignment events). Pair with explicit guardrail metrics (cost, quality/defect rates, latency, subgroup/ecosystem concentration) and wait for full label maturation before deciding.
- **Power, MDE & stopping discipline:** Compute required sample size across realistic baseline rates and minimum detectable effects (MDE) before launch. Run full weekly cycles to span day-of-week seasonality, and prohibit peeking / early stopping on the first significant p-value.
- **Interference & SUTVA:** Flag shared-resource spillover (e.g., shared inventory, capacity, or budget caps) where treatment affects control; use cluster/geo/entity randomization or switchbacks when interference is material.
- **Decision & rollout bar:** Pre-register the promotion rule: require statistically clear lift above zero (e.g., 95% CI excluding 0 and meeting minimum practical/business impact) with all guardrails respected. If inconclusive or guardrail-violating, keep control.

## Spec Checks

- Randomization unit, persistence rule, eligibility trigger, and attribution window pinned (`specs/<NN-name>.md`)
- Primary metric denominator, guardrail thresholds, and label-maturation wait explicitly defined (`specs/<NN-name>.md`)
- Power / MDE sample-size scenario table and runtime horizon documented (`user run` / `specs/<NN-name>.md`)
- SRM check, intent-to-treat assignment integrity, and interference risk audited (`pytest` / `diagnose`)
- Promotion, hold, and rollback criteria agreed before launch (`specs/<NN-name>.md`)
