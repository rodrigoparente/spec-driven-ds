# <NN-name>

- Status: draft | approved | done
- Code: notebooks/py/<NN-name>.py (and/or src/<module>.py, tests/test_<module>.py)
- Builds on: <NN-name>[, ...] · Research: docs/research/<NN-name>.md (optional, delete if none)

<!-- Write decisions inline where they apply ("— because ..."). Mark unresolved points as
[OPEN: ...] and agent-filled defaults as *(proposed)*. No [OPEN] may remain at approval. -->

## Goal & Scope
- **Objective:** Question to answer or model/pipeline/system to build, and the decision it serves.
- **Success criteria:** Baseline to beat, acceptance bar, or concrete deliverable.
- **Out of scope:** Explicit boundaries to prevent scope creep.

## Data & Contracts
- **Inputs:** Sources, files, tables, or interfaces and key rules (e.g., schema, row grain, join keys, filters, target).
- **Outputs:** Exact files, tables, models, endpoints, or figures produced and their contract (e.g., schema, format, write mode).
- **Packages:** New third-party packages to install via `uv add` (or `none`).

## Approach
Ordered steps with key parameters and invariants. Include as relevant —
modeling: split & leakage boundary, seeds, baseline & candidates, tuning budget, metrics & error slices;
pipelines/services: run mode & trigger, idempotent writes, interfaces, train/serving parity, latency/resource limits.
1. **<Step>** *(intent: <concrete question or decision it serves>)* — <how it works, key parameters, and inspection output (table/figure) if human-reviewed>.
2. ...

- **Why not:** 2–4 one-line bullets on tempting alternatives deliberately skipped and why (label any arbitrary defaults as `*(proposed)*`).

## Checks
Definition of done: every deliverable and the top 3–5 risks, each as `what must be true · where · how verified`
(inline `assert`, `tests/test_<name>.py::<test>`, or `user run` for results only a full run shows):
- `<e.g., train/test windows don't overlap>` · `<notebooks/py/NN-name.py §2>` · `<assert max(train.date) < min(test.date)>`
- `<e.g., join keeps row count>` · `<src/features.py>` · `<tests/test_features.py::test_no_fanout>`
- `<e.g., beats naive baseline MAE>` · `<notebooks/py/NN-name.py §3>` · `<user run: printed metrics table>`
