---
name: code-graph
description: "Render a read-only interactive AST map of a Python project: module dependencies, entrypoints (notebooks, scripts, CLI, API routes), sequential stage walkthroughs with merged call steps, functions, parameters, call-site arguments, and parallel work. Use when the user asks for a mental map of the code, 'code graph', 'graph the functions', 'visualize the code', 'show entrypoints and calls', or 'how does the code connect'."
argument-hint: "[paths or options]"
---

# Code Graph

## Overview

Derive (read-only) a layered, non-redundant **Project Mental Map** directly from Python source files via Python's `ast` module. The source files (`src/`, `notebooks/py/*.py`, or explicit paths) are the **single source of truth** — the map reflects only what static AST parsing observes and flags dynamic/ambiguous calls instead of guessing edges.

This skill only *renders a view*. It never modifies project source files, specs, or notebooks, and never executes project code. Each section compounds understanding without repeating information:

- **Project Map:** Full-viewport pan/zoom project dependency map with tiers stacked top-to-bottom (`ENTRYPOINTS` → `MODULES` → `HELPERS` → `ARTIFACTS`) and modules ordered left-to-right within each tier, function-count edge labels, and `fn ×N` hover chips.
- **Dependencies & Config:** Declared dependencies (`pyproject.toml`, `requirements*.txt`, and runtime operator `PIP_PACKAGES`), third-party imports mapped to files (with submodule resolution for namespace/compound packages such as `google.genai` and `google.cloud.bigquery`), and structural key/section names separated into **DAG & Pipeline** (including `Variable.get(...)` required vs. defaulted key names), **Application**, and **Project & Tooling** configuration (secret files, raw values, and secret defaults strictly excluded).
- **Entrypoints:** Sequential step walkthroughs per entrypoint (`notebook`, Airflow `dag`, `__main__`/script, CLI, API); multi-stage/task/step entrypoints open a 2nd-column navigation menu (`Tasks`/`Stages`/`Steps`) and merge consecutive calls to the same function. Captures full Airflow operator metadata (`task_id`, operator class, `main`, `arguments`, `pyfiles`, safe `metadata`, `outlets`/`inlets`), Dummy/non-delegated operators, and conditional stages (`if ...`). Below the steps on each entrypoint page, a **`Defined in this file (N)`** section lists functions/classes defined in that file once per file, badged `"in flow · step #N"` (jumping to the step) or `"not called directly"`.
- **Modules:** Called modules defining functions/classes (`def`/`class`, including absorbed step scripts numbered by `execOrder`), clearly distinguishing DAG `Stage #N` from topological `Module rank #M`, with 2-column collapsible function rows, file purpose fallback (docstring → leading comment block → operator `task_id`), parent-qualified names when basenames collide (`extract/main.py`), and cross-file call links. Entrypoint files appear once under **Entrypoints** rather than in a duplicate **Modules** subgroup.

## When to Use

- Getting a quick mental map of a project after an AI coding turn or when returning to a repo.
- Reading how entrypoints execute step-by-step (single or multi-notebook pipelines, Airflow DAGs using `with DAG`, `@dag`, `@task`, `@task_group`, Python/Bash/Container/custom operators, or operator-factory helpers, `__main__`/bare scripts, CLI commands, or FastAPI/Flask API routes).
- Inspecting one module at a time: function signatures, parameters, docstrings, who calls each function, and what arguments are passed.

Do **NOT** use to edit project code (`code` skill).

## Source of Truth Contract

- Parse **only** `.py` files via Python's `ast` module (never `.ipynb`, `.env*`, or `~/.ssh`). For **Dependencies & Config**, extract only package specs (`pyproject.toml`, `requirements*.txt`) and structural top-level key/section names (`.env` / credential files and raw config values are never read or serialized).
- Default scan scope: `src/`, `notebooks/py/`, `dags/`, `plugins/`, `include/`, `app/`, `pipelines/`, and `workflows/` (skipping `tests/`, `data/`, `models/`, `docs/`, `mlruns/`, `wandb/`, etc. unless explicitly targeted or `--include-tests` is passed; falling back to root `*.py` and top-level package directories with `__init__.py` when none exist).
- Never execute project code, import project modules dynamically, or invent edges for dynamic dispatch (`getattr`, subscript lookups, dynamic callbacks). Value references (`.transform(fn)`, `type=fn`, UDFs, decorators, parameter defaults, aliases) count as uses rather than `unused`, and static call-site callbacks (`worker_fn=`, `write_batch=`, lambdas, closures) resolve `wrapper → target` edges while flagging genuinely dynamic/unknown values on the **Diagnostics** page.
- Variable dependencies (`uses #N`) and literal dataset/file I/O tags inside each step are derived strictly from static AST variable def-use, `Config.*` literal class constants, and literal path analysis (dataset `zone`/`namespace`/`dataset`, `mode`/`partition_by`, and producer→consumer edges; non-literal paths become `unresolved`); explicit concurrency (`ThreadPoolExecutor`, `ProcessPoolExecutor`, `joblib.Parallel`, `asyncio.gather`) and parallel wrapper helpers (`⚡`) propagate to callers/workers without guessing hidden mutations or side effects.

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
  dagflow.py          Airflow DAG tasks, any operator/factory target expansion, TaskGroups, `>>` edges, stage grouping
  stepflow.py         two-pass flow orchestration, delegated step absorption, `__main__` & phase unwrapping
  model.py            compose model, active-flow tiers & `execOrder` ranking, categorized configs, JSON & Mermaid
  render.py           CLI entrypoint, single-placeholder compact JSON injection, write HTML + `.mmd`
  graph-template.html static offline Project Mental Map (Sidebar + Tasks/Stages/Steps subnav + Project Map / Modules)
  test_code_graph.py  pytest suite (single/multi-notebook, Airflow Classic/TaskFlow, API, CLI, library, security, determinism)
references/
  extraction.md       AST rules, notebook/comment sections, Airflow extraction, chained calls, execution order, Step Flow
  interaction.md      adaptive sidebar/stage navigation, collapsible Module rows, separated configs, offline/XSS rules
```

**Division of responsibility.** `astparse.py`, `resolve.py`, `dagflow.py`, and `stepflow.py` own all extraction and graph derivation; `model.py` composes, computes `execOrder`/`tier`, and serializes; `graph-template.html` owns presentation only using strict DOM APIs (`createElement` / `textContent` / `createElementNS`, zero unsafe HTML injection). Never hand-write a custom HTML page; modify the template or Python modules and re-run `render.py`.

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
