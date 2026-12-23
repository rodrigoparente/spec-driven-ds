# <NN-name>

Spec: specs/<NN-name>.md · Code: notebooks/py/<NN-name>.py (or src/) · Date: YYYY-MM-DD
<!-- Scannable decision-first DS memo (~1–2 pages; adapt or omit sections to fit the initiative). -->

## TL;DR
<!-- Decision verdict: Deploy | Shadow / Parallel Only | Iterate | Do Not Deploy -->
- **Decision:** ...
- **Headline result:** ... (raw counts, exact denominator, and paired uncertainty)
- **Main caveat:** ...
- **Prerequisite / Next step:** ...

## Setup, Quarantine & Evaluation Ruler
<!-- Compact summary of data grain, eligible set, discovery/val/holdout hygiene (flag if holdout is retrospective), comparator ladder, primary metric + exact denominator, and tie-break rule. -->

## Results & Decomposition
<!-- Lead with 1–2 sentences comparing outcomes directly against the spec's Hypotheses, Evaluation Ruler, and Checks. -->

| Comparator | Primary metric (raw / denom) | Uncertainty / CI | Secondary / Guardrail | Notes |
|---|---|---|---|---|
| ... | ... | ... | ... | ... |

<!-- Embed inspected figures: ![Caption](../figures/<NN-name>_<what>.png) -->
<!-- Follow tables/figures with 1–3 sentences on mechanism (paired win/loss/tie, slice or outlier concentration, and deterministic first-ID case example—never narrate every row). -->

## Behavioral Checks, Caveats & Epistemic Limits
<!-- Equal weight to failures/limits as to wins: monotonicity, invariance, lag/cold-start stress tests, exposure/selection bias, causal limits on SHAP/ablations, and retrospective holdout caveats. -->
- **...:** ...

## Open Validations & Next Steps
<!-- Split actions clearly by owner (Product vs. Data Engineering vs. DS / Online A/B prerequisites). -->
1. **Product:** ...
2. **Data Engineering:** ...
3. **DS / Online Validation:** ...

## Reproduce
Exact command(s) to reproduce the observed run (e.g., notebook or entrypoint command).
