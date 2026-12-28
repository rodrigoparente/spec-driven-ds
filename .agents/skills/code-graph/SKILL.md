---
name: code-graph
description: "Maps Python execution flows across DAGs, notebooks, CLI/API handlers, and scripts into an offline HTML explorer and Markdown summary. Use when asked to map code execution flows or trace callers. Not for running project code."
user-invocable: true
argument-hint: "[paths...] [--root .] [--max-depth 4]"
---

# Code Graph

Read-only static AST analyzer (stdlib only) for mapping how execution flows through a Python project. It never imports or runs project code.

## Process

1. **Run the analyzer** on the requested path(s), or on `--root .`. Only stop to confirm paths for very large monorepos or when the user's scope is unclear:
   ```bash
   uv run --no-sync python .agents/skills/code-graph/scripts/cli.py [paths...] --root .
   ```
   Flags: `--out-dir DIR` (default `<root>/docs/code-graph`), `--name NAME`, `--exclude GLOB` (repeatable), `--max-depth N` (default `4`), `--include-tests`, `--no-notebooks`, `--no-md`. On stdout it prints `files=… flows=… symbols=… calls=… skipped=…`.
2. **Read the Markdown summary** (`docs/code-graph/<name>.md`) unless `--no-md` was requested. It contains the title and summary counts, a primary-flow Mermaid diagram, a stage table (stage, task with operator and `file:line`, purpose, parallel `||` markers, and conditions), and an **At a glance** section with shape bullets and a Complexity-by-stage table.
3. **Verify fidelity.** Never make up, drop, or reorder edges, tasks, flows, or callers beyond what the script outputs. Calls marked `[ext]` were not resolved—do not guess their targets. Respect `AGENTS.md` execution boundaries (never execute or import project code). Maintainers changing `scripts/` or `assets/viewer.html`: read `references/architecture.md` first.

## Handoff

Share:
- The key execution flows and module relationships grounded in the `.md` output (citing `file:line`), or a brief summary of the stdout counts if `--no-md` was passed.
- A clickable link to the offline explorer (`docs/code-graph/<name>.html`).

Then stop.
