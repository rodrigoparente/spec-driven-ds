---
name: spec
description: "Drafts or rewrites specs/<NN-name>.md for any DS work (analysis, model, experiment, pipeline, API, fix), sized to the work. Use when a direction is chosen. Not for open design questions (use brainstorm) or small edits to an approved spec."
user-invocable: true
argument-hint: "[spec name or direction]"
---

# Spec

Turn a chosen direction into a concise, verifiable agreement in `specs/<NN-name>.md` for any DS work, sized to the problem. If *what* to build or *how* is still open, stop and suggest `brainstorm`. Small edits to an approved or done spec don't need this skill: propose them in chat per `CLAUDE.md`.

## Process

1. **Inspect context.** Read `specs/context.md` (especially `Glossary`, `Key Decisions`, `Roadmap`), existing `specs/`, and relevant outputs (`nb_summary.py`, `data/` logs), running light `data/` checks (within discovery quarantine) if needed. Use canonical `Glossary` vocabulary throughout.
   - **Pick the `Type`** (`analysis`, `modeling`, `experiment`, `pipeline`, `serving`, `fix`, or a combination) from the `brainstorm` design brief (its triage line or lens), or infer it from the request. Load `.claude/skills/brainstorm/references/lens-<type>.md` and use its *Spec-ready output must pin* list as the coverage checklist (do **not** re-run its interview).
   - If drafting from `## Roadmap`, verify upstream contracts still hold; if earlier findings left this spec open/provisional, suggest a focused `brainstorm` first.
   - Pick the next free `NN` (`Builds on:` lists upstream `<NN-name>` specs). If a prior `approved` spec looks finished, ask whether to close it out.
   - When the spec touches data, delegate non-trivial `data/` audits (joins, provenance, target balance) to the read-only `data-detective` subagent (`.claude/agents/data-detective.md`), passing data paths, split boundaries, and the questions to answer, so raw probes stay out of the main context.
   - Consult the 1–2 relevant references in `.claude/skills/ds-playbook/references/` (`01`–`08`; index in `.claude/skills/ds-playbook/SKILL.md`) that the active lens points to (note durable project decisions to propose for `specs/context.md` `## Key Decisions`).

2. **Carry over from `brainstorm` and close small gaps.** Synthesize directly from a settled `brainstorm` design brief or roadmap without re-interviewing settled choices:
   - `Decided` → inline decisions (*"— because ..."*)
   - `Assumed` → `*(proposed)*`
   - `Open` → `[OPEN: ...]`
   - `Ruled out` → `Why not:`
   - Pre-mortem risks → matching `## Checks` item
   - Open validations → `Open validations:`

   Ask only if 1–2 genuine gaps remain (e.g., success bar, scope boundary, key parameters). If more is open (e.g., no brief and the approach is undecided), stop and suggest `brainstorm`.

3. **Draft from `assets/spec-template.md`.** Keep its 4 sections (`Goal & Success Criteria`, `Inputs, Contracts & Boundaries`, `Approach`, `Checks`) and adapt content to `Type`—delete inapplicable lines instead of writing `N/A`, and size to the work (fix ≈ 1/3 page, pipeline/serving ≈ 1/2–1 page, analysis/modeling/experiment ≈ 1–1.5 pages):
   - **Analysis / modeling / experiment:** keep full DS rigor—falsifiable hypotheses (`H1..Hk`), shared `Evaluation ruler` (comparator ladder, primary metric + exact denominator, guardrails, threshold/tie-break rule, uncertainty method), `Decision rule`, `Split & quarantine`, question-framed steps with denominators (`*(H# · intent: ...)*`) plus one bounded anomaly follow-up allowance when exploratory, and `Data & leakage` + `Behavioral & robustness` checks.
   - **Pipeline / serving / fix:** use observable acceptance criteria (`AC1..ACk`), `Interfaces & failure behavior` (and `Repro` for fixes), change-framed steps (`*(AC# · intent: ...)*`), and **light** `Contract & failure modes` checks—typically 1–3 high-signal items (e.g., re-run/idempotency smoke check, loud failure on bad input, one golden-row parity check, or *"bug no longer reproduces"*). Prefer a reproducible check (script output or a regression test); a fail-then-pass regression test is *recommended, not required*. Avoid heavy SWE ceremony.
   - Write decisions inline where they apply (*"— because ..."*); mark unresolved items `[OPEN: ...]` and defaults/assumptions `*(proposed)*` honestly. Avoid boilerplate code or premature internal function signatures.

4. **Self-check (and optional audit).** Confirm every lens *Spec-ready output must pin* item is covered or explicitly out of scope, every `Approach` step traces to an `H#` or `AC#`, every top risk has a `## Checks` item, there are no contradictions, and no `N/A` filler remains. For high-stakes modeling or evaluation specs, optionally run the read-only `ds-reviewer` subagent (`.claude/agents/ds-reviewer.md`), passing the draft spec path, before presenting the draft.

## Handoff

Save as `Status: draft`. Share a short summary (including `Type`), `[OPEN]` and `*(proposed)*` items, and the file path. If `specs/context.md` needs creation or updates (`Key Decisions`, `Roadmap`), propose them in chat and apply only after confirmation. Stop and wait for explicit approval.
