---
name: review
description: "Read-only adversarial audit of a spec, code diff, notebook, or report against spec fidelity and ml-playbook standards. Use for independent review. Not for editing files or fixing code."
user-invocable: true
argument-hint: "[spec, file, report, or diff]"
context: fork
---

# Review

Perform an independent, read-only senior DS and MLE audit of a draft spec, code diff, notebook, or report in an isolated context. Catch methodological, statistical, and engineering flaws without modifying any file.

## Process

1. **Scope target & load context (strictly read-only).** Never create, edit, or delete files, install packages, or run project entrypoints end to end; never access `.env*` (except `.env.example`/`.env.template`), `~/.ssh`, or raw `notebooks/**/*.ipynb` (use `notebooks/py/*.py` or `nb_summary.py`).
   - Identify the target (`specs/<NN-name>.md`, `git diff` / changed files, `notebooks/py/<NN-name>.py`, or `docs/reports/<NN-name>.md`).
   - Read `specs/context.md` (if present), the active `specs/<NN-name>.md`, relevant executed evidence (`nb_summary.py`, `Read` on `docs/figures/*.png`, `data/` logs when reviewing runs/reports), and the **1–2 relevant `ml-playbook` cards** (`.claude/skills/ml-playbook/SKILL.md`, `01`–`09`).

2. **Audit across three axes.**
   - **Spec Fidelity:** Missing `H#`/`AC#`, steps, or checks; silent scope creep; unapproved dependencies; or code/edits contradicting the approved spec.
   - **DS Rigor** *(per active `ml-playbook` `01`–`06` cards)*: Leakage/provenance flaws, missing anti-leakage tests, scope-before-transform or ruler mismatches, missing behavioral QA, raw counts/denominators/CI errors, unrun pre-baked findings, or causal overclaiming.
   - **MLE Hygiene** *(per active `ml-playbook` `07`–`09` cards)*: Failure/fallback bugs, non-idempotent writes or wall-clock dependencies, hardcoded paths/secrets, broken train/serve or metric parity, unnecessary complexity, or missing observability/rollback checks.

## Handoff

Return findings ranked by severity (`Blocker`, `Warning`, `Note`) with exact `file:line` references, why each fails, and the concrete fix—or state `No blocking issues found` cleanly. Stop without modifying any file.
