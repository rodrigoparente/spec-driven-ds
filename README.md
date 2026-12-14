# Data Science & MLE Workflow Starter Pack for Claude Code

A lightweight, spec-driven framework for Data Science and ML Engineering projects built for **Claude Code**.

$$
\textbf{Brainstorm} \longrightarrow \textbf{Spec} \longleftrightarrow \textbf{Code} \longrightarrow \textbf{Run}
$$

*(Optional add-on skills: `research`, `report`, `presentation`, and `code-graph`; ML playbook: `crisp-ml`.)*

---

## Key Design Choices

- **3-Layer Control Architecture:** Separates mechanical guardrails (`.claude/hooks/`, `.claude/tools/`), a single contract ([CLAUDE.md](CLAUDE.md)), and focused skills (`.claude/skills/`).
- **2-Tier Execution Control:** Claude may inspect `data/`, run read-only probes, run static checks and `pytest`, and `uv add` spec-approved packages—while **you control** entrypoints, training/sweeps, mutating external calls, unapproved dependencies, and destructive git/fs ops ([CLAUDE.md](CLAUDE.md)).
- **Predictable Layout with Explicit Exceptions:** Role-based folders created lazily as needed (`notebooks/`, `src/`, `tests/`, `specs/`). Standard layout is default; genuine exceptions are proposed in `specs/<NN-name>.md` for approval.
- **Self-Contained, Git-Friendly Notebooks ([Jupytext](https://jupytext.readthedocs.io/) + [nbstripout](https://github.com/kynan/nbstripout) + [uv](https://docs.astral.sh/uv/)):** Claude edits `notebooks/py/<NN-name>.py` synced to `notebooks/<NN-name>.ipynb` via `check_notebook.py` (enforcing Ruff, opening markdown header, no live `# %pip install`, and `.ipynb` sync; warning on missing `# # %pip install` entries or bare relative paths). `nbstripout` strips outputs on Git commit/diff while keeping disk outputs for `nb_summary.py`.
- **Stage-Gated, Contract-First Workflow:** One stage per turn (`brainstorm` → `spec` → `code` → `run`, plus optional `research`, `report`, `presentation`, and `code-graph`). The spec is approved once; later changes are proposed in chat (`Section: old → new`) and applied only after you confirm. Each code handoff walks `## Checks` (✅ verified, ⏳ needs your run, ❌ not done, ⚠️ blocked), with `specs/context.md` as the project overview.
- **Claude Code Lifecycle Hooks:** `.claude/hooks/` wired via `.claude/settings.json` enforce secret/notebook guardrails, auto-lint/sync Python edits, and inject session startup checks.

---

## Starting a New Project from This Template

**Prerequisites:** Linux, macOS, or WSL with [`uv`](https://docs.astral.sh/uv/getting-started/installation/) (plus `python3` for lifecycle hooks):

- **macOS / Linux / WSL:** `curl -LsSf https://astral.sh/uv/install.sh | sh` (or `brew install uv`)

1. Click **Use this template → Create a new repository** on GitHub, then clone your new repo:

   ```bash
   git clone <your-new-repo-url> my-ds-project
   cd my-ds-project
   ```

2. Install base workspace tooling (JupyterLab, Jupytext, nbstripout, Ruff, Pytest):

   ```bash
   uv sync
   ```

   Optional — include `--extra docs` for `python-pptx` and `pypandoc-binary` (reports/decks). *Note: `uv add <pkg>` re-syncs default deps, so re-run this afterward if needed:*

   ```bash
   uv sync --extra docs
   ```

3. Activate the `nbstripout` Git filter:

   ```bash
   uv run nbstripout --install
   ```

4. Launch JupyterLab to run notebooks interactively:

   ```bash
   uv run jupyter lab
   ```

<details>
<summary>Prefer a local-only start without creating a GitHub repo first?</summary>

```bash
git clone https://github.com/rodrigoparente/spec-driven-ds.git my-ds-project
cd my-ds-project
rm -rf .git
git init
```

</details>

Open the repository in **Claude Code** and ask in plain language (or invoke `/brainstorm`, `/spec`, `/code`, `/report`, `/research`, `/presentation`, `/code-graph` directly):
- *"Let's brainstorm how to approach dataset X / problem Y"*
- *"Write a spec to explore the data in table X"*
- *"Let's build a baseline model and evaluate it"*
- *"Design an idempotent pipeline in `src/` for daily scoring"*

---

## Repository Layout

```text
specs/          <NN-name>.md (draft | approved | done) & context.md (project overview)
notebooks/      self-contained experiments (notebooks/py/<NN-name>.py ↔ notebooks/<NN-name>.ipynb)
src/            reusable Python code & thin runnable scripts/apps (features, training, scoring, APIs)
tests/          focused contract, smoke & regression tests (test_<name>.py)
models/         saved model weights & artifacts, e.g., .joblib/.pt/.onnx (git-ignored)
data/           local datasets, run logs, & outputs (git-ignored)
docs/           figures/ (plus optional reports/, presentations/, research/, code-graph/)
```

---

## Workflow & Skills

Skills live in `.claude/skills/` (auto-loaded via Claude Code's `Skill` tool or invoked directly as `/<skill>`); full rules and handoff boundaries are in [CLAUDE.md](CLAUDE.md).

### Core Workflow

| Stage | Skill | Deliverable | Owner |
|---|---|---|---|
| **1. Brainstorm** | `brainstorm` | Multi-turn discovery grounded in `data/`, 2–3 compared approaches, and a multi-spec `Roadmap` in `specs/context.md` when work spans phases | Collaborative |
| **2. Spec** | `spec` | Auditable `specs/<NN-name>.md` with 4 sections—Goal & Scope, Data & Contracts, Approach, Checks (`draft`, approved explicitly by user) | Collaborative |
| **3. Code** | `code` | Simple, auditable `notebooks/py/<NN-name>.py` ↔ `.ipynb`, `src/`, `tests/`, plus a handoff that walks every spec check | Agent |
| **4. Run** | *User executes* | Full runs in `notebooks/`, `src/`, `models/`, `data/` | **User** |

Approval (`draft` → `approved`) happens once; later spec changes are proposed in chat and applied only with your yes. Closeout (`Status: done`, adding the spec to `Work So Far` and removing it from `Roadmap` in `specs/context.md`) happens once you confirm the spec is finished (in chat, via `report`, or before starting the next spec).

### Optional Add-On Skills

| Skill | Purpose | Deliverable | Dependency Extra |
|---|---|---|---|
| `research` | Literature, method, or tool deep-dive brief | `docs/research/<NN-name>.md` | — |
| `report` | Verified summary report from executed runs (`.docx` on request) | `docs/reports/<NN-name>.md` | `--extra docs` (`.docx` only) |
| `presentation` | Editable `.pptx` slide deck with presenter or study notes | `docs/presentations/<name>.pptx` (`json/<name>.json`) | `--extra docs` |
| `code-graph` | Read-only interactive AST graph of entrypoints, functions, params, calls, parallel work & step flows | `docs/code-graph/<name>.html` & `.mmd` | — |

### CRISP-ML(Q) Playbook

`crisp-ml` (`.claude/skills/crisp-ml/`, `user-invocable: false`) is a companion ML methodology skill consulted *inside* `brainstorm`, `spec`, `code`, or `report` (never standalone). It loads only the 1–2 phase references relevant to the task—`01-business-data`, `02-data-preparation`, `03-model-engineering`, `04-ml-qa`, `05-deployment`, `06-monitoring`—to sharpen framing, traps, and `## Checks`.

---

## Lifecycle Hooks & Permissions

- **`pre_tool.py` (`PreToolUse`):** Blocks direct read/grep/edit/write access to `.env*` (except `.env.example`/`.env.template`), `~/.ssh/**`, and raw `notebooks/**/*.ipynb`.
- **`post_edit.py` (`PostToolUse`):** Runs `check_notebook.py` on `notebooks/py/*.py` (surfacing both errors and warnings) and `ruff check --fix` + `ruff format` on all other `.py` edits, feeding issues back immediately (skips quietly if tools aren't installed yet).
- **`session_start.py` (`SessionStart`, read-only):** Warns if workspace tooling (`ruff`, `jupytext`, `pytest`, `nbstripout`) or the `nbstripout` Git filter is missing, notes `specs/context.md` when present, and lists any open specs (`draft` / `approved`) in `specs/`.
