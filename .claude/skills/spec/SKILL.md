---
name: spec
description: "Drafts a verifiable spec in specs/<NN-name>.md before coding, or rewrites one when the user asks. Use when a direction is chosen and a new task, experiment, pipeline, or app change needs a spec, or when revising a draft. Not for small edits to an approved spec (propose those in chat)."
argument-hint: "[spec name or direction]"
---

# Spec

Turn a chosen direction into a short, verifiable agreement in `specs/<NN-name>.md`. If *what* to build or *how* is still open, stop and suggest `brainstorm`. Small changes to an approved spec don't need this skill: propose them in chat per `CLAUDE.md`.

## Process

1. **Inspect context.** Read `specs/context.md` (especially `Key Decisions` and `Roadmap`), existing `specs/`, and relevant outputs (e.g., `nb_summary.py`, `data/` logs), and do light `data/` checks.
   - If drafting from `## Roadmap`, check that upstream outputs and contracts still match; if earlier findings left this spec's design open or provisional, stop and suggest a focused `brainstorm` first.
   - Draft one spec at a time; for a new spec, pick the next free `NN` (`Builds on:` lists upstream `<NN-name>` specs for follow-ups, new phases, or moving notebook work into `src/`).
   - If a prior `approved` spec looks finished, ask whether to close it out.
   - For ML work, consult `crisp-ml` (1–2 matching phases) to inform contracts, invariants, and `## Checks`.

2. **Close small gaps.** If 1–2 concrete details are missing (e.g., scope boundary, success bar, key parameters), ask before drafting.

3. **Draft from `assets/spec-template.md`.** Keep its 4 sections:
   - Write each decision **in the section it affects**, with a short "— because …" when the reason isn't obvious (including layout exceptions).
   - Mark unresolved points inline as `[OPEN: …]` and defaults you filled in as `*(proposed)*`.
   - In `## Checks`, list every deliverable plus the top 3–5 risks (e.g., leakage, join fan-out, silent row drops), each with where it lives and how it is verified.
   - Replace vague placeholders (e.g., `"TBD"`, `"handle edge cases"`, `"tune model"`) with concrete choices or `[OPEN]` items.

4. **Self-check.** Confirm goal, contracts, approach, and checks agree with no contradictions, and that every success criterion has a check.

## Handoff

Save as `Status: draft`. Share a short summary, the `[OPEN]` and `*(proposed)*` items, and the path. If `specs/context.md` doesn't exist yet, offer to create it from `assets/context-template.md` (write only if confirmed). Stop and wait for explicit approval.
