---
name: code-graph
description: "Render a read-only interactive AST map of a Python project: module dependencies, entrypoints (notebooks, scripts, CLI, API routes), sequential stage walkthroughs with merged call steps, functions, parameters, call-site arguments, and parallel work. Use when the user asks for a mental map of the code, 'code graph', 'graph the functions', 'visualize the code', 'show entrypoints and calls', or 'how does the code connect'."
argument-hint: "[paths or options]"
---

# Code Graph

## Overview

Derive (read-only) a layered, non-redundant **Project Mental Map** directly from Python source files via Python's `ast` module. Project files (`src/`, `notebooks/py/`, `dags/`, `plugins/`, `include/`, `app/`, `pipelines/`, `workflows/`, explicit paths, or root fallback) are the **single source of truth** — the map reflects only what static AST parsing observes and flags dynamic/ambiguous calls instead of guessing edges.

This skill only *renders a view*. It never modifies project source files, specs, or notebooks, and never executes project code. Each view compounds understanding without repeating information (detailed rules live in [extraction.md](references/extraction.md) and [interaction.md](references/interaction.md)):

- **Project Map:** Pan/zoom execution-ordered module & artifact map (`ENTRYPOINTS` → `MODULES` → `HELPERS` → `ARTIFACTS`) with function-count edge labels, reads/writes edges, and pinned card/edge inspection.
- **Dependencies & Config:** Declared & runtime packages (`pyproject.toml`, `requirements*.txt`, operator `PIP_PACKAGES`), third-party imports mapped to files, and structural key/section names split into **DAG & Pipeline**, **Application**, and **Project & Tooling** tables (secrets strictly excluded).
- **Entrypoints:** Sequential step walkthroughs (`notebook`, Airflow `dag`, `__main__`/script, CLI, API) with adaptive `Tasks`/`Stages`/`Phases`/`Steps` subnav, merged repeated calls (`×N`), def-use `uses #N` & literal artifact tags, and once-per-file `Defined in this file (N)` listings.
- **Modules & Diagnostics:** 2-column collapsible function accordions (`Called by`, `Calls`, `Reads`/`Writes`, signatures, param tables, `Stage #N` vs. `Module rank #M` badges), literal artifact accordions, and explicit call cycles / parse errors / unresolved dynamic calls.

## When to Use

- Getting a quick mental map of a project after an AI coding turn or when returning to a repo.
- Reading how entrypoints execute step-by-step (single or multi-notebook pipelines, Airflow DAGs using `with DAG`, `@dag`, `@task`, `@task_group`, Python/Bash/Container/custom operators, or operator-factory helpers, `__main__`/bare scripts, CLI commands, or FastAPI/Flask API routes).
- Inspecting one module at a time: function signatures, parameters, docstrings, who calls each function, and what arguments are passed.

Do **NOT** use to edit project code (`code` skill).

## Source of Truth Contract

- Parse **only** `.py` files via Python's `ast` module (never `.ipynb`, `.env*`, or `~/.ssh`). For **Dependencies & Config**, extract only package specs and structural key/section names — secret files, secret keys/defaults, and raw values are never read or serialized.
- Default scan scope matches `CODE_DEFAULT_DIRS`: `src/`, `notebooks/py/`, `dags/`, `plugins/`, `include/`, `app/`, `pipelines/`, and `workflows/` (falling back to root `*.py` + top-level package directories with `__init__.py` when none exist; skipping `tests/`, `test/`, `data/`, `models/`, `docs/`, `mlruns/`, `wandb/`, etc. unless explicitly targeted or `--include-tests` is passed).
- Never execute project code, import project modules dynamically, or invent edges for dynamic dispatch (`getattr`, subscript lookups, unknown dynamic callbacks). Value references and static call-site callbacks count as uses and resolve where statically known, while genuine unknowns surface on **Diagnostics**.
- Variable def-use (`uses #N`), literal dataset/file artifacts (`mode`/`partition_by`/producer→consumer edges), and explicit concurrency propagation (`⚡`) come strictly from static AST analysis. See [extraction.md](references/extraction.md) for exact rules.

## How to Run

`<skill-dir>` is `.claude/skills/code-graph` (or the directory containing this `SKILL.md`). `code-graph` uses Python 3.11+ stdlib only—run via the project venv (or `python3` directly if Python 3.11+ is on `PATH`):

```bash
uv run --no-sync python <skill-dir>/scripts/render.py
```

Optional arguments:

- `[paths...]` — specific `.py` files or directories to scan instead of the default scope
- `--root PATH` — project root directory (default: `.`)
- `--name NAME` — base filename for outputs (default: sanitized root directory name)
- `--out-dir PATH` — output directory (default: `<root>/docs/code-graph`)
- `--html PATH` / `--mmd PATH` — explicit output paths
- `--include-tests` — include `tests/` and `test_*.py` files

That writes `<out-dir>/<name>.html` (standalone offline interactive **Project Mental Map**) and `<out-dir>/<name>.mmd` (Mermaid `flowchart TD`), and prints a summary line:

```text
files=6 entrypoints=0 notebooks=1 functions=23 calls=25 parallel=0 artifacts=0 stepFlows=1 unused=0 unresolved=0
```

Report only the one-line summary counts and the written `.html` / `.mmd` paths (`open <name>.html` on macOS, `xdg-open` on Linux). Do **NOT** print or paste the `.mmd` diagram contents into the terminal or chat unless the user explicitly asks for Mermaid.

## Architecture — do not rewrite the HTML

```text
scripts/
  astparse.py         file discovery, Jupytext `# %%` & comment sections, command/script targets, Airflow decorators
  resolve.py          cross-file symbols, multi-root/re-export & script/module resolution, calls, artifacts, DAG layers
  stepflow.py         shared spine phase builder, depth-1 closure expansion, transitive reduction, standard Step Flows
  dagflow.py          Airflow DAG tasks, operator/factory expansion, TaskGroups, `>>` & XCom edges, stage grouping
  model.py            orchestrate DAG + Step Flows, active-flow tiers & `execOrder` ranking, categorized configs, JSON & Mermaid
  render.py           CLI entrypoint, single-placeholder compact JSON injection, write HTML + `.mmd`
  graph-template.html static offline Project Mental Map (Sidebar + Tasks/Stages/Steps subnav + Project Map / Modules)
  test_code_graph.py  pytest suite (notebooks, Airflow Classic/TaskFlow, API, CLI, library, security, determinism)
references/
  extraction.md       AST rules, notebook/comment sections, Airflow extraction, resolution, execution order, Step Flow
  interaction.md      adaptive sidebar/stage navigation, collapsible Module rows, separated configs, offline/XSS rules
```

**Division of responsibility.** Pipeline order is strictly acyclic (`astparse` → `resolve` → `stepflow` → `dagflow` → `model` → `render`). Extraction and graph derivation live in the five analysis modules; `model.py` orchestrates `dagflow.build_dag_flows` → `stepflow.build_stepflows(resolved, absorbed_ep_ids=...)`, computes `execOrder`/`tier`, and serializes; `graph-template.html` owns presentation only using strict DOM APIs (`createElement` / `textContent` / `createElementNS`, zero unsafe HTML injection). Never hand-write a custom HTML page; modify the template or Python modules and re-run `render.py`.

**Determinism.** Identical inputs always produce byte-identical `.html` and `.mmd` files.

## Verification

```bash
uv run --no-sync pytest <skill-dir>/scripts/test_code_graph.py -v
uv run --no-sync ruff check <skill-dir>/scripts/
```

## Common Mistakes

- Scanning `.ipynb` files directly instead of `notebooks/py/*.py` (Jupytext mirrors).
- Placing `%%GRAPH_DATA%%` inside comments in `graph-template.html` (`render.py` enforces exact count `== 1`).
- Turning diagnostics into a noisy list of stdlib/pandas/numpy calls (`len`, `pd.read_csv`, `df.groupby`). Only flag genuine dynamic calls, callback params, or untyped project-method matches.
- Using unsafe HTML string injection or CDN assets in `graph-template.html` — it must stay 100% offline (`file://`) and XSS-safe.
