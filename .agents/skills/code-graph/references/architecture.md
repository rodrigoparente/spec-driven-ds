# code-graph architecture

Read this before changing anything under `scripts/` or `assets/viewer.html`.

## Pipeline

```mermaid
flowchart LR
  cli["cli.py"] --> discover["discover.py"] --> parse["parse.py"] --> resolve["resolve.py"] --> adapters["adapters/"] --> render["render.py"]
```

## Layout

```
scripts/
├── cli.py          entry point: args, pipeline, output writing
├── render.py       HTML + Markdown output
├── core/           shared foundations
│   ├── model.py        IR dataclasses
│   ├── ast_utils.py    AST helpers
│   └── resolve.py      callee resolution, called_by index, call trees
├── parsing/        source files -> IR
│   ├── discover.py     safe file discovery
│   ├── parse.py        per-file symbols, imports, cells
│   ├── parse_calls.py  ordered call sites
│   └── parse_nb.py     .ipynb and `# %%` cells
└── adapters/       parsed files -> flows (one adapter per flow kind)
```

| Module | Responsibility |
|---|---|
| `cli.py` | Parses arguments, validates `--name` (`^[a-z0-9._-]+$`) and `--max-depth >= 1`, runs the pipeline, and writes outputs (refusing to write through any symlinked destination). |
| `core/model.py` | IR dataclasses (`ParsedFile`, `Symbol`, `CallRef`, `Flow`, `FlowNode`, `StepItem`, …) plus `to_json`. Fields marked `metadata=INTERNAL` are resolution-only state and are never serialized. |
| `core/ast_utils.py` | Shared AST helpers: `unparse`, `format_call_args`, `terminal_name`, `decorator_name`, `literal_str`, `kwarg`, `first_paragraph`, and `if_branches` (condition labels for if/elif/else). |
| `core/resolve.py` | `ProjectContext` lookup tables, `resolve_callee`, the reverse `called_by` index, and `build_call_steps` / `symbol_steps` (bounded call trees). |
| `parsing/discover.py` | Safe file discovery (see below). |
| `parsing/parse.py` | Per-file extraction: module name, imports, functions/methods/nested functions with signatures, and notebook cells. |
| `parsing/parse_calls.py` | `CallCollector`: ordered call sites carrying `assigned_to`, `condition`, and `await`, plus `x = Cls(...)` bindings. |
| `parsing/parse_nb.py` | Code-cell sources and markdown headings from `.ipynb` (outputs are never read), and `# %%` / `# COMMAND ----------` cells. |
| `adapters/` | Turn parsed files into `Flow`s; `run_adapters` assigns owners, orders flows, and links them. |
| `render.py` | `render_html` (injects JSON into `assets/viewer.html`) and `render_markdown`. |

Dependencies point one way: `core` imports nothing from the other packages, `parsing` imports only `core`, and `adapters` import `core` and `parsing`.

`scripts/` is the import root: `cli.py` puts it on `sys.path`, and modules import each other by package path (`from core.model import ...`). Each package (`core/`, `parsing/`, `adapters/`) contains an `__init__.py`, and `pyrightconfig.json` mirrors the import root.

## Discovery

- Scans `--root` (or the explicit `paths`) for `.py` files and, unless `--no-notebooks` is set, `.ipynb` files.
- Always pruned: dot-directories, `__pycache__`, `venv`/`.venv`, `node_modules`, `build`, `dist`, `*.egg-info`, symlinked directories (except a symlinked root), `.env*`, and anything under `~/.ssh`. Paths inside dot-directories are blocked even when given explicitly.
- Unless `--include-tests` is set, `tests/`, `test/`, `test_*.py`, `*_test.py`, and `conftest.py` are skipped, including explicitly named test directories. An explicitly named *file* bypasses `--exclude` and the test filters.
- Paths that resolve to the same real file (overlapping targets, symlinked files) are deduplicated (keeping the shortest relative path). A `.ipynb` is dropped when its Jupytext pair (`x.py` or `py/x.py` with `# %%` markers) is present.
- Files that cannot be read or parsed (bad syntax or encoding, invalid JSON) count as `skipped` and are not fatal.
- `__init__.py` files are always parsed so package re-exports participate in resolution, but empty / symbol-less `__init__.py` files without flows (unless explicitly named) are omitted from the output graph.

## Resolution (deterministic, never guesses)

`resolve_callee` returns a symbol id only when a single target is justified:

1. Bare names: enclosing nested-function scopes → file-local functions → imports (including relative imports, flat unique-stem/suffix module resolution for non-relative imports when unambiguous—including a package containing a same-named module such as `pkg/foo/__init__.py` and `pkg/foo/foo.py` when exactly one target matches—and one hop of `__init__.py` re-exports) → a project-wide leaf name that is unique.
2. `self.m()` / `cls.m()` resolve to methods of the enclosing class.
3. Receivers with a statically known class: `Cls(...).m()`, `x = Cls(...); x.m()`, type-annotated parameters and variables (unwrapping `Optional`, `| None`, `Union`, `Annotated`, forward-reference strings, and generic project classes; multi-type unions stay external), `self.<attr>` instance attributes, factory and classmethod return annotations, `with` context managers, and fluent chains through methods that `return self` or are annotated `-> Self` / `-> Cls`. Lookup walks enclosing scopes to module level, stopping at unannotated parameters that shadow outer bindings.
4. Dotted import aliases (`import pkg.mod as m; m.f()`).
5. Functions passed as arguments, such as `pool.submit(fn)`, `Thread(target=fn)`, `loop.run_in_executor(None, fn)`, `df.pipe(fn)`, or `partial(fn, ...)`. These are recorded as extra call sites carrying `via` (the receiving call) and use a **stricter** version of rule 1 (no unique-leaf-name fallback, and a name that is a parameter of the caller never counts), because a bare argument is usually a variable. References that do not resolve are dropped.

Anything else, including names that are ambiguous across files, stays external (`is_internal: false`). `called_by` collects every resolved caller: functions, module code, notebook cells, and Airflow tasks.

Call collection boundaries: bodies of nested `def`s are not collected, but their decorators and default values are, because they run in the enclosing scope. Lambda bodies are collected only when the lambda is passed inline as a call argument. `if`/`elif`/`else` produce `condition` labels such as `check()` and `not (check())`.

`build_call_steps` expands internal calls recursively up to `--max-depth` and marks a re-entered symbol as `is_cycle` instead of expanding it.

## Adapters

Each file is owned by the first adapter that matches it, in this order (which is also the display order):

| Adapter | Matches | Flow |
|---|---|---|
| `airflow` | A `DAG(...)` call, an `@dag` function, or `>>` / `chain` wiring together with Airflow imports, `*Operator`s, or `@task` | One `dag` flow per DAG. Tasks come from operators, custom operators, and TaskFlow calls. Edges come from `>>`, `<<`, `chain`, and TaskFlow data passing, sorted topologically with `cycle` edges flagged. `with TaskGroup(...)` sets `node.group` (nested groups join with ` / `), and `task >> group >> task` connects to the group's first and last tasks only. Each task links to an `@task` function, a `python_callable` (including `partial` and inline lambdas), the `execute()` (or `poke()`) of a custom operator class defined in the project, in any file, or a script (`python path.py`, `python -m mod`, `module=` and similar kwargs, descending into `JoinedStr`/f-strings, `Call`s such as `.format()`/`os.path.join`/`Path`, and `BinOp`s such as `/` or `+`, with unique suffix/container-prefix matching). Operators inherited from a project base class are not followed. |
| `notebook` | `.ipynb` or `# %%` files | One flow per notebook, with one node per code cell that calls or defines something. Nodes are titled by the preceding markdown heading. |
| `decorated` | Functions decorated with `command`/`callback` (CLI) or `get`/`post`/…/`route`/`api_route` (API) | One single-node flow per handler. The node badge is the HTTP method (`GET`, `POST`, ...) or `CLI`; the route path is not captured. |
| `script` | Plain `.py` files | A `__main__` guard (preferring the local function it delegates to), or top-level code when it calls project code, the file was named explicitly, or a DAG task runs it. Pure library modules produce no flow. |

The Airflow adapter must run first because it records `ctx.referenced_script_files`, which the script adapter uses. After extraction, nodes with a `target_file` get a `sub_flow_id`, and every `called_by` entry gets the `flow_id` of its caller.

To add an adapter, implement `name`, `matches(parsed)`, and `extract(parsed, ctx) -> list[Flow]`, then insert it into `DEFAULT_ADAPTERS` at the right priority.

## Output contract

- **HTML**: a single offline file. `render.py` replaces `__CODE_GRAPH_JSON__` (which must appear exactly once in `assets/viewer.html`) with sorted, ASCII-only JSON inside `<script id="code-graph-data" type="application/json">`. `</` becomes `<\/` and `<!--` becomes `\u003c!--`. Both are valid JSON escapes, so `JSON.parse` reads the text unchanged.
- **Viewer**: no network access (a `Content-Security-Policy` meta also blocks it), no external URLs other than the SVG namespace, and the DOM is built only through `createElement` / `textContent` / `replaceChildren` (no `innerHTML`, `document.write`, or web storage). Pages are routed through the URL hash (`#overview`, `#flow/<id>`, `#module/<path>`, `#fn/<symbol id>`, `#task/<node id>`) so back/forward work. Every file is shown once:
  - **Sidebar**: one item per entrypoint *file*, grouped by kind (DAGs, Notebooks, APIs / CLIs, Scripts), so an API module with four handlers is one item. **Modules** lists only files without entrypoints, so nothing appears twice.
  - **Task page** (`#task/<node id>`): one DAG task, notebook cell, or handler. It shows runs-after / runs-before, where the code lives (the function or custom operator `execute()`, and its file), the fully expanded call tree (callbacks carry a `callback · via` badge), and every project function involved, grouped by file, including ones in other files and scripts run by the task. While an entrypoint file is selected, a second resizable column to the right of the main menu lists its tasks (or handlers) in execution order, with stage / TaskGroup headings and an Overview entry. It stacks above the content on small screens.
  - **File page** (`#module/...`, also reached by `#flow/...` and `#fn/...`): expands to the full width of the content pane. For an entrypoint file, the entrypoints as an ordered list (DAG tasks in topological order with "runs after / runs before" and a `parallel` badge; notebook cells, handler or script calls in source order), then "Functions defined in this file". For other files, only the function list. In each function's call list, repeated external calls (by callee) and identical repeated internal calls are grouped for display with line lists and a `×N` badge, without removing them from the JSON or Markdown output. A file with several entrypoints (for example API handlers) gets one divider per handler plus jump buttons. API handlers carry their HTTP method (`GET`, `POST`, ...) as the badge.
  - **Project Map** (landing): files as tiered cards (entrypoint files first, then by call depth) joined by call edges. Drag to pan, scroll to zoom, click to pin a highlight card, double-click to open. Back edges of cycles are dashed.
  - **Search page**: entrypoints, tasks, non-entrypoint modules, and functions.
  - **Theme**: light/dark toggle (defaults to the system setting, not persisted), resizable sidebar and submenu, and a mobile menu.
- **Markdown**: human-readable summary whose second line equals `meta.summary`. Sections: primary-flow Mermaid diagram (built from its edges with synthetic node IDs), stage table (stage with `||` for parallel stages, task with operator and `file:line`, conditions, and first-sentence purpose from the target script's `main()` docstring or `-`), and **At a glance** (shape bullets covering task/edge/stage counts, codebase totals, parallel groups, conditional tasks, cycles, and other flows when present, followed by a Complexity-by-stage table with script, function count, recursive call-step count, and external-call count). Control characters and table pipes are escaped.
- **Determinism**: identical input produces byte-identical output regardless of `PYTHONHASHSEED`.

## Verification

```bash
uv run --no-sync ruff check .agents/skills/code-graph/scripts
uv run --no-sync ruff format --check .agents/skills/code-graph/scripts .agents/tests/test_code_graph.py
uv run --no-sync pytest .agents/tests/test_code_graph.py
```
