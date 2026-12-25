---
name: spec
description: "Drafts or rewrites specs/<NN-name>.md before coding. Use when a direction is chosen and needs a verifiable DS spec, or when revising a draft. Not for small edits to an approved or done spec."
user-invocable: true
argument-hint: "[spec name or direction]"
---

# Spec

Turn a chosen direction into a concise, verifiable DS experimental/engineering agreement in `specs/<NN-name>.md`. If *what* to build or *how* is still open, stop and suggest `brainstorm`. Small edits to an approved or done spec don't need this skill: propose them in chat per `CLAUDE.md`.

## Process

1. **Inspect context.** Read `specs/context.md` (especially `Glossary`, `Key Decisions`, `Roadmap`), existing `specs/`, and relevant outputs (`nb_summary.py`, `data/` logs), running light `data/` checks (within discovery quarantine) if needed. Use canonical `Glossary` vocabulary throughout.
   - If drafting from `## Roadmap`, verify upstream contracts still hold; if earlier findings left this spec open/provisional, suggest a focused `brainstorm` first.
   - Pick the next free `NN` (`Builds on:` lists upstream `<NN-name>` specs). If a prior `approved` spec looks finished, ask whether to close it out.
   - Delegate non-trivial `data/` audits (joins, provenance, target balance) to the read-only `data-detective` subagent (`.claude/agents/data-detective.md`), passing data paths, split boundaries, and the questions to answer, so raw probes stay out of the main context.
   - Consult 1–2 relevant references in `.claude/skills/ds-playbook/references/` (`01`–`08`; index in `.claude/skills/ds-playbook/SKILL.md`) to sharpen framing, quarantine, evaluation ruler, behavioral robustness checks, and `## Checks` (note durable project decisions to propose for `specs/context.md` `## Key Decisions`).

2. **Close small gaps.** Synthesize directly from a settled `brainstorm` design brief or roadmap without re-interviewing settled choices. Ask only if 1–2 genuine gaps remain (e.g., success bar, scope boundary, key parameters).

3. **Draft from `assets/spec-template.md`.** Keep its 4 sections concise (~1–1.5 pages), with numbered steps under `## Investigation / Approach`:
   - **Goal, Hypotheses & Decision Rule:** State the objective, concrete testable hypotheses (`H1..Hk`), an **Evaluation ruler** shared by every comparator (comparator ladder, primary metric + exact denominator, guardrails, threshold/tie-break rule as applicable, uncertainty method), and an explicit **Decision Rule** (what evidence accepts, shadows, iterates, or rejects).
   - **Data, Quarantine & Contracts:** Pin inputs/grain, **Split & Quarantine Protocol** (Discovery vs. Validation vs. Untouched Holdout, plus any quarantined unverified/leaky fields), exact outputs, and approved packages.
   - **Investigation / Approach:** Frame every numbered step as the **question it answers** with a decision-linked `*(H# / intent: ...)*`, method, denominator, and inspection output (table or saved figure). For open-ended EDA/audit specs, include one bounded *"Anomaly Follow-Up"* allowance so unexpected DGP findings can be pursued cleanly without dead-ending. Add compact **`Why not:`** bullets (2–4 one-liners) and **`Open validations:`** split by owner (*Stakeholders/Product* vs. *Data/Engineering*).
   - **Checks:** Group verification cleanly into *Data & leakage* (joins, future-target perturbation anti-leakage test, structural nulls), *Behavioral & robustness* (when modeling/scoring: monotonicity, invariance, lag, cold-start, determinism, and task-specific stress checks as applicable), and *Deliverables & acceptance* (`user run`).
   - Write decisions inline where they apply (*"— because ..."*); mark unresolved items `[OPEN: ...]` and defaults/assumptions `*(proposed)*` honestly. Avoid boilerplate code or premature internal function signatures.

4. **Self-check (and optional audit).** Confirm every step earns its place, hypotheses/ruler/quarantine/checks agree with no contradictions, and no `[OPEN]` ambiguity is left unmarked. For high-stakes modeling or evaluation specs, optionally run the read-only `ds-reviewer` subagent (`.claude/agents/ds-reviewer.md`), passing the draft spec path, before presenting the draft.

## Handoff

Save as `Status: draft`. Share a short summary, `[OPEN]` and `*(proposed)*` items, and the file path. If `specs/context.md` needs creation or updates (`Key Decisions`, `Roadmap`), propose them in chat and apply only after confirmation. Stop and wait for explicit approval.
