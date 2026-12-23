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
NAME = "<NN-name>"  # same as the spec file name, specs/<NN-name>.md
DATA = ROOT / "data"
FIGURES = ROOT / "docs" / "figures"
# Uncomment if modeling:
# MODELS = ROOT / "models"
# SEED = 42
# Add spec parameters here
# FIGURES.mkdir(parents=True, exist_ok=True)
# MODELS.mkdir(parents=True, exist_ok=True)  # always use MODELS / ..., never "models/..."

# %% [markdown]
# ## 1. Load & Validate Inputs
# **Question / intent:** load inputs from `DATA / ...` or the target source and verify the spec's `## Checks`.
# **Look for:** expected row grain, date span, missingness, and passing assertions before proceeding.

# %%
# Load inputs, assert expected invariants, and display(...) a compact schema/preview table

# %% [markdown]
# ## 2. <Step from spec>
# **Question / intent:** state the question or purpose from `specs/<NN-name>.md`'s `*(intent: ...)*`.
# **Look for:** the signal, threshold, or failure mode to inspect once this section runs.
#
# Keep one logical step or diagnostic per code cell; add subsections (`## 3. ...`) per spec step.
# Do not write findings or conclusions here before the notebook has been run.

# %%
# Implement one step and render a clean display(...) table or save a figure to FIGURES / f"{NAME}_<what>.png"

# %% [markdown]
# ## 3. Summary & Persisted Outputs
# Side-by-side summary table against the spec's `Success criteria`, plus any persisted artifacts
# (`FIGURES / f"{NAME}_<what>.png"`, `MODELS / ...`). Post-run conclusions belong in `report`, not here.

# %%
# Build a rounded summary DataFrame, call display(...), and persist outputs
