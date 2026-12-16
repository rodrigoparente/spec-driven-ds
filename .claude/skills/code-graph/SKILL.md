---
name: code-graph
description: "Maps Python execution flows across Airflow DAGs, notebooks (.ipynb / # %%), CLI/API handlers, and scripts down into helper/utility functions, generating a minimalist offline HTML explorer and Markdown summary."
argument-hint: "[paths...] [--root .] [--max-depth 4]"
---

# Code Graph

Read-only static AST analyzer (`python3` stdlib-only) for mapping how execution flows through a Python project.

## Workflow

1. **Run the deterministic analyzer directly** on the requested path(s) or `--root .` (only pause to confirm paths on unusually large monorepos or ambiguous user scope):
   ```bash
   python3 .claude/skills/code-graph/scripts/cli.py [paths...] --root .
   ```
   Useful flags: `--out-dir DIR`, `--name NAME`, `--exclude GLOB`, `--max-depth N` (default `4`), `--include-tests`, `--no-notebooks`, `--no-md`.
2. **Read the generated Markdown summary** (`docs/code-graph/<name>.md` by default) to inspect the verified flows, task → script links, function signatures, and `called_by` callers.
3. **Respond concisely** with:
   - The key execution flows and module relationships grounded strictly in the `.md` output (cite `file:line`).
   - A clickable link to the standalone offline explorer (`docs/code-graph/<name>.html`).

## Rules

- **Never** fabricate, drop, or reorder edges, tasks, flows, or callers outside the deterministic script output.
- **Never** execute or import project code, and **never** read `.env*`, `~/.ssh`, dotdir agent trees (`.claude/`, `.agents/`, `.cursor/`), or raw `.ipynb` outputs directly.
