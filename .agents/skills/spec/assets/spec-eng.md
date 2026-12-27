# <NN-name>

- Status: draft | approved | done
- Code: src/<module>.py, tests/test_<module>.py
- Builds on: <NN-name> · Plan: plans/<NN-name>.md · Research: docs/research/<NN-name>.md (delete inapplicable)

<!-- Write decisions inline ("— because ..."). Mark unresolved points [OPEN: ...] and inferred
defaults *(proposed)*; none may remain at approval. Delete inapplicable lines instead of writing
N/A. Size to the decisions carried (e.g., bug fix ≈ 1/3 page; pipeline/service/feature ≈ 1 page). -->

## Goal & Success Criteria
- **Objective:** Problem or consumer served, who uses/runs it, and why now.
- **Acceptance criteria:** `AC1: ...` (observable, verifiable behaviors that must hold).
- **Shippable bar:** What evidence makes this ready to close out.
- **Out of scope:** Explicit boundaries.

## Inputs, Interfaces & Failure Behavior
- **Inputs & schema:** Sources, input shapes/grain, required fields, upstream constraints.
- **Interfaces & contracts:** CLI/API/function contracts, trigger/schedule, config location, and env secret names (never values).
- **Failure & idempotency behavior:** Halt vs. explicit safe fallback on corrupt/empty/incomplete/stale inputs; logical-date parameterization, atomic overwrite, and backfill/snapshot limits.
- **Repro:** *(only when fixing broken behavior)* exact failing input/command, observed vs. expected.
- **Outputs:** Exact files, tables, endpoints, or artifacts and their schema/contract.
- **Packages:** New third-party packages to install via `uv add` (or `none`).

## Approach
Ordered steps, each traced to an acceptance criterion:
1. **<Change this step makes>** *(AC# · intent: <why it is needed>)* — <files/modules touched, design rationale, and the test or check that proves it worked>.
2. ...

- **Why not:** 2–4 one-line bullets on tempting alternatives skipped and why.
- **Open validations:** *(omit if none)* ...

## Checks
Definition of done as `what must be true · where · how verified`; include only groups that apply:
- **Contract & failure modes:** `<bad/missing/empty input fails loudly or triggers approved fallback; boundary cases handled>` · `<location>` · `<pytest / smoke test>`
- **Idempotency, parity & performance:** *(as applicable)* `<re-run produces identical output; matches offline pipeline on golden row; latency/memory within budget>` · `<location>` · `<pytest / user run>`
- **Deliverables & regression:** `<bug no longer reproduces; artifact/endpoint exists with expected schema>` · `<location>` · `<pytest / user run>`
