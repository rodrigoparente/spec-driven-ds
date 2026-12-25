# Lens: Experiment & Causal Evaluation

## When it applies

Online A/B tests, holdout rollouts, quasi-experiments, geo/cluster tests, or any question asking *"did this change actually cause lift?"* rather than *"can we predict Y?"*

## Evidence to gather first

- Read `specs/context.md` (if present), existing metrics definitions, historical event logs, and any prior experiment results in `docs/reports/`.
- Gather baseline rates, traffic/entity volume, variance estimates, and known seasonal or product events from allowed data (or mark missing inputs as open data checks).
- Inspect whether treatment assignment happens cleanly at the same unit as outcome measurement.

## Design-tree branches

1. **Causal question & decision rule:** What specific intervention is compared to what counterfactual, and what outcome decides ship / iterate / kill?
   - *Typical default:* Pre-register primary metric, practical minimum effect worth shipping, and exact ship/hold/abort rules before launch.
   - *Deviate when:* Learning-only pilot—still pre-state what observation moves to a full test.
2. **Randomization unit & interference:** What unit is randomized (user, session, account, store, region), and can treated and control units spill over into each other?
   - *Typical default:* Randomize at the highest unit that avoids network, marketplace, or repeated-exposure interference.
   - *Deviate when:* Unit-level randomization breaks independence—move to cluster/geo randomization or switchback designs and adjust variance accordingly.
3. **Metric denominators & guardrails:** Primary metric, secondary diagnostics, and non-regression guardrails with exact denominators.
   - *Typical default:* Anchor the denominator at assignment (intent-to-treat), not post-treatment events that treatment itself can shift.
   - *Deviate when:* Tracking triggered sub-populations—verify trigger rates show no imbalance between arms before interpreting.
4. **Power, MDE & runtime:** Expected traffic, variance, baseline rate, alpha/power, minimum detectable effect (MDE), and minimum full-cycle duration (e.g., full weeks).
   - *Typical default:* Run at least 1–2 full business cycles and avoid peeking without sequential testing rules.
   - *Deviate when:* Traffic cannot power the desired MDE—explicitly choose between a larger test window, variance reduction (e.g., pre-period covariate adjustment), or acknowledging an underpowered pilot.
5. **Integrity checks (SRM & exposure):** Sample ratio mismatch (SRM), logging parity, ramp schedule, and novelty/primacy effects.
   - *Typical default:* Halt interpretation if SRM fails until assignment/logging bugs are resolved.
6. **Fallback when randomization is impossible:** Should this use a quasi-experimental design instead (diff-in-diff, synthetic control, regression discontinuity) with explicit identifying assumptions?
   - *Typical default:* State the untestable assumption plainly and add placebo/pre-trend checks; never present observational lift as proven causation.

## Common traps

- Conditioning denominators on post-treatment behavior (selection bias).
- Ignoring SRM, peeking repeatedly, or reading CIs crossing zero as *"proof of no effect"*.
- Underpowered tests that cannot detect a realistic business lift.
- Unit-level randomization with marketplace/social spillover or cross-device contamination.

## Playbook refs

- `.claude/skills/ds-playbook/references/08-experimentation.md`
- `.claude/skills/ds-playbook/references/01-problem-framing.md`

## Spec-ready output must pin

- Hypothesis, treatment vs. counterfactual control, and ship/hold/abort decision rule
- Randomization unit, assignment mechanism, and interference mitigation (or quasi-experimental design + identifying assumptions)
- Primary metric, guardrails, and exact denominators (raw counts + intent-to-treat anchor)
- Power/MDE calculation inputs, duration, and peeking/stopping rule
- SRM, logging-parity, and novelty/pre-trend checks
- Rollout plan and failure/rollback trigger
