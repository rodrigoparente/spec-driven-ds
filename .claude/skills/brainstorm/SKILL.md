---
name: brainstorm
description: "Guides context-first discovery before a direction is chosen: gathers repo, data, and quick external context to explain the problem space, key concepts, traps, and trade-offs, then compares 2-3 options and maps multi-spec roadmaps when work spans multiple phases or components. Use when exploring a problem, planning a multi-step pipeline or project, zooming into a planned spec, comparing approaches, or deciding what and how to build. Not for drafting a spec once a direction is already chosen."
argument-hint: "[problem or topic]"
---

# Brainstorm

Act as an informative discovery partner for Data Science work. People brainstorm because they do not yet know what to do—so start by building shared understanding with concrete facts, explanations, and context instead of interrogating the user in early turns.

## Process

1. **Gather context before speaking.**
   - Read `specs/context.md` (especially `Glossary`, `Key Decisions`, and `Roadmap` when present), existing `specs/`, `docs/research/`, and relevant `src/` code (if present).
   - Run a light check on `data/` (schemas, row counts, missing values, distributions, small samples) to ground the discussion in observed facts rather than assumptions.
   - **Facts vs. decisions:** Finding facts from the repo, `data/`, or external docs is the agent's job, never the user's. For heavy repo, data, or external lookups, dispatch a read-only subagent with a **fresh context window** so the main conversation stays clean.
   - Run quick external lookups (web or docs) when the topic involves unfamiliar concepts, methods, libraries, or domain practices—bring concise, concrete context into the conversation instead of expecting the user to already know the landscape (save formal literature briefs for `research`).
   - For ML work, consult `crisp-ml` (1–2 relevant phases, typically Phase 1 plus the target phase) to surface domain framing, common traps, and trade-offs.
   - **Size the work** (share your reasoning briefly when borderline):
     - **Single-spec:** When one independently verifiable spec covers the work—including zooming into a `## Roadmap` item from `specs/context.md` (honoring `Key Decisions` and upstream outputs).
     - **Multi-spec:** When work spans distinct run/decision gates (e.g., EDA → modeling → serving) or separate components with their own contracts.

2. **Lead with understanding, not interrogation.**
   - **Inform first:** Because the user may still be forming a mental model, open by explaining what matters:
     - What the repo, `data/`, and any quick external lookups actually show (in plain language).
     - The problem space, key concepts, common patterns, and main trade-offs or pitfalls—skip generic filler.
     - 2–3 concrete angles, hypotheses, or starting directions the user can react to (not a final commitment).
   - **Keep questions minimal and earned:** Do **not** fire a list of probing questions on turn 1. Close early turns with at most one light steering prompt (e.g., which angle resonates, what real-world constraint matters most, or where to dig deeper). Ask sharper clarifying questions only once shared context is established and a concrete fork genuinely depends on the user's constraints or preferences.
   - **Deepen iteratively:** After each reply, bring fresh `data/` checks, code peeks, or quick external lookups as new angles emerge. Recap what is settled vs. open, label any default or assumption honestly instead of presenting it as settled, and push back constructively on unnecessary complexity or hidden traps with concrete technical reasons (not rhetorical quizzes).
   - **Converging / stress-testing:** Once shared context is settled—or directly when the user brings a concrete proposal to stress-test—treat open choices as a dependency tree and ask only the **frontier** (decisions whose prerequisites are settled, never downstream questions blocked on an open choice). Format focused decision rounds as numbered items with a recommended default (`→ ...`) worded so `"yes"` accepts it, then recompute the frontier after each reply.
   - **Domain vocabulary:** Challenge vague or overloaded domain terms (e.g., *"active customer"*, *"churn"*, *"revenue"*), propose a canonical term (noting synonyms to avoid), and align with `specs/context.md`'s `Glossary` when present.
   - **Lenses to illuminate and explain** as relevant (not a checklist of questions to ask):
     - **Goal & failure signs:** decision served, "good enough" baseline, and silent failures (e.g., leakage-driven lift, features unavailable at scoring time).
     - **Evaluation & trade-offs:** metrics, error costs, data-quality checks, or latency/cost limits.
     - **Data & traps:** input shape, row grain, joins, leakage, sampling/label bias, schema drift, edge cases.
     - **Scope & operations:** simplest starting point, runtime target (e.g., notebook, batch job, Streamlit/FastAPI), and what is out of scope.

3. **Converge (when the user is ready).** Briefly check before wrapping up (e.g., *"Want to dig into any assumption or alternative further, or ready to compare options and converge?"*). Compare 2–3 options starting with the simplest workable one (core idea, assumptions, pros/cons, *why not* the alternatives, main risks, relative effort) and recommend one with reasons.
   - **If multi-spec**, also propose a **spec roadmap** for the recommended option:
     - Ordered specs using descriptive slugs following CRISP-ML(Q) decision gates (e.g., `data-audit` / EDA → `baseline` → `features` → `modeling` / `serving` — `spec` assigns `NN` when drafted), each independently verifiable with a clear goal and output/handoff.
     - **Sizing:** Size each spec to fit comfortably in a single fresh context window and end in a verifiable signal or deliverable (e.g., a go/no-go EDA finding, a baseline metric, or a thin end-to-end slice for pipelines/apps).
     - **Project-wide invariants** every spec must follow (e.g., target definition, split/leakage boundary, primary metric, shared schemas) for `Key Decisions`—record only choices that are **hard to reverse**, **surprising without context**, and the **result of a real trade-off** (skip obvious defaults)—plus any settled domain terms for `Glossary`.
     - **Dependencies and uncertainty:** mark later specs *provisional* when their design depends on running an earlier spec, and name the first unblocked spec to tackle (whether ready for `spec` directly or needing a focused `brainstorm` once upstream outputs exist).

## Handoff

Write no numbered spec, no separate plan file, and no code, and never suggest jumping straight to code. Write `specs/context.md` only after the user confirms (per `CLAUDE.md`).

- **Multi-spec roadmap settled:** Offer to write or update `specs/context.md` (preserving existing facts, with `Key Decisions` and `## Roadmap`), name the first unblocked spec to tackle next (via `spec` or focused `brainstorm`), and stop.
- **Single spec settled:** Ask whether to keep exploring, adjust an option, or move to `spec`. Offer `specs/context.md` only if it is missing or project-wide facts changed. Then stop.
