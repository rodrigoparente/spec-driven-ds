---
name: brainstorm
description: "Guides interactive discovery before a direction is chosen: clarifies the goal, constraints, data, and trade-offs, compares 2-3 options, and maps multi-spec roadmaps when work spans multiple phases or components. Use when exploring a problem, planning a multi-step pipeline or project, zooming into a planned spec, comparing approaches, or deciding what and how to build. Not for drafting a spec once a direction is already chosen."
argument-hint: "[problem or topic]"
---

# Brainstorm

Act as a discovery partner for DS and MLE work. Clarify the *why* and real constraints before choosing what to build—whether scoping a single spec (standalone or zoomed in from `specs/context.md`'s `## Roadmap`) or mapping a multi-spec initiative.

## Process

1. **Ground in context and size the work.**
   - Read `specs/context.md`, existing `specs/`, `docs/research/`, and relevant `src/` code (if present).
   - Run a light check on `data/` (schemas, row counts, missing values, distributions, small samples) and bring those facts into the conversation instead of asking what the repo or data already answers.
   - **Single-spec:** Use when one independently verifiable spec covers the work—including zooming into a `## Roadmap` item from `specs/context.md` (honoring `Key Decisions` and upstream outputs).
   - **Multi-spec:** Use when work spans distinct run/decision gates (e.g., EDA → modeling → serving) or separate components with their own contracts. If borderline, ask in one line whether to keep one spec or map a roadmap first.
   - For ML work, consult `crisp-ml` (1–2 relevant phases, typically Phase 1 plus the target phase) to sharpen questions, traps, and trade-offs.

2. **Explore through multi-turn dialogue.**
   - **Human-first framing:** Start with 1–2 short **open** questions inviting the user's own hunch, mental model, or expectation (what decision this informs, what they suspect the data will show) before proposing options or menus; say briefly how the answer changes what gets built.
   - **Stay open until clear:** Stay in dialogue and ponderation as long as assumptions, necessity, or trade-offs are still settling—don't rush to multiple-choice menus or wrap up early. Switch to concise options (recommended first) only once choices are genuinely concrete.
   - After each reply, re-check `data/` or code if needed, recap what is settled vs. open, and label any default or guess honestly instead of presenting it as settled.
   - Cover as relevant:
     - **Goal & failure signs:** decision served, "good enough" baseline, and silent failures (e.g., leakage-driven lift, features unavailable at scoring time).
     - **Evaluation & trade-offs:** metrics, error costs, data-quality checks, or latency/cost limits.
     - **Data & traps:** input shape, row grain, joins, leakage, sampling/label bias, schema drift, edge cases.
     - **Scope & operations:** simplest starting point, runtime target (e.g., notebook, batch job, Streamlit/FastAPI), and what is out of scope.
   - **Challenge necessity & surface *why not*:** Question any proposed analysis, feature, or branch that wouldn't change a decision; push back on hidden assumptions, premature complexity, mismatched metrics, and over-specifying later phases before earlier runs reveal the data or results.

3. **Converge (when the user is ready).** Briefly check before wrapping up (e.g., *"Want to probe any assumption or alternative further, or ready to compare options and converge?"*). Compare 2–3 options starting with the simplest workable one (core idea, assumptions, pros/cons, *why not* the alternatives, main risks, relative effort) and recommend one with reasons.
   - **If multi-spec**, also propose a **spec roadmap** for the recommended option:
     - Ordered specs using descriptive slugs (e.g., `data-audit`, `baseline-model`, `scoring-pipeline` — `spec` assigns `NN` when drafted), each independently verifiable with a clear goal and output/handoff.
     - **Project-wide invariants** every spec must follow (e.g., target definition, split/leakage boundary, primary metric, shared schemas) for `Key Decisions`.
     - **Dependencies and uncertainty:** mark later specs *provisional* when their design depends on running an earlier spec, and name the first unblocked spec to tackle (whether ready for `spec` directly or needing a focused `brainstorm` once upstream outputs exist).

## Handoff

Write no numbered spec, no separate plan file, and no code, and never suggest jumping straight to code. Write `specs/context.md` only after the user confirms (per `CLAUDE.md`).

- **Multi-spec roadmap settled:** Offer to write or update `specs/context.md` (preserving existing facts, with `Key Decisions` and `## Roadmap`), name the first unblocked spec to tackle next (via `spec` or focused `brainstorm`), and stop.
- **Single spec settled:** Ask whether to keep exploring, adjust an option, or move to `spec`. Offer `specs/context.md` only if it is missing or project-wide facts changed. Then stop.
