# Extraction — AST → Mental Map Model

Read this before changing `scripts/astparse.py`, `scripts/resolve.py`, `scripts/dagflow.py`, `scripts/stepflow.py`, or `scripts/model.py`.

## File Discovery

- Default scan roots: `src/`, `notebooks/py/`, `dags/`, `plugins/`, `include/`, `app/`, `pipelines/`, and `workflows/` (skipping `tests/`, `test/`, `test_*.py`, `*_test.py` unless `--include-tests` is passed).
- Fallback when none of those directories exist: root-level `*.py` files plus non-excluded top-level package directories containing `__init__.py`.
- Always skipped during directory walks: dotfiles/dotdirs, `.ipynb`, `.venv/`, `venv/`, `.git/`, `.agents/`, `.claude/`, `__pycache__/`, `data/`, `models/`, `docs/`, `logs/`, `outputs/`, `artifacts/`, `checkpoints/`, `mlruns/`, `wandb/`, caches, and build artifacts.

## Jupytext Notebooks, Production Sections & Entrypoints

All project shapes map into one uniform model:

| Kind / Trigger | Source Construct |
|---|---|
| `notebook` | Top-level statements of a Jupytext `# %%` / `notebooks/py/*.py` file |
| `entrypoint` (`dag`) | Airflow `@dag` functions, `DAG(...)` factory functions, or top-level `DAG(...)` / `with DAG(...)` blocks |
| `entrypoint` (`api`) | Functions decorated with HTTP / route markers (`get`, `post`, `put`, `delete`, `patch`, `options`, `head`, `websocket`, `route`, `api_route`) — extracting `routeLabel` (e.g. `POST /predict`) |
| `entrypoint` (`cli`) | Functions decorated with `command` or `callback` |
| `entrypoint` (`lifecycle`) | Functions decorated with `on_event` |
| `entrypoint` (`main`) | `if __name__ == "__main__":` blocks |
| `entrypoint` (`script`) | Top-level calls/I/O in a plain `.py` file with no notebook markers, DAGs, `__main__`, or CLI/API decorators — promoted **only** when it calls project functions or touches literal artifacts |

- `# %% [markdown]` headings and `# %% <title>` cell titles map line numbers to per-step `section` breadcrumbs in notebooks (stripped of leading `^\d+[.)]\s+` for display in `sectionDisplay` while keeping the original `section` key internally); notebooks do not emit heading-based or empty stages.
- In plain `.py` files, production comment section headers (`# --- Title ---`, `# === Title ===`, multi-line box banners, `# region Title` / `# endregion`, and `# Step 1: Title` / `# Stage 2: ...`) map line numbers to `section` names.
- Module-level docstrings (`ast.get_docstring(tree)`) and function docstrings (first paragraph) are extracted for immediate readability.

## Call, Chained Method, Airflow & Cross-File Resolution

`resolve.py` contains cross-file resolution and compact DAG helpers (`id_sort_key`, `adjacency`, `layers_of`, `orphans_of`):

1. **Multi-root, sibling & re-export resolution:** Indexes `src`, `dags`, `plugins`, `include`, `app`, `lib`, `pipelines`, `workflows`, explicit scan prefixes, and unique multi-segment module suffixes (`>= 2` segments so nested `utils/yaml.py` never shadows third-party `yaml`); supports sibling-package fallback, symbol-verified single-segment leaf fallback for flat deployments, and cycle-safe `__init__.py` re-exports.
2. **Local & control-flow imports:** Collects imports inside `if`/`try`/`with`/`for` blocks and lazy function-local imports (e.g., inside Airflow task wrappers), merging them into call and file-edge resolution.
3. **Class & variable bindings:** Tracks module-level `var_classes`, `self.method()`/`cls.method()` across class inheritance, `self.<attr>.method()` via class annotations or `self.<attr> = Cls(...)`, chained constructors (`TfidfBlocker(k=20).fit(...).transform(...)`), and return-type annotations (`fn() -> Client` then `client.method()`).
4. **Airflow call, command & operator targets:** Extracts `python_callable` and generic operator callable kwargs (with `op_args`/`op_kwargs` and `functools.partial`), callback kwargs (`on_failure_callback`, `on_success_callback`, etc., including in `default_args` dicts), nested `@task` / `@task_group` defs, TaskFlow `.override(...)()` / `.expand(...)` / `.partial(...).expand(...)` (`⚡ airflow.expand`), f-string/expression `task_id`/`dag_id`/`group_id` labels, and static script/module references (`script_ref`, `module_ref`, `subcommand`) from `bash_command` (`python src/.../main.py`, `python -m pkg.main`), container `command`/`cmds`/`arguments`, custom `*Operator` script/module kwargs (including multiline calls with nested path-builder helpers and accessory `.py` file filtering), and operator-factory helper calls. Inside DAG files, `__main__` test blocks (`dag.test()`) are omitted so the DAG remains the single entrypoint.

## Module Execution Order (`model.py`)

- **Tiers:** Only active top-level flow entrypoint files sit in `tier 0` (e.g., `dags/main.py`); modules and absorbed step `main.py` scripts directly invoked by `tier 0` sit in `tier 1`, and helper modules called indirectly sit in `tier 2` (or topological `layers_of` depth when no entrypoints exist in a pure library repo).
- **`execOrder`:** Walks `step_flows` and resolved call edges in source order (cycle-safe DFS) so modules are numbered `1, 2, 3, ...` by when they first run; within each top-to-bottom tier of the Project Map, modules order left-to-right logically rather than alphabetically.

## Parallel Execution & Literal Artifacts

- Explicit concurrency: `ThreadPoolExecutor` / `ProcessPoolExecutor` / `multiprocessing.Pool` (`.submit`, `.map`, `.starmap`, `.apply_async`), `joblib.Parallel(delayed(...))`, `asyncio.gather` / `create_task`, and Airflow dynamic task mapping (`.expand` / `.expand_kwargs`).
- Literal I/O: static strings, `Path(...)`, `a / b`, and module-level constants passed to `open`, pandas readers/writers (ignoring inline SQL query strings in `read_sql` unless ending with `.sql`), `savefig`, `read_text`/`write_text`, and `joblib`/`torch`/`pickle`/`np`/`json`/`yaml` `load`/`dump`/`save`.

## Sequential Spine & Airflow DAG Flow (`stepflow.py`, `dagflow.py`)

- **Single-delegate unwrapping (`stepflow.py`):** A `__main__` entrypoint unwraps to a same-file function delegate (`delegatedTo = "<name>"`) when that function is the sole resolved same-file function call and the terminal resolved step of the block (cross-file bootstrap/config calls before it do not block unwrapping; fixed expansion depth = 1, while two local delegates or non-terminal delegates stay unexpanded).
- **Shared spine phase builder (`stepflow.py`):** One common `flatten → link → transitive reduce → phase annotation` builder serves both standard entrypoints (`notebook`, `main`, `script`, `cli`, `api`) and expanded DAG task bodies:
  - Notebooks always emit exactly one stage titled by the notebook filename (`stageKind = "stages"`), containing all extracted steps in order (or `stepCount: 0` with empty `stepIds` for zero-step notebooks). Explicit comment section breaks (`>= 2` comment sections in scripts) start a new phase titled by the section (`stageKind = "stages"`).
  - Otherwise (`stageKind = "phases"`), if an unsectioned standard entrypoint has no cross-module top-level calls (`target.file_id == exec.file_id` or I/O-only), all steps collapse into a single unanchored phase titled by `exec_node.name` (`phaseAnchorStepId = None`) preserving source order. When cross-module calls exist, they anchor phases and absorb immediately preceding contiguous same-file calls they depend on (`directDeps`), unabsorbed same-file calls stay individual phases, explicit parallel steps form singleton phases, and consecutive repeated calls to the same target stay in one phase for `×N` grouping. Phase titles are purely mechanical (section title if present, `exec_node.name` for collapsed same-file flows, else the anchor callee name).
  - Every step carries `phaseId`, `phaseTitle`, `phaseAnchorStepId`, `sourceFileId`, `callerNodeId`, `nestedInStepId`, and `viaScope`; `flow["stages"]` groups consecutive steps by phase (standard flows) or task/group (DAG flows).
  - **Callsite `scope` & depth-1 nested closure steps (`astparse.py`, `resolve.py`, `stepflow.py`):** `_BodyScanner` tracks enclosing non-extracted nested `def`/`async def` names via `CallSite.scope` (serialized on each edge call entry as `c["scope"]`). When a step statement passes a local nested function by argument/keyword, container, `functools.partial`, or `lambda`, `_link_step_dependencies` emits that closure's body steps once (depth = 1, cycle-safe, excluded parameter shadowing) right after the parent step with `nestedInStepId` and `viaScope` inherited into the parent's phase.
- **Airflow DAG wiring (`dagflow.py`):** Responsible strictly for Classic operators, `@task` / `@task_group` calls, operator-factory helpers, `with TaskGroup(...)` blocks, `>>` / `<<` / `chain()` / `cross_downstream()` / `.set_downstream()` / `.set_upstream()` edges, TaskFlow XCom dependencies, topological task ordering, operator/file stage metadata (`stageKind="stages"` or `"tasks"`), and injecting the shared spine builder for expanded task bodies. `stepflow.py` collects `absorbed_ep_ids` so delegated step scripts invoked by an orchestrator DAG are folded into DAG stages instead of emitted as separate top-level entrypoints.
- **Stage deduplication & transitive reduction:** Full step records live once in `flow["steps"]`; `flow["stages"]` groups consecutive steps into `{title, stepCount, stepIds}`; redundant shortcut dependency edges are dropped via transitive reduction and stored as `directDeps`.

## Dependencies & Safe Config Metadata (`astparse.py`, `model.py`)

- **Imports:** `ast.walk` collects top-level non-relative imports per file and maps third-party libraries (excluding `sys.stdlib_module_names` and internal project module roots) to `fileIds`.
- **Declared packages & categorized configs:** Extracts `requires-python` and dependency specs (with direct-URL credentials redacted) from `pyproject.toml` and `requirements*.txt`, plus structural top-level section/key names only (capped at 12, skipping symlinks, `.env*` secrets, and secret directories/extensions), categorized as `"dag"`, `"app"`, or `"project"`.
