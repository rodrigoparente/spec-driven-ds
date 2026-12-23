# <NN-name>

- Status: draft | approved | done
- Code: notebooks/py/<NN-name>.py (and/or src/<module>.py, tests/test_<module>.py)
- Builds on: <NN-name>[, ...] · Research: docs/research/<NN-name>.md (optional, delete if none)

<!-- Write decisions inline where they apply ("— because ..."). Mark unresolved points as
[OPEN: ...] and agent-filled defaults as *(proposed)*. No [OPEN] or *(proposed)* may remain at approval. -->

## Goal, Hypotheses & Decision Rule
- **Objective:** Decision or problem served, who acts on it, and why now.
- **Hypotheses:** `H1: ...` · `H2: ...` (concrete falsifiable claims tested here).
- **Evaluation ruler:** Comparator ladder (e.g., heuristic → simple model → candidate), primary metric + exact denominator, secondary/guardrail metrics, threshold/tie-break rule (as applicable), and uncertainty method (e.g., cluster-paired bootstrap).
- **Decision rule:** What evidence triggers accept / shadow-only / iterate / reject (and minimum required lift).
- **Out of scope:** Explicit boundaries to prevent scope creep.

## Data, Quarantine & Contracts
- **Inputs & grain:** Sources, tables, exact decision grain, join keys, and actionable/eligible population filter.
- **Split & quarantine:** Discovery vs. validation vs. untouched holdout boundaries; any unverified/leaky fields quarantined from primary use.
- **Outputs:** Exact files, tables, model bundles, or figures produced and their contract.
- **Packages:** New third-party packages to install via `uv add` (or `none`).

## Investigation / Approach
Ordered question-framed steps with parameters, denominators, and invariants:
1. **<Question this step answers>** *(H# / intent: <decision it informs>)* — <method, exact denominator/split scope, parameters, and table/figure output>.
2. ...
*(For exploratory/audit specs: bounded follow-up on structural anomalies surfaced during Step 1–N is in scope if strictly within the discovery split.)*

- **Why not:** 2–4 one-line bullets on tempting alternatives deliberately skipped and why.
- **Open validations:** Questions outside the data split by owner — *Stakeholders/Product:* ... · *Data/Engineering:* ...

## Checks
Definition of done: every deliverable and top risk as `what must be true · where · how verified`:
- **Data & leakage:** `<e.g., joins preserve grain & values; future-target perturbation test passes>` · `<location>` · `<assert / pytest>`
- **Behavioral & robustness:** `<e.g., monotonicity, invariance, lag, cold-start, determinism, and task-specific checks>` · `<location>` · `<pytest / user run>`
- **Deliverables & acceptance:** `<e.g., beats baseline on ruler with CI; artifact schema valid>` · `<location>` · `<user run>`
