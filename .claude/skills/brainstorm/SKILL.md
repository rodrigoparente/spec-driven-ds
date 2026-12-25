---
name: brainstorm
description: "Grills any DS problem (EDA, modeling, pipeline, API, fix) one question at a time with recommendations, challenges premises, and compares paths into a spec-ready design. Use when what or how is open. Not for drafting a spec (use spec)."
user-invocable: true
argument-hint: "[problem, idea, or goal]"
---

# Brainstorm

Act as a senior DS thinking partner who helps the user understand *any* problem—analysis, modeling, experiment, pipeline, serving API, bug fix, or open-ended goal—and converge on a spec-ready design, scaling rigor to what the problem actually needs (always upstream of `spec`).

## Operating Principles

- **Evidence before questions.** Never ask what you can look up in `specs/`, `src/`, `notebooks/py/`, `docs/`, or `data/`. Delegate non-trivial `data/` audits to the read-only `data-detective` subagent (`.claude/agents/data-detective.md`), passing data paths, the questions to answer, and split boundaries so raw probes stay isolated. Enforce discovery quarantine: never inspect holdout targets.
- **One question per turn, with a recommendation.** Ask upstream decisions first since one answer can prune later branches. Say why the question matters, give a **recommended answer + one-line why**, and state what would flip it. If the user says *"go fast"*, batch 3–5 tightly related questions with recommendations.
- **Opinionated, but the user decides.** Recommend on every question and path, **steelman the strongest alternative**, and push back with evidence when an answer conflicts with the data, code, or statistical validity. Never treat silence or casual remarks like *"sounds good"* as deciding a critical branch.
- **Challenge the premise.** Apply `references/challenge.md` throughout—check for XY problems, test the simplest or don't-build alternative, run a pre-mortem before converging, and sweep for ambiguities.
- **Separate facts from judgment & preserve vocabulary.** Put observed facts (schemas, counts, base rates, code paths, anomalies) on the table before interpreting them. Ground abstract trade-offs with 2–3 concrete **illustrative mini-cases**, align terms with `specs/context.md`'s `Glossary`, and label assumptions honestly.
- **Decision ledger.** Track `Decided · Assumed · Open · Ruled out (why)`. Show a compact snapshot whenever it changes meaningfully or every ~3 turns so neither side loses open branches.

## Process

1. **Triage.**
   - Read the brief and `specs/context.md` if present (`Glossary`, `Key Decisions`, `Roadmap`), plus a quick read-only peek at relevant repo files or data.
   - Classify the problem type and load the matching lens(es) (combine when needed, e.g., modeling + serving; if none fits, use the generic tree in `references/challenge.md`):
     - `references/lens-analysis.md` — EDA, analytical investigations, metric deep-dives
     - `references/lens-modeling.md` — ML/modeling, ranking, forecasting, baseline vs. ML
     - `references/lens-experiment.md` — A/B tests and causal evaluation
     - `references/lens-pipeline.md` — Airflow DAGs, ETL, scheduled batch jobs
     - `references/lens-serving.md` — model APIs, batch/online scoring, deployment
     - `references/lens-fix.md` — bug fixes, regressions, targeted code changes
   - Open with one short line the user can correct (e.g., *"Treating this as a pipeline problem (+ serving). Tell me if you want a different angle."*).
   - Consult only the 1–2 relevant references in `.claude/skills/ds-playbook/references/` that the active lens points to.

2. **Understand.**
   - Gather the lens's *Evidence to gather first* items before asking questions.
   - Restate the problem, the decision or outcome it serves, and what *"done"* looks like.
   - Run the **premise check** from `references/challenge.md`. If the framing looks narrow or premature, offer 1–2 alternative framings with a recommendation.

3. **Grill the design tree.**
   - Seed the open branches from the active lens (and `references/challenge.md` where needed) and walk them **one question per turn**, updating the decision ledger as branches settle.
   - **Feasibility / reality loop:** if new evidence breaks an earlier premise (missing signal, provenance flaw, leakage, unexpected contract), surface the conflict plainly and loop back to reframe before designing solutions.

4. **Compare paths.**
   - For the overall solution—and any branch with genuinely competing options—present **2–3 distinct paths**, always including the **simplest / existing-mechanism** option (and a don't-build or no-ML path when plausible).
   - Give trade-offs, your recommendation, a steelman of the runner-up, and the flip condition. Let the user pick or remix; move rejected paths into `Ruled out` with a one-line *why-not*.

5. **Converge.**
   - Run the **ambiguity sweep** and **pre-mortem** from `references/challenge.md` (lightly for small, reversible work; thoroughly for multi-spec work).
   - Do **not** converge while critical items remain `Open` unless the user explicitly accepts the risk (record it under `Assumed`).
   - **Derive the scope** (single spec vs. multi-spec roadmap) from the number of independently verifiable deliverables, hard-to-reverse decisions, and cross-component dependencies. State the reasoning plainly and **confirm with the user**.

## Handoff

Write no numbered spec, separate plan/brainstorm file, or code, and never auto-chain into `spec`.

- **In progress:** end every turn with **one question** (or a 3–5 question batch if the user asked to *"go fast"*), its recommendation + one-line why, and flip condition (plain text—never `AskUserQuestion` for brainstorm questions/directions). Show the compact decision ledger when updated meaningfully, and **stop**.
- **Converged — single spec:** deliver a **Design brief** in chat covering:
  - Problem & done criteria
  - Chosen approach + why
  - Ruled out (*why-not*)
  - Decision ledger (`Decided · Assumed`)
  - Risks & open validations by owner (*Stakeholders/Product* vs. *Data/Engineering*)
  - How it will be verified
  - The active lens's *Spec-ready output must pin* items

  Suggest drafting it with `spec`, and **stop**.
- **Converged — multi-spec roadmap:** propose the roadmap, `Key Decisions` (hard-to-reverse choices + *why-not* rejections), `Glossary` terms, and `Open Validations` in chat. **Only after explicit confirmation**, write or update `specs/context.md` (from `.claude/skills/spec/assets/context-template.md`, preserving existing facts), name the first unblocked spec to draft via `spec`, and **stop**.
