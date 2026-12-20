---
name: code-graph
description: "Maps Python execution flows across Airflow DAGs, notebooks (.ipynb / # %%), CLI/API handlers, and scripts down into helper/utility functions, generating a minimalist offline HTML explorer and Markdown summary. Use when asked to trace or visualize how Python code executes across files."
argument-hint: "[paths...] [--root .] [--max-depth 4]"
---

# Code Graph

Read-only static AST analyzer (`python3`, stdlib only) for mapping how execution flows through a Python project, following `CLAUDE.md`. It never imports or runs project code.

## Process

1. **Run the analyzer** on the requested path(s), or on `--root .`. Only stop to confirm paths for very large monorepos or when the user's scope is unclear:
   ```bash
   python3 .claude/skills/code-graph/scripts/cli.py [paths...] --root .
   ```
   Flags: `--out-dir DIR` (default `<root>/docs/code-graph`), `--name NAME`, `--exclude GLOB` (repeatable), `--max-depth N` (default `4`), `--include-tests`, `--no-notebooks`, `--no-md`. On stdout it prints `files=… flows=… symbols=… calls=… skipped=…`.
2. **Read the Markdown summary** (`docs/code-graph/<name>.md`). It lists flows (DAG wiring, ordered nodes, nested call steps tagged `[if …]`, `[ext]`, `[cycle]`, and `[via …]` for functions passed as callbacks), function signatures, `calls`, and `called_by`.
3. **Keep output grounded:**
   - **Never** make up, drop, or reorder edges, tasks, flows, or callers beyond what the script outputs. Calls marked `[ext]` were not resolved, so do not guess their targets.
   - **Never** execute or import project code. Beyond `CLAUDE.md` guardrails, skip dot-directory agent trees (`.claude/`, `.agents/`, `.cursor/`).
   - Before changing the scripts, read `references/architecture.md`. After changing them, run its verification commands.

## Handoff

Share the key execution flows and module relationships based only on the `.md` output (cite `file:line`), link to the offline explorer (`docs/code-graph/<name>.html`), and stop.
