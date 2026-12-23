# <Project name>

<!-- Project overview: someone reading only this file should understand what the project is,
how it is built, and where it stands, without implementation details.
Rules: ~1–2 pages; rewrite in place, never append history. Keep Summary, Goal, and Architecture;
include Data, Glossary, Key Decisions, Work So Far, and Roadmap as they apply. Never include per-spec
hyperparameters or code. Prefer tables and mermaid diagrams where they read faster than prose.
Delete this comment once filled in. -->

> One-paragraph summary: what this project does, for whom, and where it stands today.

## Goal
The problem, who uses the result, the decision it informs, and what success looks like for the
project as a whole (not per spec).

## Data
| Source | What it is | Grain | Period / size | Notes & provenance status |
|---|---|---|---|---|
| `data/<file>` | ... | ... | ... | ... |

## Architecture
```mermaid
flowchart LR
    raw[(Raw data)] --> nb[Notebooks: exploration]
    raw --> mod[src modules] --> out[(Models / outputs)]
```

| Component | Role | Path | How to run |
|---|---|---|---|
| ... | ... | ... | ... |

**Stack:** main libraries · **External:** services/databases and required credentials by name (see `.env.example`)

## Glossary
Optional: project-specific domain terms where ambiguity causes silent bugs (omit if none). Pick one canonical term and list synonyms under `_Avoid_`.

**Term**:
One- or two-sentence definition of what it is, bolding other **Glossary** terms it references.
_Avoid_: Synonym 1, synonym 2

## Key Decisions
Project-wide choices every spec follows (e.g., target definition, discovery/holdout split, primary metric + denominator, runtime target). Record only choices that are **hard to reverse**, **surprising without context**, and the **result of a real trade-off**.

| Decision | Why | Owner / Open Validations |
|---|---|---|
| ... | ... | Fixed / DS proposal / Pending Stakeholders or Data Eng |

## Work So Far
One row per finished spec (moved here from `Roadmap` at closeout).

| Spec | Summary | Report |
|---|---|---|
| [NN-name](NN-name.md) | One-sentence outcome. | [NN](../docs/reports/NN-name.md) or — |

## Roadmap
Planned specs for the current initiative (or 1–3 lines of next directions if not using a multi-spec plan). Use descriptive slugs (`spec` assigns `NN` when drafted); move finished items to `Work So Far` at closeout and adjust downstream rows when earlier findings change them.

| Planned Spec | Goal & Key Output | Depends On | Notes |
|---|---|---|---|
| `<slug>` | What this spec delivers / hands off. | — or `<slug / NN-name>` | `ready` / `blocked` / `provisional (depends on ...)` |
