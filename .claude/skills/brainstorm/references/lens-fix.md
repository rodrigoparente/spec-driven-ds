# Lens: Bug Fix & Targeted Code Change

## When it applies

Broken code, wrong outputs, failing tests/joins, regressions, performance issues, or small refactors where the task is fixing or improving existing behavior rather than designing a greenfield system.

## Evidence to gather first

- Read the exact error message, stack trace, or observed wrong output, plus the relevant `src/`, `notebooks/py/`, and `tests/` files before proposing fixes.
- Check whether an approved `specs/<NN-name>.md` governs this code—determine if the bug violates the spec (fix keeps spec true) or reveals a flawed assumption in the spec itself.
- Map callers/callees of the affected code (use `code-graph` if the execution flow spans DAGs, notebooks, APIs, or multiple modules and isn't obvious from reading directly).
- Run lightweight read-only reproduction checks if safe (never trigger full project entrypoints or mutating calls unless explicitly requested).

## Design-tree branches

1. **Reproduce & pin observed vs. expected:** Exact failing input, minimal synthetic case, or command, plus what the correct output should be.
   - *Typical default:* Capture the smallest deterministic repro before touching implementation design.
   - *Deviate when:* Bug is intermittent/environment-specific—isolate the triggering condition (order, seed, dtype, null, partition) first.
2. **Competing root-cause hypotheses:** List 2–3 plausible causes ranked by evidence already seen, and pick the cheapest check that rules one out.
   - *Typical default:* Disprove hypotheses with targeted inspection instead of jumping to the first plausible patch.
3. **Blast radius & callers:** Which other notebooks, scripts, DAGs, tests, or saved artifacts depend on this function's output, schema, or side effects?
   - *Typical default:* Check every caller and contract test; flag silent downstream behavior shifts (e.g., row-count or dtype changes).
4. **Smallest correct fix vs. structural fix:** Patch the root cause cleanly with minimal diff, or refactor the underlying design?
   - *Typical default:* Prefer the smallest fix that removes the true root cause and keeps the approved spec true; log structural debt separately rather than bundling risky refactors.
   - *Deviate when:* Patching the symptom leaves the exact same bug trivially re-introducible (e.g., missing invariant or duplicated logic causing drift).
5. **Spec alignment:** Does this fix keep the approved `specs/<NN-name>.md` true, or does it expose a spec flaw / changed contract?
   - *Typical default:* Flag any contract change explicitly so it is proposed as a spec edit rather than silently coded around.
6. **Regression test:** What minimal test fails before the fix and passes after?
   - *Recommended:* One small regression test that fails before and passes after. At minimum, a reproducible before/after check of the repro.

## Common traps

- Guessing a patch from the symptom without reproducing or ranking root-cause hypotheses.
- Fixing a symptom downstream (e.g., adding `dropna()` or `fillna(0)`) instead of fixing the broken join, grain, or dtype upstream.
- Missing callers or downstream artifacts whose outputs silently change.
- Sneaking an unrelated refactor or changing spec behavior without surfacing it.
- Calling a bug fixed without re-running the repro (or a regression test) after the change.

## Playbook refs

- `.claude/skills/ds-playbook/references/05-evaluation-triage.md`

## Spec-ready output must pin

- Minimal repro (input/command) and observed vs. expected behavior
- Root cause confirmed (and competing hypotheses ruled out, with evidence)
- Affected files/callers (blast radius) and whether the approved spec stays true
- Chosen fix approach vs. rejected alternatives (*why-not*, including symptom patches)
- Focused regression test(s) and verification steps (including any `user run` reruns)
