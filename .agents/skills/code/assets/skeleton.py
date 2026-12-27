# %% [markdown]
# # <NN-name>
# **Overview:** one sentence describing the decision/question investigated or built (from spec).
# **Spec:** specs/<NN-name>.md · **Split & quarantine:** discovery vs. validation/holdout scope

# %%
# Uncomment if running this notebook standalone outside the project venv:
# # %pip install -q
# Add third-party packages imported below, e.g.: pandas numpy matplotlib

# %%
import sys
from pathlib import Path

ROOT = next(
    (p for p in [Path.cwd(), *Path.cwd().parents] if (p / "pyproject.toml").exists()),
    Path.cwd(),
)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Add third-party and `src.*` imports needed for this notebook

# %% [markdown]
# ## Config
# Paths, split boundaries, and locked parameters. Change values here only.

# %%
NAME = "<NN-name>"  # matches specs/<NN-name>.md
DATA = ROOT / "data"
FIGURES = ROOT / "docs" / "figures"
# MODELS = ROOT / "models"
# SEED = 42
# Add spec parameters and split cutoffs here
# FIGURES.mkdir(parents=True, exist_ok=True)
# MODELS.mkdir(parents=True, exist_ok=True)  # always use MODELS / ..., never "models/..."

# %% [markdown]
# ## Shared Helpers & Evaluation Ruler
# Pure helper functions reused across every baseline and candidate so all comparisons share the
# exact same units, denominators, decision/tie-break rules (where applicable), and uncertainty method.

# %%
# Define shared scoring/metric/bootstrap/transform helpers (or import from `src.*` if shared across files)

# %% [markdown]
# ## 1. Do the raw inputs satisfy the grain and join contracts?
# **Question (Data & Quarantine):** Do keys match 1-to-1 / many-to-1 without silent duplication,
# missing links, or target leakage across splits?
# **Denominator & scope:** Full input inventory vs. locked discovery/dev split; verify structural
# nulls vs. true missingness before proceeding.

# %%
# Load inputs from `DATA / ...`, run `merge(..., validate=...)`, assert grain/key/split checks, and display(...) schema summary

# %% [markdown]
# ## 2. <Question from spec>
# **Question (`H#`):** State the concrete question from `specs/<NN-name>.md` (plus a 1-line
# intuition or mini-case if introducing a formula/transform).
# **Scope & limits:** Name the exact split, denominator, and what signal or failure mode to check
# once executed (what this check can and cannot prove). Keep zero pre-baked conclusions before run.

# %%
# Implement one logical step/diagnostic, run assertions, and display(...) a rounded table or save figure before plt.show()

# %% [markdown]
# ## 3. Summary & Persisted Outputs
# Side-by-side comparison against the spec's `Evaluation ruler` and `## Checks`, plus persisted
# artifacts (`FIGURES / f"{NAME}_<what>.png"`, `MODELS / ...`). Verified interpretations and
# post-run synthesis belong post-run (in chat, markdown-only annotation, or `report`).

# %%
# Build rounded summary DataFrame with raw counts + denominators, call display(...), and persist outputs
