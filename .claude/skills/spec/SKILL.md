---
name: spec
description: "Drafts or rewrites specs/<NN-name>.md with DS rigor and MLE standards from ml-playbook, sized to the work. Use when a direction is chosen. Not for open design questions or small edits to an approved spec."
user-invocable: true
argument-hint: "[spec name or direction]"
---

# Spec

Turn a chosen direction into a concise, verifiable agreement in `specs/<NN-name>.md`, sized to the decisions it carries. If *what* or *how* is still open, stop and suggest `brainstorm`. Small edits to an approved/done spec do not need this skill (propose them in chat per `CLAUDE.md`).

## Process

1. **Inspect context & load playbook cards.** Read `specs/context.md` (if present), existing `specs/`, and relevant outputs (`nb_summary.py`, `data/` logs), using canonical `Glossary` terms.
   - Select the **1–2 relevant `ml-playbook` cards** (`.claude/skills/ml-playbook/SKILL.md`, `01`–`09`) matching the work—often one DS + one MLE card on hybrid tasks. Use their `## Spec & Checks` items as the coverage checklist (do **not** re-run the `brainstorm` interview).
   - If drafting from `## Roadmap`, verify upstream contracts still hold; if earlier findings left this spec open/provisional, suggest a focused `brainstorm` first.
   - Pick the next free `NN` (`Builds on:` lists upstream `<NN-name>` specs). If a prior `approved` spec looks finished, ask whether to close it out.
   - For data-touching specs, run light bounded read-only `data/` probes within discovery quarantine (spawn a fresh read-only subagent only for large multi-table audits).

2. **Carry over from `brainstorm` and close small gaps.** Synthesize directly from a settled brief or roadmap:
   - `Decided` → inline decisions (*"— because ..."*)
   - `Assumed` → `*(proposed)*`
   - `Open` → `[OPEN: ...]`
   - `Ruled out` → `Why not:`
   - Pre-mortem risks → matching `## Checks` item
   - Open validations → `Open validations:`

   Ask only if 1–2 genuine gaps remain (e.g., success bar, scope boundary, key parameters). If more is open, stop and suggest `brainstorm`.

3. **Draft from `assets/spec-template.md`.** Keep its 4 sections (`Goal & Success Criteria`, `Inputs, Contracts & Boundaries`, `Approach`, `Checks`), delete inapplicable lines instead of writing `N/A`, and size to the decisions it carries:
   - Apply `## Spec & Checks` from the active `ml-playbook` cards (`H1..Hk` / `Evaluation ruler` / `Split & quarantine` where analytical; `AC1..ACk` / `Interfaces & failure behavior` / `Repro` where engineering—use both when mixed).
   - Trace every `Approach` step to an `H#` or `AC#` (*"— because ..."* for inline decisions, `*(proposed)*` for defaults, `[OPEN: ...]` for unresolved points).
   - Keep `## Checks` concrete and proportional (no heavy ceremony, boilerplate code, or premature function signatures).

4. **Self-check (and optional audit).** Confirm every active card's `## Spec & Checks` item is covered or explicitly out of scope, every `Approach` step traces to `H#`/`AC#`, every top risk has a `## Checks` item, and no contradictions or `N/A` filler remain. For high-stakes modeling, evaluation, or contract specs, optionally invoke the read-only `reviewer` subagent (`.claude/agents/reviewer.md`), passing the draft spec path.

## Handoff

Save as `Status: draft`. Share a short summary (including active `ml-playbook` cards), `[OPEN]` and `*(proposed)*` items, and the file path. If `specs/context.md` needs creation/updates (`Key Decisions`, `Roadmap`), propose them in chat and apply only after confirmation. Stop and wait for explicit approval.
