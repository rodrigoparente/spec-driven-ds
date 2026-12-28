---
name: spec
description: "Drafts or rewrites specs/<NN-name>.md as a clear, verifiable agreement for DS, MLE, or software work. Use when a direction is chosen. Not for open design questions or small edits to an approved spec."
user-invocable: true
argument-hint: "[spec name or direction]"
---

# Spec

Turn a chosen direction into a concise, verifiable agreement in `specs/<NN-name>.md`. If *what* or *how* is still genuinely open, stop and suggest `/brainstorm`. Localized amendments to an `approved` spec do not need this skill (propose them in chat per `AGENTS.md`).

## Process

1. **Gather context from wherever the work starts.**
   - Read `specs/context.md` (if present), prior `specs/`, `docs/research/`, `docs/reports/`, and relevant code/outputs (using canonical `Glossary` terms). Pick the next sequential `NN` (`Builds on:` lists upstream `<NN-name>` specs). If a prior `approved` spec looks finished, ask whether to close it out.
   - *Data-touching work:* run bounded read-only `data/` probes without peeking at holdout targets (delegate large multi-table audits to a fresh read-only subagent). Stick to shell tools, Python stdlib, or already-installed venv libraries; if binary files (`.parquet`, `.xlsx`, etc.) lack an installed reader, report the file inventory and either ask to install a reader or list it under `Packages:`.
   - *Code-touching work:* inspect relevant `src/`, `notebooks/py/`, `tests/`, and callers (suggest `/code-graph` if execution flows span multiple modules).
   - *Playbook cards:* consult `.agents/playbook/README.md` and load whichever cards apply (typically 1–3; skip irrelevant ones). Treat their `## Spec & Checks` items as a **minimum floor / blind-spot check** — think independently and add whatever task-specific contracts, edge cases, or domain checks the problem actually needs.
   - *Readiness check:* if major decisions remain open (more than 1–2 small gaps), stop and suggest `/brainstorm`.

2. **Close small gaps.** Ask only if 1–2 genuine gaps remain (success bar, scope boundary, key contract). Otherwise synthesize directly from the upstream Design brief, research, report, or user request (distilling settled decisions, not dumping exploratory tangents)—recording settled decisions inline (`— because ...`), top 2–4 ruled-out paths under `Why not`, pre-mortem risks as `## Checks` / `Out of scope` / `Open validations`, defaults as `*(proposed)*`, and unresolved items as `[OPEN: ...]`.

3. **Draft `specs/<NN-name>.md`.**
   - Pick `assets/spec-ds.md` for analytical, modeling, or experimentation work, or `assets/spec-eng.md` for pipelines, services, CLIs, modules, refactors, or bug fixes.
   - For hybrid work, combine the relevant sections cleanly under one spec.
   - For small bug fixes, keep it ~1/3 page (`Repro` → root cause & fix → regression check).
   - Trace every `## Approach` step to an `H#` or `AC#`, and write concrete, proportional `## Checks` items (`what must be true · where · how verified`).

4. **Self-check.** Confirm every `H#`/`AC#` is testable, every `## Approach` step traces to one, top risks and applicable `ml-playbook` blind spots are covered (or intentionally out of scope), no contradictions or `N/A` filler remain, and length matches the work. Note that `/review` is available on demand before approval for high-stakes specs.

## Standards

- **Falsifiable & verifiable:** Every `H#`/`AC#` states an observable bar, schema, or behavior — never vague adjectives like *"fast"*, *"clean"*, or *"works well"*.
- **Right altitude:** Pin contracts, data shapes, invariants, edge cases, and *why* (`— because ...`). Skip line-by-line pseudocode, boilerplate, and premature internal helper signatures.
- **Crisp boundaries:** Explicit `Out of scope` and `Why not` keep `code` focused and prevent re-litigating settled choices later.
- **Honest uncertainty:** Mark inferred defaults `*(proposed)*` and unresolved blockers `[OPEN: ...]`. Delete inapplicable lines instead of writing `N/A`.
- **Proportional size:** Match the spec to the decisions carried (e.g., small bug fix ≈ 1/3 page; focused EDA or module ≈ 2/3–1 page; model/experiment/service ≈ 1–1.5 pages).

## Handoff

Save as `Status: draft`. Share a short summary (including `ml-playbook` cards consulted), `[OPEN]` and `*(proposed)*` items, and the file path. (Evergreen facts are promoted to `specs/context.md` at spec closeout, not while drafting.) Stop and wait for explicit approval.
