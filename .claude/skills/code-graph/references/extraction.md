# Extraction — AST → Mental Map Model

Read this before changing `scripts/astparse.py`, `scripts/resolve.py`, `scripts/stepflow.py`, or `scripts/model.py`.

## File Discovery

- Default scan roots: `src/` and `notebooks/py/` (skipping `tests/`, `test/`, `test_*.py`, `*_test.py` unless `--include-tests` is passed).
- Fallback when neither `src/` nor `notebooks/py/` exists: root-level `*.py` files.
- Always skipped during directory walks: dotfiles/dotdirs, `.ipynb`, `.venv/`, `venv/`, `.git/`, `.agents/`, `.claude/`, `__pycache__/`, `data/`, `models/`, `docs/`, `logs/`, `outputs/`, `artifacts/`, `checkpoints/`, `mlruns/`, `wandb/`, caches, and build artifacts.

## Jupytext Notebooks & Entrypoints

All 4 project shapes map into one uniform model:

| Kind / Trigger | Source Construct |
|---|---|
| `notebook` | Top-level statements of a Jupytext `# %%` / `notebooks/py/*.py` file |
| `entrypoint` (`api`) | Functions decorated with HTTP / route markers (`get`, `post`, `put`, `delete`, `patch`, `options`, `head`, `websocket`, `route`, `api_route`) — extracting `routeLabel` (e.g. `POST /predict`) |
| `entrypoint` (`cli`) | Functions decorated with `command` or `callback` |
| `entrypoint` (`lifecycle`) | Functions decorated with `on_event` |
| `entrypoint` (`main`) | `if __name__ == "__main__":` blocks |
| `entrypoint` (`script`) | Top-level calls/I/O in a plain `.py` file with no notebook markers, `__main__`, or CLI/API decorators — promoted **only** when it calls project functions or touches literal artifacts |

- `# %% [markdown]` headings and `# %% <title>` cell titles map line numbers to human-readable `section` names attached to steps and calls.
- Module-level docstrings (`ast.get_docstring(tree)`) and function docstrings (first paragraph) are extracted for immediate readability.

## Call, Chained Method & Argument Resolution

`resolve.py` contains both cross-file resolution and compact DAG helpers (`id_sort_key`, `adjacency`, `layers_of`, `orphans_of`):

1. Same-file functions and `ClassName(...)` → `ClassName.__init__` (if defined).
2. Chained constructor calls like `blocker = TfidfBlocker(k=20).fit(train_offers)` emit both `TfidfBlocker.__init__` and `TfidfBlocker.fit`, while preserving `var_classes["blocker"] = "TfidfBlocker"` so subsequent `blocker.generate_candidates(...)` calls resolve cleanly.
3. `import mod`, `import mod as alias`, `from mod import sym as alias`, and relative imports (`from . import ...`, `from ..pkg import ...`), matching both `src.mod` and `mod`.
4. `self.method()` / `cls.method()` inside the enclosing class and `var.method()` when `var` is assigned or annotated with a project class (never resolves third-party fluent APIs to project classes).

## Module Execution Order (`model.py`)

- **Tiers:** Entrypoint files sit in `tier 0`, modules called directly by entrypoints in `tier 1`, and indirect/helper-only modules in `tier 2` (or topological `layers_of` depth when no entrypoints exist in a pure library repo).
- **`execOrder`:** Walks `step_flows` and resolved call edges in source order (cycle-safe DFS) so modules are numbered `1, 2, 3, ...` by when they first run; within each top-to-bottom tier of the Project Map, modules order left-to-right logically rather than alphabetically.

## Parallel Execution & Literal Artifacts

- Explicit concurrency: `ThreadPoolExecutor` / `ProcessPoolExecutor` / `multiprocessing.Pool` (`.submit`, `.map`, `.starmap`, `.apply_async`), `joblib.Parallel(delayed(...))`, and `asyncio.gather` / `create_task`.
- Literal I/O: static strings, `Path(...)`, `a / b`, and module-level constants passed to `open`, pandas readers/writers, `savefig`, `read_text`/`write_text`, and `joblib`/`torch`/`pickle`/`np`/`json`/`yaml` `load`/`dump`/`save`.

## Sequential Step Flow (`stepflow.py`)

- **`__main__` unwrapping:** When `if __name__ == "__main__":` delegates solely to one local function (e.g., `main()` or `raise SystemExit(main())`), `stepflow.py` unwraps that function's body and sets `delegatedTo = "main"`.
- **Container labels:** When a call is nested inside a dict/list/tuple assignment (`bundle = {"sha": file_sha256(...)}`), the label reads `file_sha256(...)  [in bundle]`.
- **Stage deduplication:** Full step records live once in `flow["steps"]`; `flow["stages"]` groups consecutive steps by section into `{title, stepCount, stepIds}`.
- **Transitive reduction:** Redundant shortcut dependency edges (`S1 → S14` when `S1 → S13 → S14` exists) are dropped; remaining `directDeps` attach directly to each step.

## Dependencies & Safe Config Metadata (`astparse.py`, `model.py`)

- **Imports:** `ast.walk` collects top-level non-relative imports per file and maps third-party libraries (excluding `sys.stdlib_module_names` and internal modules) to `fileIds`.
- **Declared packages & safe config keys:** Extracts `requires-python` and dependency specs (with direct-URL credentials redacted) from `pyproject.toml` and `requirements*.txt`, plus structural top-level section/key names only (capped at 12, skipping symlinks, `.env*` secrets, and secret directories/extensions).
