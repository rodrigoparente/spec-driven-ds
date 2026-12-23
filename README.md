# Data Science Workflow Starter Pack for Claude Code

A lightweight, spec-driven framework for Data Science projects built for **Claude Code**.

$$
\textbf{Spec} \longleftrightarrow \textbf{Code} \longrightarrow \textbf{Run}
$$

*(Staged solution planner: `brainstorm`; optional add-on skills: `research`, `report`, `presentation`, and `code-graph`; DS playbook: `ds-playbook`.)*

---

## Key Design Choices

- **3-Layer Control Architecture:** Separates mechanical guardrails (`.claude/hooks/`, `.claude/tools/`), a single contract ([CLAUDE.md](CLAUDE.md)), and focused skills (`.claude/skills/`).
- **2-Tier Execution Control:** Claude may inspect `data/`, run read-only probes, run static checks and `pytest`, and `uv add` spec-approved packages—while **you control** entrypoints, training/sweeps, mutating external calls, unapproved dependencies, and destructive git/fs ops ([CLAUDE.md](CLAUDE.md)).
- **Predictable Layout with Explicit Exceptions:** Role-based folders created lazily as needed (`notebooks/`, `src/`, `tests/`, `specs/`). Standard layout is default; genuine exceptions are proposed in `specs/<NN-name>.md` for approval.
- **Self-Contained, Git-Friendly Notebooks ([Jupytext](https://jupytext.readthedocs.io/) + [nbstripout](https://github.com/kynan/nbstripout) + [uv](https://docs.astral.sh/uv/)):** Claude edits `notebooks/py/<NN-name>.py` synced to `notebooks/<NN-name>.ipynb` via `check_notebook.py` (enforcing Ruff, opening markdown header, no live `# %pip install`, and `.ipynb` sync; warning on missing `# # %pip install` entries or bare relative paths). `nbstripout` strips outputs on Git commit/diff while keeping disk outputs for `nb_summary.py`.
- **Stage-Gated Execution, Staged Solution Planning:** Strict stage gates govern `Spec ↔ Code → Run` (plus single-deliverable add-ons), while `brainstorm` walks you step-by-step through Problem → Reality Check → Solution Shape → Plan so you build the mental model together before writing specs. Specs record decision-linked *intent* and *why-not* choices; `code` walks `## Checks` (✅ verified, ⏳ needs your run, ❌ not done, ⚠️ blocked); `report` asks for your raw read first; `specs/context.md` tracks the project overview.
- **Claude Code Lifecycle Hooks:** `.claude/hooks/` wired via `.claude/settings.json` enforce secret/notebook guardrails, auto-lint/sync Python edits, and inject session startup checks.

---

## Starting a New Project from This Template

**Prerequisites:** Linux, macOS, or WSL with [`uv`](https://docs.astral.sh/uv/getting-started/installation/) (plus `python3` for lifecycle hooks). Optional: `soffice` (LibreOffice) and `pdftoppm` (Poppler) for `presentation` slide previews/PDF export.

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

   Optional — include `--group docs` for `python-pptx` and `pypandoc-binary` (reports/decks). *Note: `uv add <pkg>` re-syncs default deps, so re-run this afterward if needed:*

   ```bash
   uv sync --group docs
   ```

3. Activate the `nbstripout` Git filter:

   ```bash
   uv run nbstripout --install --attributes .gitattributes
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
| **Brainstorm** *(staged)* | `brainstorm` | Collaborative 4-stage solution planner (Problem → Reality Check → Solution Shape → Plan) that walks through repo/data evidence together before producing a plan or spec roadmap | Collaborative |
| **1. Spec** | `spec` | Auditable `specs/<NN-name>.md` with 4 sections—Goal & Scope, Data & Contracts, Approach (intent per step + `Why not`), Checks (`draft`, approved explicitly by user) | Collaborative |
| **2. Code** | `code` | Traceable, auditable `notebooks/py/<NN-name>.py` ↔ `.ipynb`, `src/`, `tests/`, plus a plain-language *how* walkthrough and `## Checks` handoff | Agent |
| **3. Run** | *User executes* | Full runs in `notebooks/`, `src/`, `models/`, `data/` | **User** |

Approval (`draft` → `approved`) happens once; later spec changes are proposed in chat and applied only with your yes. Closeout (`Status: done`, adding the spec to `Work So Far` and removing it from `Roadmap` in `specs/context.md`) happens once you confirm the spec is finished (in chat, via `report`, or before starting the next spec).

### Optional Add-On Skills

| Skill | Purpose | Deliverable | Dependency Group |
|---|---|---|---|
| `research` | Literature, method, or tool deep-dive brief | `docs/research/<NN-name>.md` | — |
| `report` | Human-first explanatory memo (~1–2 pages) from executed runs (`.docx` on request) | `docs/reports/<NN-name>.md` | `--group docs` (`.docx` only) |
| `presentation` | Editable `.pptx` slide deck with presenter or study notes | `docs/presentations/<name>.pptx` (`json/<name>.json`) | `--group docs` (+ `soffice`/`pdftoppm` for previews) |
| `code-graph` | Read-only static map of Airflow DAGs, notebooks, CLI/API handlers & scripts down to helper calls | `docs/code-graph/<name>.html` & `.md` | — |

### DS & ML Playbook

`ds-playbook` (`.claude/skills/ds-playbook/`, `user-invocable: false`) is a companion DS/ML methodology skill consulted *inside* `brainstorm`, `spec`, `code`, or `report` (never standalone). It loads only the 1–2 phase references relevant to the task—`01-problem-framing`, `02-data-audit`, `03-data-preparation`, `04-modeling`, `05-evaluation-triage`, `06-deployment`, `07-monitoring`—to sharpen framing, data audits, traps, `## Checks`, and error triage.

---

<details>
<summary><h2>Research Foundations</h2></summary>

The workflow's stage gates, human-first checks, and intent/rationale rules are grounded in the following papers:

- **Theory building & intent:**
  - Peter Naur (1985), [*Programming as Theory Building*](https://doi.org/10.1016/0165-6074(85)90032-8) — frames the living mental model ("theory") in the builder's head, not code on disk, as the primary product of software work.
  - Margaret-Anne Storey (2026), [*From Technical Debt to Cognitive and Intent Debt: Rethinking Software Health in the Age of AI*](https://arxiv.org/abs/2603.22106) — distinguishes technical, cognitive, and intent debt, motivating explicit *why* / *why-not* artifacts.
- **Active engagement over passive approval:**
  - Zana Buçinca, Maja Barbara Malaya, Krzysztof Z. Gajos (CSCW 2021), [*To Trust or to Think: Cognitive Forcing Functions Can Reduce Overreliance on AI in AI-assisted Decision-making*](https://doi.org/10.1145/3449287) ([arXiv:2102.09692](https://arxiv.org/abs/2102.09692)) — motivates lightweight human-first prompts before seeing polished AI outputs.
  - Lev Tankelevitch et al. (CHI 2024), [*The Metacognitive Demands and Opportunities of Generative AI*](https://doi.org/10.1145/3613904.3642902) ([arXiv:2312.10893](https://arxiv.org/abs/2312.10893)) — highlights the metacognitive load of deciding what to ask, when to trust, and when to stop.
  - Hao-Ping Lee et al. (CHI 2025), [*The Impact of Generative AI on Critical Thinking: Self-Reported Reductions in Cognitive Effort and Confidence Effects From a Survey of Knowledge Workers*](https://doi.org/10.1145/3706598.3713778) — shows why flagging uncertainty and keeping human task ownership matter more than confident AI prose.
  - Judy Hanwen Shen & Alex Tamkin (Anthropic, 2026), [*How AI Impacts Skill Formation*](https://arxiv.org/abs/2601.20245) — contrasts passive delegation (lower comprehension) with active cognitive engagement (preserved understanding).
- **DS/ML framing, lifecycle & quality assurance:**
  - Google Developers, [*Introduction to Machine Learning Problem Framing*](https://developers.google.com/machine-learning/problem-framing) & Martin Zinkevich, [*Rules of Machine Learning*](https://developers.google.com/machine-learning/guides/rules-of-ml) — motivate the ML-vs-non-ML gate, proxy labels, metric/objective separation, simple end-to-end baselines, and feedback-loop discipline.
  - Google PAIR, [*People + AI Guidebook: User Needs + Defining Success*](https://pair.withgoogle.com/guidebook/chapters#user-needs-and-defining-success) — informs automation vs. augmentation and human-centered FP/FN error-cost framing.
  - UK Design Council, [*Double Diamond*](https://www.designcouncil.org.uk/our-resources/the-double-diamond/) — aligns diverge/converge discovery and solution framing with `brainstorm` and `ds-playbook`.
  - Stefan Studer et al. (2021), [*Towards CRISP-ML(Q): A Machine Learning Process Model with Quality Assurance Methodology*](https://doi.org/10.3390/make3020020) ([arXiv:2003.05155](https://arxiv.org/abs/2003.05155)) — underpins risk-based QA gates and `## Checks`.
  - Chip Huyen (2022), [*Designing Machine Learning Systems*](https://huyenchip.com/books/) — informs data-centric iteration, slice/error analysis, and backward-iteration triage.

</details>

---

## Lifecycle Hooks & Permissions

- **`permissions.deny` (`.claude/settings.json`):** Declaratively blocks direct `Read`/`Edit`/`Write` on `.env` and `~/.ssh/**`.
- **`pre_tool.py` (`PreToolUse`):** Blocks direct read/grep/edit/write access to `.env*` (except `.env.example`/`.env.template`), `~/.ssh/**`, and raw `notebooks/**/*.ipynb` (including symlinks).
- **`post_edit.py` (`PostToolUse`):** Runs `check_notebook.py` on `notebooks/py/**/*.py` (surfacing both errors and warnings) and `ruff check --fix --unfixable F401` + `ruff format` on all other `.py` edits, feeding issues back immediately.
- **`session_start.py` (`SessionStart`, read-only):** Warns if workspace tooling (`ruff`, `jupytext`, `pytest`, `nbstripout`) or the `nbstripout` Git filter is missing, notes `specs/context.md` when present, and lists any open specs (`draft` / `approved`) in `specs/`.

Verify starter-pack hooks, tools, and skills anytime with `uv run --no-sync pytest .claude/tests`.
