# Challenge Toolkit

Core questioning moves for `brainstorm`. Use them on any problem—especially when no specialized lens fits—and scale intensity to what is at stake: apply lightly for small, reversible changes, and run the full set for complex or multi-spec work.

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

## Generic Design Tree (when no lens fits)

Use this order for strategy, tooling, or vague goals:
1. Real goal, audience, and decision/outcome served.
2. Fixed constraints (deadline, resources, dependencies, non-negotiables) vs. open degrees of freedom.
3. Current state and existing options already in the repo or workflow.
4. Concrete success criteria and what disqualifies a solution.
5. 2–3 distinct approaches (including do-nothing / simplest), trade-offs, and recommendation.
6. Top failure modes, first reversible step, and open validations by owner.
