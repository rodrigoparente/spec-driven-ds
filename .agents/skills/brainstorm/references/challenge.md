# Challenge Toolkit

Core questioning moves for `brainstorm`. Use them across DS and MLE work, scaling intensity to what is at stake: lightly for small, reversible changes, thoroughly for complex or high-stakes work.

## Moves

1. **Premise check (XY problem & real goal):**
   - Ask whether the request describes the real problem or a pre-selected solution to an unstated goal.
   - Pin what decision, action, or outcome changes once the work is done. If nothing changes, question whether to proceed.
2. **Simplest / existing-mechanism / don't-build alternative:**
   - Before designing something new, test whether an existing script, query, rule, config change, manual check, or doing nothing solves most of the problem.
3. **Pre-mortem:**
   - *"It's 3 months later and this failed, misled someone, or got rolled back — why?"*
   - Turn the top 1–3 failure modes into design constraints or verification checks.
4. **Steelman the option not chosen:**
   - When recommending a direction or answering a trade-off question, state the strongest case for the runner-up (not a strawman) so the user can reject it knowingly.
5. **"What evidence would flip this?"**
   - Attach an explicit flip condition to recommendations and major assumptions—the fact, measurement, or constraint that would make you change your mind.
6. **Smallest test that would change our mind:**
   - Prefer a cheap, bounded check (a one-query probe, a minimal repro, a slice audit) before committing to full implementation or infrastructure.
7. **Ambiguity sweep (before converging):**
   - Check for internal contradictions, undefined or overloaded terms (align with `specs/context.md` `Glossary` when present), unstated success bars or denominators, missing failure behavior, and unowned validations.

## When something is broken

Applies whenever existing behavior, data output, or code fails:
1. **Reproduce first:** pin the exact failing input or command, plus observed vs. expected output (if reproducing requires running a full project entrypoint, hand off as `user run` per `AGENTS.md`).
2. **Competing root-cause hypotheses:** rank 2–3 plausible causes by evidence already seen and run the cheapest disproof first.
3. **Read the code path & blast radius:** check callers, downstream tables/artifacts, and contracts (suggest `code-graph` when execution flow spans multiple modules, DAGs, or notebooks and isn't obvious).
4. **Smallest root-cause fix vs. symptom patch:** fix the true root cause cleanly (no blanket `fillna(0)` / `dropna()` patches); park unrelated refactors separately.
5. **Spec check:** confirm whether the approved `specs/<NN-name>.md` still holds or whether the finding exposes a flawed contract.
6. **Before/after verification:** a small regression test that fails before and passes after is *recommended, not required*; at minimum, re-run the repro after the change.

## Generic design tree (always available; add live `ml-playbook` card questions as needed)

1. Real goal, audience, and decision/outcome served.
2. Fixed constraints (deadline, resources, dependencies, non-negotiables) vs. open degrees of freedom.
3. Current state and existing options already in the repo or workflow.
4. Concrete success criteria and what disqualifies a solution.
5. 2–3 distinct approaches (including do-nothing / simplest), trade-offs, and recommendation.
6. Top failure modes, first reversible step, and open validations by owner.
