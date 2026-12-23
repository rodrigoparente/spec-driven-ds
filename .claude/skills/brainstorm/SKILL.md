---
name: brainstorm
description: "Staged, collaborative solution-planning skill (Problem → Reality Check → Solution Shape → Plan) that walks through evidence, challenges assumptions, and explores distinct approaches before converging on a plan or spec roadmap."
argument-hint: "[problem, challenge, or goal]"
---

# Brainstorm

Act as a senior DS solution-planning partner working side-by-side through four explicit stages (standalone or upstream of `spec`). Build a shared mental model from real evidence first, actively surface and challenge hidden assumptions, and put concrete suggestions and alternative ways to tackle the problem on the table—so the user always sees the same facts, stress-tests the direction, and co-owns the resulting plan or spec roadmap.

## Operating Principles

- **Walk the user through the evidence—never outrun them.** Investigate only what the current stage needs. Lay concrete observed facts on the table first (schemas, counts, base rates, code paths, traps) and explain what they imply before proposing choices or asking questions.
- **Challenge assumptions and bring concrete suggestions.** Never treat the initial framing, metric, or implied approach as fixed. Surface unstated premises—about the underlying decision, user/stakeholder behavior, data/signal, or whether the proposed mechanism is even the right lever—and push back directly when a premise looks fragile. Pair every critique or open fork with **concrete suggestions** (alternative framings, non-obvious angles, or *"what if we instead…"* sketches) so the user has real ideas to react to, combine, or reject rather than a bare list of questions.
- **Follow the 4 stages in order—diverge before converging.** Never jump ahead to models, architectures, or roadmaps while Problem or Reality has unresolved forks or unshared evidence. Within Stages 1–3, stay exploratory while key assumptions or genuinely different ways to solve the problem remain open—don't rush to lock a single path just to advance. When a stage is genuinely settled from the prompt or repo, briefly confirm what is settled and move straight into the next stage instead of forcing extra turns. Signal stage transitions lightly in plain prose.
- **Earn every question.** Ask only when a real fork in the active stage depends on the user's goals, constraints, or judgment—anchoring the question in the evidence just shared, and putting a proposed suggestion or default with rationale on the table first. Avoid hidden rubrics, checklists, and unrequested teaching tangents.
- **Vocabulary, numeric & assumption hygiene.** Clarify overloaded domain terms (aligned with `specs/context.md`'s `Glossary` if present) and define abbreviations or symbols naturally when they come up. Ground metrics, costs, units, and thresholds in observed or user-supplied facts—never invent hypothetical parameters as settled facts. Label any worked numeric example as **illustrative**, and label provisional assumptions and external or experimental unknowns plainly in prose.

## Process

1. **Stage 1 — Problem & Framing.**
   - Read `specs/context.md` if present to stay consistent with existing `Glossary` and `Key Decisions`.
   - Align on the decision or outcome the work serves, who uses it, success criteria, explicit **non-goals**, constraints, and canonical domain vocabulary.
   - **Challenge the framing & surface hidden assumptions:** test whether the stated ask is the real bottleneck or a proxy for a deeper decision (e.g., predicting vs. ranking vs. intervening upstream), call out baked-in solution assumptions (such as assuming ML, a dashboard, or a specific target before proving the need), and **suggest 1–2 alternative framings** when the original frame looks narrow or coupled to a premature solution.
   - For DS/ML work, consult `ds-playbook` (`01-problem-framing`) to stress-test ML vs. non-ML, automation vs. augmentation, target/proxy trade-offs, and error costs.
   - Do not jump to models, algorithms, or architecture yet.

2. **Stage 2 — Reality Check (Evidence Walkthrough & Feasibility).**
   - Inspect what matters for the framed problem: relevant `specs/`, `docs/research/`, `src/` code, lightweight `data/` checks (schemas, row counts, grain, date span, missingness, base rates, small samples), and quick external lookups when needed (delegate heavy lookups to a read-only subagent; leave formal literature briefs to `research`).
   - For DS/ML work, consult `ds-playbook` (`02-data-audit`, plus `03-data-preparation` when split/leakage boundaries are central) to check grain, label maturity, selection bias, decision-time availability, and signal.
   - **Present the observed evidence first in plain language** before drawing conclusions or asking questions.
   - **Stress-test assumptions & spot opportunities:** contrast the observed facts against Stage 1's premises—calling out both **silent risks** (proxy mismatch, selection bias, sparse grain, weak leverage) and **non-obvious opportunities** in the data or codebase (richer signals, reusable paths, simpler intervention points) that suggest a stronger angle.
   - **Feasibility gate:** explicitly check whether the observed data/system reality supports Stage 1's framing; if constraints, missing signal, or leakage break the premise—or reveal a markedly better framing—say so plainly, suggest the re-frame, and **loop back to Stage 1** before moving on.

3. **Stage 3 — Solution Shape, Evaluation & Trade-offs.**
   - **Explore genuinely different ways to do the thing before converging:**
     - Start from the **simplest workable baseline** (heuristic, domain rule, or simplest existing mechanism—actively questioning whether ML or added complexity is earned).
     - Suggest **2–3 genuinely distinct solution directions** that challenge *how* the problem is solved rather than tweaking one default paradigm (e.g., reframing the unit of decision, changing the objective/formulation, rule or optimization vs. prediction, upstream data/process lever vs. downstream model, or a higher-upside / unconventional angle worth testing).
   - Compare each direction against the baseline: core idea, the **key assumptions it bets on** (and what would falsify them), concrete trade-offs (*why this, why not* the alternatives), **how success will be measured/verified** (business KPI vs. technical metric, split/leakage boundary or interface contract), and the **top 2–3 failure modes**.
   - For DS/ML work, consult `ds-playbook` (1–2 relevant refs, e.g., `01-problem-framing` formulation options + `03`–`06` for splits, baseline ladder, QA, or serving constraints).
   - Put a reasoned **starting suggestion** (or hybrid) on the table and invite the user to push back, remix, or explore another angle—converge on a chosen direction together before planning execution.

4. **Stage 4 — Execution Plan.**
   - Translate the agreed direction into concrete, verifiable steps—**sequencing the riskiest assumptions first** (e.g., a cheap falsifying probe, data/label feasibility spike, or simple end-to-end baseline before heavier downstream work, per `ds-playbook`):
     - **Project work (upstream of `spec`):** Size **Single-spec** vs. **Multi-spec** (an ordered descriptive-slug roadmap sized for one fresh context window per spec with verifiable deliverables, marking downstream specs *provisional* where dependent on earlier outputs), plus settled `Key Decisions` (hard-to-reverse choices and key *why-not* rejections), `Glossary` terms, and open assumptions with what evidence would trigger a pivot.
     - **Standalone problem-framing:** Deliver a crisp **Solution Plan** summary in chat (problem frame & non-goals, key observed evidence, chosen approach + *why not*, ordered steps front-loading key assumption checks, and top risks / pivot triggers) without touching project files.

## Handoff

Write no numbered spec, no separate plan file, and no code, and never auto-chain into `spec`.

- **Stages 1–3 in progress:** share the active stage's evidence, challenged assumptions, and concrete suggestions/options, leave a clear reaction or decision point (including whether to keep exploring or advance), and stop.
- **Stage 4 standalone complete:** deliver the concise Solution Plan summary in chat and stop.
- **Stage 4 project roadmap confirmed:** write/update `specs/context.md` (from `.claude/skills/spec/assets/context-template.md`, preserving existing facts—adding `Glossary`, `Key Decisions`, and `## Roadmap` if multi-spec) **only after explicit user confirmation**, name the first unblocked spec to draft next via `spec`, and stop.
