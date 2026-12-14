# %% [markdown]
# # <NN-name>
# **Overview:** one sentence describing what we are exploring, building, or testing (from spec).
# **Spec:** specs/<NN-name>.md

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
# Paths and settings. Change values here only.

# %%
NAME = "NN-name"  # same as the spec file name, specs/NN-name.md
DATA = ROOT / "data"
MODELS = ROOT / "models"
FIGURES = ROOT / "docs" / "figures"
SEED = 42  # remove or pass to RNGs as needed
# Add spec parameters here
# FIGURES.mkdir(parents=True, exist_ok=True)
# MODELS.mkdir(parents=True, exist_ok=True)  # always use MODELS / ..., never "models/..."

# %% [markdown]
# ## 1. Load & Validate Inputs
# Load inputs from `DATA / ...` or the target source and assert the spec's `## Checks`.

# %%
# Load inputs and verify expected invariants

# %% [markdown]
# ## 2. Core Work
# Adapt sections to match `specs/<NN-name>.md`.

# %%
# Implement core analysis, modeling, or checks

# %% [markdown]
# ## 3. Summary & Outputs
# Summarize key results; save figures to `FIGURES / f"{NAME}_<what>.png"` or
# artifacts to `MODELS / ...` if applicable.

# %%
# Print summary / persist outputs
