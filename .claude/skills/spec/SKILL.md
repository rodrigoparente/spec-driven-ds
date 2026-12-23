---
name: spec
description: "Drafts or rewrites specs/<NN-name>.md before coding. Use when a direction is chosen and needs a verifiable spec, or when revising a draft. Not for small edits to an approved or done spec (propose those in chat)."
argument-hint: "[spec name or direction]"
---

# Spec

Turn a chosen direction into a short, verifiable intent and design agreement in `specs/<NN-name>.md`. If *what* to build or *how* is still open, stop and suggest `brainstorm`. Small changes to an approved or done spec don't need this skill: propose them in chat per `CLAUDE.md`.

## Process

1. **Inspect context.** Read `specs/context.md` (especially `Glossary`, `Key Decisions`, and `Roadmap`), existing `specs/`, and relevant outputs (e.g., `nb_summary.py`, `data/` logs), and do light `data/` checks. Use the `Glossary`'s canonical domain vocabulary throughout the spec.
   - If drafting from `## Roadmap`, check that upstream outputs and contracts still match; if earlier findings left this spec's design open or provisional, stop and suggest a focused `brainstorm` first.
   - Draft one spec at a time; for a new spec, pick the next free `NN` (`Builds on:` lists upstream `<NN-name>` specs for follow-ups, new phases, or moving notebook work into `src/`).
   - If a prior `approved` spec looks finished, ask whether to close it out.
   - For DS/ML work, consult `.claude/skills/ds-playbook/references/` (`01`–`07`; index in `.claude/skills/ds-playbook/SKILL.md`) to sharpen framing/proxy/baseline choices, data contracts, invariants, and `## Checks` (note any new durable framing decisions to propose for `specs/context.md` `## Key Decisions`).

2. **Close small gaps.** When coming directly from a settled `brainstorm`, synthesize directly without re-interviewing settled choices. If 1–2 genuine gaps remain (e.g., scope boundary, success bar, key parameters), ask before drafting.

3. **Draft from `assets/spec-template.md`.** Keep its 4 sections and ordered numbered `## Approach`:
   - Write each decision **in the section it affects**, with a short "— because …" when the reason isn't obvious (including layout exceptions).
   - Give every numbered step in `## Approach` a decision-linked `*(intent: …)*` naming the concrete question or purpose it serves (never vague filler like *"inspect distributions"*), plus *how* it works and key parameters. When a step is meant for human inspection, specify *how* it will be inspected (e.g., compact summary table vs. specific diagnostic figure listed under `Outputs`) so `code` has clear permission to plot instead of defaulting to raw metric dumps.
   - Add a compact **`Why not:`** list (2–4 one-line bullets) capturing the main tempting alternatives deliberately skipped and why.
   - Mark unresolved points inline as `[OPEN: …]` and agent-chosen defaults or assumptions as `*(proposed)*`—label arbitrary defaults honestly instead of inventing confident rationales.
   - Keep specs anchored on contracts, schemas, invariants, and intent—avoid premature internal function signatures or boilerplate code snippets that go stale (inline only compact, decision-rich schemas or shapes when prose is less precise).
   - In `## Checks`, list every deliverable plus the top 3–5 risks (e.g., leakage, join fan-out, silent row drops), each with where it lives and how it is verified. For `src/` modules, prefer testing external behavior and contracts at the highest existing public seam (e.g., module or pipeline entrypoint) rather than brittle internal helpers.
   - Replace vague placeholders (e.g., `"TBD"`, `"handle edge cases"`, `"tune model"`) with concrete choices or `[OPEN]` items.

4. **Self-check.** Confirm every step in `## Approach` earns its place (no arbitrary or unmotivated steps), goal/contracts/approach/checks agree with no contradictions, and every success criterion has a check.

## Handoff

Save as `Status: draft`. Share a short summary, the `[OPEN]` and `*(proposed)*` items, and the path. If `specs/context.md` needs creation (from `assets/context-template.md`) or updates (e.g., new `## Key Decisions`), propose those changes in chat and apply only after confirmation. Stop and wait for explicit approval.
