# <NN-name>

- Status: draft | approved | done
- Code: notebooks/py/<NN-name>.py (and/or src/<module>.py, tests/test_<module>.py)
- Builds on: <NN-name> · Plan: plans/<NN-name>.md · Research: docs/research/<NN-name>.md (delete inapplicable)

<!-- Write decisions inline ("— because ..."). Mark unresolved points [OPEN: ...] and inferred
defaults *(proposed)*; none may remain at approval. Delete inapplicable lines instead of writing
N/A. Size to the decisions carried (e.g., focused EDA ≈ 2/3–1 page; model/experiment ≈ 1–1.5 pages). -->

## Goal & Success Criteria
- **Objective:** Decision or question served, who acts on it, and why now.
- **Hypotheses:** `H1: ...` (falsifiable claims tested with data, riskiest first).
- **Evaluation ruler:** *(when comparing models, baselines, or arms)* comparator ladder, primary metric + exact denominator, guardrails, threshold/tie-break rule, uncertainty method.
- **Decision rule:** What evidence triggers accept / shadow-only / iterate / reject.
- **Out of scope:** Explicit boundaries.

## Data, Quarantine & Contracts
- **Inputs & grain:** Sources, tables, grain, join keys, eligible population.
- **Split & quarantine:** Discovery/dev vs. validation vs. untouched holdout; quarantined leaky or unverified fields.
- **Outputs:** Exact figures, tables, model bundles, or derived datasets and their contract.
- **Packages:** New third-party packages to install via `uv add` (or `none`).

## Approach
Ordered steps, each traced to a hypothesis:
1. **<Question this step answers>** *(H# · intent: <decision it informs>)* — <method, denominator/scope, parameters, and the table/figure/test that shows it worked>.
2. ...
*(When exploring data: bounded follow-up on structural anomalies is in scope if strictly within the discovery split.)*

- **Why not:** 2–4 one-line bullets on tempting alternatives skipped and why.
- **Open validations:** *(omit owner buckets if solo)* *Stakeholders/Product:* ... · *Data/Engineering:* ...

## Checks
Definition of done as `what must be true · where · how verified`; include only groups that apply:
- **Data & leakage:** `<joins preserve grain & values; future-target perturbation test passes>` · `<location>` · `<assert / pytest>`
- **Behavioral & robustness:** *(when a model or score drives decisions)* `<monotonicity, invariance, lag, cold-start, determinism>` · `<location>` · `<pytest / user run>`
- **Deliverables & acceptance:** `<beats baseline on ruler with CI; artifact/table/figure exists with expected schema>` · `<location>` · `<user run>`
