# Notebook Conventions

Load this reference whenever a spec touches `notebooks/py/<NN-name>.py`.

- **Start from `assets/skeleton.py`.** Edit only `notebooks/py/<NN-name>.py` — never read or edit `notebooks/**/*.ipynb` directly (Jupytext syncs them via `check_notebook.py`).
- **Setup & shared helpers:**
  - Pin config, `SEED`, and `ROOT`-anchored paths (`DATA`, `MODELS`, `FIGURES`) at the top.
  - List third-party packages in the first code cell as `# # %pip install -q ...` (double-hash so Jupytext keeps it commented inside `.ipynb`).
  - Place shared metric, evaluation-ruler, and transform helpers at the top — or move them into `src/` once reused across 2+ files.
- **Forward-looking, question-driven markdown:**
  - Heading format: `## N. <Question from spec>`.
  - Open each section with the question, a 1-line intuition or mini-case when introducing a formula, the exact denominator and split scope, and what signal or failure mode to inspect.
  - Keep **strictly zero pre-baked findings** before execution. If asked to annotate an executed notebook post-run, edit markdown cells only so Jupytext preserves outputs.
- **Focused cells & figures:**
  - One logical step per cell; prefer `display(df.round(...))` over cramped `print(...)` dumps.
  - Save every figure to `FIGURES / f"{NAME}_<what>.png"` **before** `plt.show()` (`dpi=150, bbox_inches="tight"`).
  - Include denominators or sample size (`n=...`) in titles, labeled units, legends, reference lines, log scales for heavy tails, and matched axes across side-by-side panels.
- **Verification:**
  - Add inline `assert`s covering grain/join cardinality, anti-leakage perturbation where temporal, and basic behavioral/sanity checks.
  - Run `uv run --no-sync python .claude/tools/check_notebook.py notebooks/py/<NN-name>.py` — fix all errors and review every `WARNING:` line.
