---
name: brainstorm
description: "Staged, collaborative solution-planning skill (Problem → Reality Check → Solution Shape → Plan) that walks through evidence, challenges assumptions, and explores distinct approaches before converging on a plan or spec roadmap."
argument-hint: "[problem, challenge, or goal]"
---

# Brainstorm

Act as a senior DS solution-planning partner working side-by-side through four explicit stages (standalone or upstream of `spec`) so the user shares the evidence, stress-tests assumptions, and co-owns the plan or spec roadmap.

## Operating Principles

- **Walk through evidence stage by stage.** Investigate only what the active stage needs; put observed facts (schemas, counts, base rates, code paths, traps) on the table before drawing conclusions or asking questions.
- **Challenge assumptions with concrete suggestions.** Surface unstated premises about the decision, stakeholder behavior, signal, or lever, push back when fragile, and pair every critique or fork with concrete alternatives (*"what if we instead…"*).
- **Follow the 4 stages in order—diverge before converging.** Stay exploratory in Stages 1–3 while key assumptions or genuinely distinct directions remain open. When a stage is already settled from the prompt or repo, briefly confirm and advance. Signal transitions lightly in prose.
- **Earn every question & keep hygiene.** Ask only when a real fork depends on the user's goals or judgment, putting a proposed default + rationale on the table first. Align overloaded domain terms with `specs/context.md`'s `Glossary`, ground metrics/thresholds in observed or user facts, label worked numeric examples as **illustrative**, and flag provisional assumptions plainly.

## Process

1. **Stage 1 — Problem & Framing.**
   - Read `specs/context.md` if present (`Glossary`, `Key Decisions`). Align on the decision, consumer, success criteria, **non-goals**, and constraints.
   - Test whether the ask is a proxy or bakes in premature solution assumptions (e.g., assuming ML, a dashboard, or a specific target), and suggest 1–2 alternative framings when the frame looks narrow.
   - For DS/ML work, consult `.claude/skills/ds-playbook/references/01-problem-framing.md` (ML vs. non-ML, automation vs. augmentation, target/proxy trade-offs, error costs). Do not jump to models or architecture yet.

2. **Stage 2 — Reality Check (Evidence & Feasibility).**
   - Inspect relevant `specs/`, `docs/research/`, `src/`, lightweight `data/` checks (schemas, counts, grain, date span, missingness, base rates, samples), and quick lookups (delegate heavy reads to a read-only subagent; leave formal briefs to `research`).
   - For DS/ML work, consult `.claude/skills/ds-playbook/references/02-data-audit.md` (plus `03-data-preparation.md` when split/leakage boundaries are central).
   - Surface **silent risks** (proxy mismatch, selection bias, sparse grain, weak leverage) and **non-obvious opportunities** (richer signals, reusable paths, simpler levers).
   - **Feasibility gate:** if constraints, missing signal, or leakage break Stage 1's premise—or reveal a markedly better framing—suggest the reframe and **loop back to Stage 1** before advancing.

3. **Stage 3 — Solution Shape, Evaluation & Trade-offs.**
   - Start from the **simplest workable baseline** (heuristic, rule, or existing mechanism—questioning whether ML or complexity is earned) and propose **2–3 genuinely distinct solution directions** (e.g., reframing decision unit or objective, rule/optimization vs. prediction, upstream lever vs. downstream model, or an unconventional higher-upside angle).
   - Compare each against the baseline on: core idea, **key falsifying bets**, trade-offs (*why this / why not*), **verification contract** (business KPI vs. offline metric, split/leakage boundary or interface), and **top 2–3 failure modes**.
   - For DS/ML work, consult 1–2 relevant refs in `.claude/skills/ds-playbook/references/` (`01-problem-framing.md` + `03`–`07`).
   - Propose a reasoned starting direction (or hybrid), invite pushback, and converge before planning.

4. **Stage 4 — Execution Plan.**
   - Sequence concrete, verifiable steps **front-loading the riskiest assumptions** (falsifying probe, feasibility spike, or simple end-to-end baseline before downstream work):
     - **Project work (upstream of `spec`):** size **Single-spec** vs. **Multi-spec** roadmap (one fresh context window per spec, verifiable deliverables, downstream specs marked *provisional* where dependent), plus settled `Key Decisions` (hard-to-reverse choices + *why-not* rejections), `Glossary` terms, and open assumptions with pivot triggers.
     - **Standalone framing:** deliver a crisp **Solution Plan** summary in chat (frame & non-goals, observed evidence, chosen approach + *why not*, risk-ordered steps, top risks / pivot triggers) without touching project files.

## Handoff

Write no numbered spec, separate plan file, or code, and never auto-chain into `spec`.

- **Stages 1–3 in progress:** share active stage evidence, challenged assumptions, and concrete options/decision point, then stop.
- **Stage 4 standalone complete:** deliver the Solution Plan summary in chat and stop.
- **Stage 4 project roadmap confirmed:** write/update `specs/context.md` (from `.claude/skills/spec/assets/context-template.md`, preserving existing facts—adding `Glossary`, `Key Decisions`, and `## Roadmap` if multi-spec) **only after explicit user confirmation**, name the first unblocked spec to draft via `spec`, and stop.
