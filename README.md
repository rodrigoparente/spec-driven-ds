# Data Science & ML Engineering Workflow Starter Pack

A spec-driven workflow starter pack for Data Science and ML Engineering built on open agent standards (`AGENTS.md` + `.agents/skills/`), working across **Claude Code**, **Antigravity (`agy`)**, **GitHub Copilot**, **Codex**, **Cursor**, and similar coding agents.

$$
[\textbf{Brainstorm}] \longrightarrow \textbf{Spec} \longrightarrow \textbf{Code} \longleftrightarrow \textbf{Run} \longrightarrow \textbf{Closeout}
$$

*(On-demand audit: `review`; add-on skills: `report`, `research`, `presentation`, `code-graph`; companion playbook: `ml-playbook`.)*

---

## Quick Start

**Prerequisites:** Linux, macOS, or WSL with [`uv`](https://docs.astral.sh/uv/getting-started/installation/) and `python3` (plus optional `soffice` + `pdftoppm` for `presentation` previews).

Click **Use this template → Create a new repository**, then initialize your workspace:

```bash
git clone <your-new-repo-url> my-ds-project && cd my-ds-project
uv sync                                                # JupyterLab, Jupytext, nbstripout, Ruff, Pytest
uv run nbstripout --install --attributes .gitattributes
rm -rf .agents/tests                                   # optional: remove starter-pack tests
uv run jupyter lab
```

Optional: run `uv sync --group docs` if you plan to export `.docx` reports or `.pptx` decks (re-run after `uv add <pkg>`).

<details>
<summary>Prefer a local-only start without GitHub Templates?</summary>

```bash
git clone https://github.com/rodrigoparente/spec-driven-ds.git my-ds-project
cd my-ds-project
rm -rf .git .agents/tests
git init
```

</details>

Open the repo in **Claude Code**, **Antigravity (`agy`)**, **GitHub Copilot**, **Codex**, or **Cursor** and start in plain language (or `/<skill>`):
- *"Let's brainstorm how to approach dataset X / problem Y"*
- *"Write a spec to explore the data in table X"*
- *"Build a baseline model against the approved spec and evaluate it"*

---

## How It Works

- **Stage-gated control:** `brainstorm` (optional; ends in chat, single-spec brief, or numbered `plans/<NN-name>.md`) → `spec` (drafted for your approval) → `code` (implemented and verified with Ruff/Pytest/AST checks) ↔ **Run** (you execute notebooks, training, and entrypoints; the agent triages fresh outputs & figures) → **Closeout** (single path for all specs), with `report` as an optional decision-memo add-on and `/review` available anytime for an isolated read-only audit. Full rules live in [AGENTS.md](AGENTS.md) (`CLAUDE.md` imports `@AGENTS.md` for Claude Code).
- **Git-friendly notebooks:** The agent edits `notebooks/py/<NN-name>.py` synced via [Jupytext](https://jupytext.readthedocs.io/) to `notebooks/<NN-name>.ipynb`. [`nbstripout`](https://github.com/kynan/nbstripout) strips outputs on commit/diff while keeping disk outputs readable via `nb_summary.py`.
- **Built-in guardrails:** Shared Python hooks in `.agents/hooks/` back both **Claude Code** (`.claude/settings.json`) and **Antigravity (`agy`)** (`.agents/hooks.json`) to block `.env*`, `~/.ssh/**`, and raw `notebooks/**/*.ipynb` access, run post-edit lint/sync/spec checks, and surface missing tools, active plans, or open/executed specs on session start. Shared tools in `.agents/tools/` (`ast_checks.py`, `check_notebook.py`, `nb_summary.py`) work via CLI in every agent — catching `.merge()` without `validate=`, `merge_asof()` without `direction="backward"`, silent `except`, unseeded `sample`/`train_test_split`, and wall-clock `datetime.now()`/`utcnow()`/`today()` / `date.today()` in `src/` (suppress false positives with `# ast-checks: ignore`).

---

## Skills

Skills live in `.agents/skills/` (symlinked at `.claude/skills` for Claude Code) and auto-load when matched (or via `/<name>` where supported):

| Skill | Role | Deliverable |
|---|---|---|
| `brainstorm` | Thinking partner: grills with recommendations, challenges premises, compares paths | Chat brief (→ `spec`) or optional `plans/<NN-name>.md` |
| `spec` | Drafts a verifiable agreement using DS or engineering templates & `ml-playbook` | `specs/<NN-name>.md` |
| `code` | Implements approved specs cleanly + verifies with Ruff, Pytest & AST checks | `notebooks/`, `src/`, `tests/` |
| `review` | Isolated read-only audit (`context: fork`) of specs, diffs, notebooks, or reports | Ranked findings in chat |
| `report` | Optional decision-memo add-on from verified runs (optional `.docx` via `--group docs`) | `docs/reports/<NN-name>.md` |
| `research` | Web + arXiv/Semantic Scholar technical brief (`quick` or `deep`) | `docs/research/<NN-name>.md` |
| `presentation` | Editable `.pptx` slide deck (`--group docs`; `auto` or `guided`) | `docs/presentations/<name>.pptx` |
| `code-graph` | Static AST map of DAGs, notebooks, CLI/API handlers, and scripts | `docs/code-graph/<name>.html` & `.md` |

Companion `ml-playbook` (`.agents/playbook/README.md`, kept outside `skills/` so no agent invokes it standalone) holds **9 medium-agnostic cards** (`01`–`06` analytical/DS lifecycle: framing, data audit, data prep, modeling, evaluation/triage, experimentation; `07`–`09` engineering/MLE track: system design, reliability/delivery, observability/maintenance). Each card shares one structure (`Key Questions`, `Standards & Traps`, `Spec & Checks`) and is consulted on demand inside workflow stages and `review`.

---

## Repository Layout

Folders are created lazily as needed (layout exceptions go in `specs/<NN-name>.md`):

```text
plans/          <NN-name>.md (optional rolling multi-spec plans: active | done | dropped)
specs/          <NN-name>.md (draft | approved | done) & context.md (evergreen overview)
notebooks/      experiments (notebooks/py/<NN-name>.py ↔ notebooks/<NN-name>.ipynb)
src/            reusable Python modules and thin runnable entrypoints
tests/          focused contract, smoke & regression tests (test_<name>.py)
models/         saved weights & artifacts (git-ignored)
data/           local datasets, run logs & outputs (git-ignored)
docs/           figures/ (plus optional reports/, presentations/, research/, code-graph/)
```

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
  - UK Design Council, [*Double Diamond*](https://www.designcouncil.org.uk/our-resources/the-double-diamond/) — aligns diverge/converge discovery and solution framing with `brainstorm` and `ml-playbook`.
  - Stefan Studer et al. (2021), [*Towards CRISP-ML(Q): A Machine Learning Process Model with Quality Assurance Methodology*](https://doi.org/10.3390/make3020020) ([arXiv:2003.05155](https://arxiv.org/abs/2003.05155)) — underpins risk-based QA gates and `## Checks`.
  - Chip Huyen (2022), [*Designing Machine Learning Systems*](https://huyenchip.com/books/) — informs data-centric iteration, slice/error analysis, and backward-iteration triage.

</details>

---

*Maintaining this template? Run `uv run --no-sync pytest .agents/tests` and `uv run --no-sync ruff check . && uv run --no-sync ruff format --check .`.*
