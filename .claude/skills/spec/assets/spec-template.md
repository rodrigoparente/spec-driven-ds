# <NN-name>

- Status: draft | approved | done
- Code: notebooks/py/<NN-name>.py (and/or src/<module>.py, tests/test_<module>.py)
- Builds on: <NN-name>[, ...] · Research: docs/research/<NN-name>.md (optional, delete if none)

<!-- Write decisions inline ("— because ..."). Mark unresolved points [OPEN: ...] and agent-filled defaults *(proposed)*; none may remain at approval.
Delete any line marked *(when ...)* that does not apply — never write N/A. Size to the decisions it carries (e.g., a small fix ≈ 1/3 page; a model or experiment ≈ 1–1.5 pages). -->

## Goal & Success Criteria
- **Objective:** Decision or problem served, who acts on it, and why now.
- **Hypotheses / acceptance criteria:** `H1: ...` (claims tested with data) and/or `AC1: ...` (behavior that must work) — use either or both.
- **Evaluation ruler:** *(when comparing models, baselines, or arms)* comparator ladder, primary metric + exact denominator, guardrails, threshold/tie-break rule, uncertainty method.
- **Decision rule:** What evidence triggers accept / shadow-only / iterate / reject (or, for software work, what makes it shippable).
- **Out of scope:** Explicit boundaries.

## Inputs, Contracts & Boundaries
- **Inputs & grain:** Sources, tables, grain, join keys, eligible population.
- **Split & quarantine:** *(when outcome/target data is touched)* discovery vs. validation vs. untouched holdout; quarantined leaky/unverified fields.
- **Interfaces & failure behavior:** *(when building something others run, schedule, call, or view)* trigger/schedule and data-arrival gate, idempotency/backfill, request/response or function contract, halt vs. safe fallback on bad input.
- **Repro:** *(when fixing broken behavior)* exact failing input/command, observed vs. expected.
- **Outputs:** Exact files, tables, model bundles, endpoints, or figures and their contract.
- **Packages:** New third-party packages to install via `uv add` (or `none`).

## Approach
Ordered steps, each traced to a hypothesis or acceptance criterion:
1. **<Question this step answers, or change it makes>** *(H#/AC# · intent: <decision it informs>)* — <method, denominator/scope or files touched, parameters, and the table/figure/test that shows it worked>.
2. ...
*(when exploring data: bounded follow-up on structural anomalies is in scope if strictly within the discovery split.)*

- **Why not:** 2–4 one-line bullets on tempting alternatives skipped and why.
- **Open validations:** by owner — *Stakeholders/Product:* ... · *Data/Engineering:* ...

## Checks
Definition of done as `what must be true · where · how verified`; include only groups that apply:
- **Data & leakage:** *(when data is transformed or modeled)* `<joins preserve grain & values; future-target perturbation test passes>` · `<location>` · `<assert / pytest>`
- **Behavioral & robustness:** *(when a model or score drives decisions)* `<monotonicity, invariance, lag, cold-start, determinism>` · `<location>` · `<pytest / user run>`
- **Contract & failure modes:** *(when software is built or fixed)* `<re-run gives identical output; bad input fails loudly; serving output matches training on a golden row; bug no longer reproduces>` · `<location>` · `<smoke test / pytest / user run>`
- **Deliverables & acceptance:** `<beats baseline on ruler with CI; artifact/table/endpoint exists with expected schema>` · `<location>` · `<user run>`
