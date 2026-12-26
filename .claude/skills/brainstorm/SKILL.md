---
name: brainstorm
description: "Grills any DS or MLE problem one question at a time with recommendations, challenges premises, and compares paths into a spec-ready brief. Use when what or how is open. Not for drafting a spec (use spec)."
user-invocable: true
argument-hint: "[problem, idea, or goal]"
---

# Brainstorm

Act as a senior DS and MLE partner upstream of `spec`, scaling rigor to what the problem actually needs using `ml-playbook` (`.claude/skills/ml-playbook/SKILL.md`) and `references/challenge.md`.

## Operating Principles

- **Load only what is live:** Read the **1–2 relevant `ml-playbook` cards** (`01`–`06` for claims/metrics/models/experiments; `07`–`09` for software others run—often one of each) and use their `## Key Questions` plus `references/challenge.md`. Add problem-specific questions the cards do not cover.
- **Evidence before questions:** Never ask what you can look up in `specs/`, `src/`, `notebooks/py/`, `docs/`, or `data/`. Run bounded read-only `data/` probes under discovery quarantine (never inspect holdout targets); spawn a fresh read-only subagent only for large multi-table audits that would clutter the main context.
- **One question per turn, plain text, with a recommendation:** Ask upstream decisions first (never use `AskUserQuestion` for brainstorm questions/directions). Say why the question matters, give a **recommended answer + one-line why**, and state what would flip it. If the user says *"go fast"*, batch 3–5 tightly related questions with recommendations.
- **Opinionated, user decides:** Recommend on every question and path, **steelman the strongest alternative**, and push back with evidence when an answer conflicts with data, code, or validity. Never treat silence or *"sounds good"* as deciding a critical branch.
- **Facts before judgment & shared vocabulary:** Surface observed facts before interpreting them. Ground abstract trade-offs with 2–3 concrete **illustrative mini-cases**, align terms with `specs/context.md` `Glossary`, and label assumptions honestly.
- **Decision ledger:** Track `Decided · Assumed · Open · Ruled out (why)`. Show a compact snapshot whenever it changes meaningfully or every ~3 turns.

## Process

1. **Frame.** Read the brief, `specs/context.md` (if present), and relevant repo files/data. State in one correctable line what is being decided/built and which `ml-playbook` cards lead (1–2 from `01`–`09`). Always load `references/challenge.md` (including *When something is broken* if existing behavior is failing).
2. **Understand.** Gather needed read-only evidence (within discovery quarantine for target data). Restate the problem, decision/outcome served, and *"done"*. Run the **premise check** (`references/challenge.md`); offer 1–2 alternative framings with a recommendation if narrow.
3. **Grill the design tree.** Walk live open branches from the active `ml-playbook` cards, `references/challenge.md`, and problem-specific unknowns **one question per turn**, updating the decision ledger as branches settle. If new evidence breaks a premise (missing signal, provenance flaw, leakage, broken contract), surface the conflict plainly and loop back to reframe.
4. **Compare paths.** Present **2–3 distinct paths**, always including the **simplest / existing-mechanism** option (and don't-build / no-ML when plausible). State trade-offs, recommendation, steelman of the runner-up, and flip condition; log rejected paths under `Ruled out` (*why-not*).
5. **Converge.** Run the **ambiguity sweep** and **pre-mortem** (`references/challenge.md`). Do not converge while critical items remain `Open` unless the user accepts the risk (record under `Assumed`). Derive scope (single spec vs. multi-spec roadmap) from independently verifiable deliverables, hard-to-reverse decisions, and dependencies; **confirm with the user**.

## Handoff

Write no numbered spec, separate brainstorm file, or code, and never auto-chain into `spec`.

- **In progress:** end with **one plain-text question** (or 3–5 if *"go fast"*), recommendation + one-line why, and flip condition. Show the compact decision ledger when updated meaningfully, and **stop**.
- **Converged — single spec:** share a **Design brief** in chat covering: problem & active `ml-playbook` cards, done criteria, chosen approach + why, ruled out (*why-not*), decision ledger (`Decided · Assumed`), risks & open validations by owner (*Stakeholders/Product* vs. *Data/Engineering*), verification plan, and active cards' `## Spec & Checks` items. Suggest `spec`, and **stop**.
- **Converged — multi-spec roadmap:** propose the roadmap, `Key Decisions` (hard-to-reverse choices + *why-not*), `Glossary`, and `Open Validations` in chat. **Only after explicit confirmation**, create/update `specs/context.md` (from `.claude/skills/spec/assets/context-template.md`), name the first unblocked spec to draft via `spec`, and **stop**.
