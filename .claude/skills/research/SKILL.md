---
name: research
description: "Researches an external concept, method, paper, library, tool, or domain topic and writes a cited, scannable explainer to docs/research/<NN-name>.md, in quick (web) or deep (web plus papers) mode. Use when asked to learn about, compare, or investigate something outside this repository rather than explore the repo or change project code."
argument-hint: "[topic or question]"
---

# Research

Write a cited, explanatory document in `docs/research/<NN-name>.md` (in the user's language unless told otherwise) in `quick` (web) or `deep` (web plus academic papers) mode.

## Process

1. **Scope first (before any search or file creation).** Ask one short round only for what isn't already stated (use `AskUserQuestion` per `CLAUDE.md` for concrete choices like `Mode` and `Goal`):
   - **Goal:** `learn`, `decide`, `build`, `write`, or `teach`.
   - **Focus & level:** specific angles, constraints, or background (one brief open prompt if unclear).
   - **Mode:** `quick` or `deep` (never default silently).

   After the user replies, check existing `docs/research/` files to pick the next free `NN` prefix (e.g., `01-`, `02-`):
   - `quick`: name the target `docs/research/<NN-name>.md` in one line and proceed.
   - `deep`: share a 3–4 line plan (key questions and proposed `docs/research/<NN-name>.md` filename, inviting a rename) and wait for confirmation before searching.

2. **Research from primary sources.** Follow every claim back to the source that owns it (official docs, source code, specs, first-party APIs, original posts, papers) rather than secondary write-ups, search snippets, or memory. Cross-check key claims with parallel searches and number sources `[1]`, `[2]` as you go.
   - For heavy source fetching/reading—especially `deep` mode (or when researching alongside other work)—delegate the search/reading pass (or parallel topic slices) to a subagent started with a **fresh context window** (in the background when appropriate) so raw pages and full papers do not pollute the main session.
   - `quick`: ~4–6 strong web sources from 2–3 parallel searches.
   - `deep`: everything in `quick`, plus academic papers (ML/science) or primary engineering sources (e.g., specs, RFCs, benchmarks, postmortems):
     - `uv run --no-sync python .claude/skills/research/scripts/papers.py search "query" --limit 10` (Semantic Scholar)
     - `uv run --no-sync python .claude/skills/research/scripts/papers.py search "query" --source arxiv` (arXiv)

     Read full texts where available (for arXiv try `https://arxiv.org/html/<id>`, falling back to `/abs/<id>` and marking `(abstract only)` if only the abstract was read). Aim for ~15–25 cross-checked sources as warranted.

3. **Write `docs/research/<NN-name>.md`.** Create `docs/research/` if needed. Read `references/storyline.md` and follow its scannable-explainer style (tuned to the user's Goal), structure, citation rules, and length targets.

## Handoff

Share the file path and a 2–3 line summary, then stop.
