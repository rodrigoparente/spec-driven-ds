# Lens: Modeling & ML Solution Design

## When it applies

Supervised or unsupervised modeling, scoring/ranking, forecasting, target/feature reformulation, or deciding whether ML is warranted over a rule or heuristic.

## Evidence to gather first

- Read the brief, `specs/context.md` (`Glossary`, `Key Decisions`, `Roadmap`), existing `specs/`, `docs/research/`, `src/`, and `data/`.
- Delegate non-trivial `data/` audits to `.claude/agents/data-detective.md` (passing data paths, framing questions, and split boundaries so raw probes stay isolated).
- **Enforce discovery-split quarantine:** never inspect holdout targets during exploration.
- Audit and put observed facts on the table before interpreting:
  - **Key & join integrity** (uniqueness, cardinality, orphans)
  - **Structural nulls vs. zeros** vs. true missingness
  - **Target balance/skew & label maturity/censoring**
  - **Point-in-time provenance** (lookahead, cutoff drift, static or backfilled historical columns)
  - **Matched-entity vs. aggregate shifts** (Simpson's paradox)
  - **Anomalies, caps, sentinels & tail behavior** worth chasing
  - **Within-group outcome contrast** *(where grouped/ranking)*

## Design-tree branches

1. **Decision unit, actionable scope & premise check:**
   - Pin what unit is acted on and which population is eligible at decision time.
   - Ground abstract trade-offs with 2–3 concrete **illustrative mini-cases**.
   - Test for premature solution assumptions: *is ML actually earned*, is the target a weak proxy, and is there historical policy/exposure bias? Offer 1–2 alternative framings when the ask is narrow.
   - Draft initial **testable hypotheses (`H1..Hk`)** and an **ownership split**: *Fixed constraints · DS working proposal · Stakeholder/product trade-offs · Data/engineering provenance checks*.
2. **Feasibility gate (reality check):**
   - Separate factual constraints/rules-outs from open design trade-offs.
   - *Gate:* If missing signal, provenance flaws, or leakage break the framing premise—or reveal a stronger framing—stop, surface the conflict, and **loop back to reframe** before proposing model designs.
3. **Solution shape (simplest baseline first):**
   - Start from the **simplest workable baseline** (heuristic, rule, or existing mechanism—questioning whether ML is earned).
   - Compare **2–3 genuinely distinct directions** (e.g., heuristic/rule vs. supervised model, target/granularity reformulation, upstream data/feature investment vs. higher-capacity architecture).
   - Explicitly separate **information levers** (new signal, better labels, tighter grain) from **algorithm-complexity levers**.
4. **Shared evaluation ruler:**
   - Lock the comparator ladder, primary metric + exact denominator, guardrails, uncertainty method, and decision threshold or tie-break rule (where applicable).
   - Define **falsifying behavioral/robustness tests** upfront (what disqualifies a model even if offline metrics win—e.g., monotonicity, invariance, lag, cold-start, determinism).
5. **Execution order & quarantine map:**
   - Sequence steps by **front-loading the riskiest assumptions** and defining a **Discovery-to-Holdout Quarantine Map** (Discovery vs. Validation vs. Untouched Holdout, plus quarantined unverified/leaky columns) and **risk-ordered hypotheses**.
   - *Typical default:* Earn a simple, leakage-free baseline and validate provenance before investing in higher-capacity models or tuning.
   - *Deviate when:* A hard external constraint (latency, regulatory interpretability, existing contract) rules out certain model families or demands an architecture choice upfront.

## Common traps

- Assuming ML before testing a heuristic or fixing upstream data/eligibility.
- Using unverified "historical" columns that are static or backfilled (silent leakage).
- Comparing models on different feature sets, splits, or denominators (conflating information vs. complexity).
- Inspecting holdout targets during exploration or claiming offline policy metrics equal online causal lift.
- Skipping behavioral/robustness disqualifiers and optimizing a single offline score.

## Playbook refs

- `.claude/skills/ds-playbook/references/01-problem-framing.md`
- `.claude/skills/ds-playbook/references/02-data-audit.md`
- `.claude/skills/ds-playbook/references/03-data-preparation.md`
- `.claude/skills/ds-playbook/references/04-modeling.md`
- `.claude/skills/ds-playbook/references/05-evaluation-triage.md`

## Spec-ready output must pin

- Decision unit, actionable scope, and 2–3 illustrative mini-cases
- Risk-ordered testable hypotheses (`H1..Hk`) and ownership split
- Forensic reality summary, feasibility verdict, and quarantined columns/splits
- **Discovery-to-Holdout Quarantine Map** (exact split boundaries and untouched holdout rules)
- Simplest baseline, chosen direction, and rejected alternatives (*why-not*)
- Shared evaluation ruler (comparator ladder, primary metric + exact denominator, guardrails, threshold/tie-break, uncertainty)
- Information vs. complexity separation and falsifying behavioral/robustness tests
- Open provenance/data-owner vs. stakeholder/product validations
