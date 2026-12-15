"""Tests for code-graph generalization, AST resolution, step flows, and security."""

from __future__ import annotations

import json
import pathlib
import re
import sys
import textwrap

import pytest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import astparse  # noqa: E402
import model  # noqa: E402
import render  # noqa: E402


def _write(base: pathlib.Path, rel: str, text: str) -> pathlib.Path:
    target = base / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
    return target


def _extract_payload(html: str) -> dict:
    raw = html.split('<script type="application/json" id="graph-data">', 1)[1].split(
        "</script>", 1
    )[0]
    return json.loads(raw)


def _assert_safe_offline_html(html: str, tpl: str | None = None) -> None:
    tpl_text = (SCRIPTS_DIR / "graph-template.html").read_text(encoding="utf-8") if tpl is None else tpl
    assert "%%GRAPH_DATA%%" not in html
    urls = re.findall(r"https?://[^\s\"'<>]+", html)
    assert all(u == "http://www.w3.org/2000/svg" for u in urls)
    for forbidden in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
        "alert(",
        "confirm(",
        "prompt(",
        "fetch(",
        "XMLHttpRequest",
    ):
        assert forbidden not in tpl_text


@pytest.fixture()
def sample_project(tmp_path: pathlib.Path) -> pathlib.Path:
    """Create a realistic DS/MLE repo with chained calls, parallel work, and tests."""
    _write(
        tmp_path,
        "src/data.py",
        """
        \"\"\"Raw data loading and cleaning helpers.\"\"\"
        from pathlib import Path
        import pandas as pd

        RAW_CSV = Path("data/raw/sales.csv")

        class Helper:
            def __repr__(self) -> str:
                return "Helper()"

        def load_data(path: str = "sales.csv"):
            \"\"\"Load raw sales table.\"\"\"
            return pd.read_csv(RAW_CSV)

        def clean_data(df, drop_na: bool = True):
            return df.dropna() if drop_na else df

        def legacy_loader():
            return []
        """,
    )
    _write(
        tmp_path,
        "src/features.py",
        """
        class FeatureScaler:
            def _validate(self, df):
                return len(df) > 0

            def fit(self, df, scale: float = 1.0):
                \"\"\"Fit scaler on training rows.\"\"\"
                self._validate(df)
                return self

            def transform(self, df):
                return df

        def build_price_features(df):
            scaler = FeatureScaler().fit(df, scale=2.0)
            return scaler.transform(df)

        def build_text_features(df):
            return df

        def merge_features(price_df, text_df):
            return price_df
        """,
    )
    _write(
        tmp_path,
        "src/model.py",
        """
        from concurrent.futures import ThreadPoolExecutor
        import joblib

        MODEL_OUT = "models/model.joblib"

        def score_fold(fold: int, weight: float = 1.0) -> float:
            return fold * weight

        def eval_fold(fold: int) -> float:
            return float(fold)

        def train_model(df, lr: float = 0.01):
            with ThreadPoolExecutor(max_workers=2) as ex:
                fut = ex.submit(score_fold, 1, weight=lr)
            scores = joblib.Parallel(n_jobs=2)(
                joblib.delayed(eval_fold)(i) for i in range(2)
            )
            return {"fut": fut, "scores": scores}

        def save_model(mdl):
            joblib.dump(mdl, MODEL_OUT)

        def hash_bundle(path: str) -> str:
            return path
        """,
    )
    _write(
        tmp_path,
        "src/cli.py",
        """
        import asyncio
        from src.data import load_data
        from src import model as mdl_mod

        async def fetch_a():
            return 1

        async def fetch_b():
            return 2

        @app.command()
        async def run_batch(cb, unknown_obj):
            a, b = await asyncio.gather(fetch_a(), fetch_b())
            getattr(mdl_mod, "train_model")(a)
            cb(b)
            unknown_obj._validate()
            return a + b

        if __name__ == "__main__":
            raw = load_data()
            mdl_mod.train_model(raw, lr=0.1)
        """,
    )
    _write(
        tmp_path,
        "notebooks/py/01-pipeline.py",
        '''
        # %% [markdown]
        # # Pipeline Overview

        # %%
        from src.data import clean_data, load_data
        from src.features import build_price_features, build_text_features, merge_features
        from src.model import hash_bundle, save_model, train_model

        DOC_NOTE = """
        # %% [markdown]
        # Fake Heading Inside Multiline String
        """

        # %% [markdown]
        # ## Load & Clean

        # %%
        raw = load_data()
        clean = clean_data(raw, drop_na=True)

        # %% [markdown]
        # ## Feature Engineering

        # %%
        price_df = build_price_features(clean)
        text_df = build_text_features(clean)
        merged = merge_features(price_df, text_df)

        # %% [markdown]
        # ## Train & Export

        # %%
        trained = train_model(merged, lr=0.05)
        save_model(trained)
        bundle = {"trained": trained, "sha": hash_bundle("models/model.joblib")}
        ''',
    )
    _write(
        tmp_path,
        "tests/test_dummy.py",
        """
        from src.data import legacy_loader

        def test_legacy():
            assert legacy_loader() == []
        """,
    )
    return tmp_path


def test_build_chained_calls_parallel_and_artifacts(sample_project: pathlib.Path) -> None:
    graph = model.build(root=str(sample_project))
    payload = model.to_payload(graph, title="demo")

    file_paths = [f["path"] for f in payload["files"]]
    assert "tests/test_dummy.py" not in file_paths
    assert set(file_paths) == {
        "notebooks/py/01-pipeline.py",
        "src/cli.py",
        "src/data.py",
        "src/features.py",
        "src/model.py",
    }
    data_file = next(f for f in payload["files"] if f["path"] == "src/data.py")
    assert data_file["docstring"] == "Raw data loading and cleaning helpers."

    by_name = {n["name"]: n for n in payload["nodes"]}
    assert by_name["01-pipeline.py"]["kind"] == "notebook"
    assert by_name["cli.__main__"]["kind"] == "entrypoint"
    assert by_name["run_batch"]["kind"] == "entrypoint"
    assert by_name["run_batch"]["trigger"] == "cli"
    assert by_name["load_data"]["kind"] == "function"
    assert by_name["sales.csv"]["kind"] == "artifact"
    assert by_name["model.joblib"]["kind"] == "artifact"
    assert by_name["FeatureScaler._validate"]["isPrivate"] is True
    assert by_name["FeatureScaler.fit"]["isPrivate"] is False

    # Parameter extraction & docstring
    assert by_name["load_data"]["docstring"] == "Load raw sales table."
    assert by_name["train_model"]["params"] == [
        {"name": "df", "kind": "positional", "annotation": "", "default": ""},
        {"name": "lr", "kind": "positional", "annotation": "float", "default": "0.01"},
    ]

    # Call edges, chained calls, and notebook section
    edges_by_names = {
        (
            next(n["name"] for n in payload["nodes"] if n["id"] == e["f"]),
            next(n["name"] for n in payload["nodes"] if n["id"] == e["t"]),
            e["kind"],
        ): e
        for e in payload["edges"]
    }
    train_edge = edges_by_names[("01-pipeline.py", "train_model", "call")]
    assert train_edge["calls"][0]["args"] == "(merged, lr=0.05)"
    assert train_edge["calls"][0]["section"] == "Train & Export"

    # Chained constructor.fit() and subsequent method call both resolve cleanly
    assert ("build_price_features", "FeatureScaler.fit", "call") in edges_by_names
    assert ("build_price_features", "FeatureScaler.transform", "call") in edges_by_names
    assert ("FeatureScaler.fit", "FeatureScaler._validate", "call") in edges_by_names

    # All 3 parallel patterns
    assert edges_by_names[("train_model", "score_fold", "call")]["parallel"] is True
    assert (
        "ThreadPoolExecutor.submit"
        in edges_by_names[("train_model", "score_fold", "call")]["parallelKinds"]
    )
    assert edges_by_names[("train_model", "eval_fold", "call")]["parallel"] is True
    assert (
        "joblib.Parallel" in edges_by_names[("train_model", "eval_fold", "call")]["parallelKinds"]
    )
    assert edges_by_names[("run_batch", "fetch_a", "call")]["parallel"] is True
    assert edges_by_names[("run_batch", "fetch_b", "call")]["parallel"] is True

    # Literal artifacts read & write + file refs
    assert ("sales.csv", "load_data", "read") in edges_by_names
    assert ("save_model", "model.joblib", "write") in edges_by_names
    assert by_name["sales.csv"]["readFiles"]
    assert by_name["model.joblib"]["writeFiles"]

    # Unused excludes dunders and resolved chained FeatureScaler.fit/transform
    unused_names = {
        next(n["name"] for n in payload["nodes"] if n["id"] == uid)
        for uid in payload["derived"]["unused"]
    }
    assert "legacy_loader" in unused_names
    assert "FeatureScaler.fit" not in unused_names
    assert "FeatureScaler.transform" not in unused_names
    assert "Helper.__repr__" not in unused_names

    # High-signal unresolved flags (and NO false unresolved on scaler.transform or double getattr)
    unres_reasons = {u["reason"] for u in payload["unresolved"]}
    assert "dynamic getattr() dispatch" in unres_reasons
    assert "call on returned callable" not in unres_reasons
    assert "callback parameter 'cb'" in unres_reasons
    assert "untyped receiver method '._validate()'" in unres_reasons
    assert not any(".transform" in u["expr"] for u in payload["unresolved"])


def test_stepflow_stages_labels_and_reduction(sample_project: pathlib.Path) -> None:
    graph = model.build(root=str(sample_project))
    flows = {f["name"]: f for f in graph.step_flows}

    nb_flow = flows["01-pipeline.py"]
    # Stages deduplicate steps via stepIds, and ancestry is omitted
    assert "ancestry" not in graph.derived
    assert "ancestry" not in graph.file_view
    assert "ancestry" not in nb_flow
    step_by_id = {s["id"]: s for s in nb_flow["steps"]}
    assert nb_flow["stageKind"] == "stages"
    assert len(nb_flow["stages"]) == 1
    nb_stage = nb_flow["stages"][0]
    assert nb_stage["title"] == "01-pipeline.py"
    assert "rows" not in nb_stage
    assert nb_stage["stepCount"] == 8
    assert [step_by_id[sid]["calleeName"] for sid in nb_stage["stepIds"]] == [
        "load_data",
        "clean_data",
        "build_price_features",
        "build_text_features",
        "merge_features",
        "train_model",
        "save_model",
        "hash_bundle",
    ]
    assert "Pipeline Overview" not in [st["title"] for st in nb_flow["stages"]]
    assert [s["section"] for s in nb_flow["steps"]] == [
        "Load & Clean",
        "Load & Clean",
        "Feature Engineering",
        "Feature Engineering",
        "Feature Engineering",
        "Train & Export",
        "Train & Export",
        "Train & Export",
    ]
    assert [s["sectionDisplay"] for s in nb_flow["steps"]] == [s["section"] for s in nb_flow["steps"]]

    # Execution order & tiers match runtime flow: notebooks/cli tier 0, src/data < features < model
    by_file = {f["path"]: f for f in graph.files}
    assert by_file["notebooks/py/01-pipeline.py"]["tier"] == 0
    assert by_file["src/cli.py"]["tier"] == 0
    assert by_file["src/data.py"]["tier"] == 1
    assert 0 < by_file["src/data.py"]["execOrder"] < by_file["src/features.py"]["execOrder"]
    assert by_file["src/features.py"]["execOrder"] < by_file["src/model.py"]["execOrder"]
    assert by_file["notebooks/py/01-pipeline.py"]["hasDefinitions"] is False
    assert by_file["notebooks/py/01-pipeline.py"]["defCount"] == 0
    assert by_file["src/data.py"]["hasDefinitions"] is True
    assert by_file["src/data.py"]["defCount"] >= 4
    assert by_file["src/cli.py"]["hasDefinitions"] is True

    # Container assignment label & deps must not claim `bundle = hash_bundle(...)` or sibling dep
    load_step = next(s for s in nb_flow["steps"] if s["calleeName"] == "load_data")
    assert load_step["assignedInContainer"] is False
    bundle_step = next(s for s in nb_flow["steps"] if s["calleeName"] == "hash_bundle")
    assert bundle_step["label"].startswith("hash_bundle(")
    assert "[in bundle]" in bundle_step["label"]
    assert bundle_step["assignedInContainer"] is True
    assert bundle_step["directDeps"] == []

    # Transitive reduction drops direct S1 -> S5 shortcut when S1 -> S2 -> S3/S4 -> S5 exists
    by_callee = {s["calleeName"]: s for s in nb_flow["steps"]}
    edge_pairs = {(e["f"], e["t"]) for e in nb_flow["edges"]}
    assert (by_callee["load_data"]["id"], by_callee["clean_data"]["id"]) in edge_pairs
    assert (by_callee["load_data"]["id"], by_callee["merge_features"]["id"]) not in edge_pairs

    # asyncio.gather emits two parallel steps inside run_batch
    cli_flow = flows["run_batch"]
    gather_steps = [s for s in cli_flow["steps"] if s["parallel"]]
    assert {s["calleeName"] for s in gather_steps} == {"fetch_a", "fetch_b"}


def test_multi_notebook_pipeline_generalization(tmp_path: pathlib.Path) -> None:
    _write(
        tmp_path,
        "src/common.py",
        """
        import pandas as pd

        def load_raw(path: str):
            return pd.read_csv(path)

        def save_clean(df, out_path: str):
            df.to_parquet(out_path)

        def train_baseline(df):
            return df
        """,
    )
    _write(
        tmp_path,
        "notebooks/py/01-eda.py",
        """
        # %% [markdown]
        # # EDA
        # %%
        from src.common import load_raw
        df = load_raw("data/raw.csv")
        """,
    )
    _write(
        tmp_path,
        "notebooks/py/02-prep.py",
        """
        # %% [markdown]
        # # Prep
        # %%
        from src.common import load_raw, save_clean
        df = load_raw("data/raw.csv")
        save_clean(df, "data/clean.parquet")
        """,
    )
    _write(
        tmp_path,
        "notebooks/py/03-modeling.py",
        """
        # %% [markdown]
        # # Modeling
        # %%
        from src.common import load_raw, train_baseline
        df = load_raw("data/clean.parquet")
        mdl = train_baseline(df)
        """,
    )

    graph = model.build(root=str(tmp_path))
    assert [f["name"] for f in graph.step_flows] == [
        "01-eda.py",
        "02-prep.py",
        "03-modeling.py",
    ]
    for f in graph.step_flows:
        assert f["stageKind"] == "stages"
        assert [st["title"] for st in f["stages"]] == [f["name"]]
    load_raw_node = next(n for n in graph.nodes if n["name"] == "load_raw")
    callers = {e["f"] for e in graph.edges if e["t"] == load_raw_node["id"]}
    assert len(callers) == 3


def test_pure_api_project_generalization(tmp_path: pathlib.Path) -> None:
    _write(
        tmp_path,
        "src/inference.py",
        """
        def load_features(item_id: int) -> dict:
            return {"id": item_id}

        def predict_score(feats: dict) -> float:
            return 0.9
        """,
    )
    _write(
        tmp_path,
        "src/api.py",
        """
        \"\"\"Prediction FastAPI service.\"\"\"
        from src.inference import load_features, predict_score

        app = FastAPI()

        @app.get("/health")
        def health() -> dict:
            \"\"\"Health probe.\"\"\"
            return {"ok": True}

        @app.post("/predict")
        def predict(item_id: int) -> dict:
            \"\"\"Score one item.\"\"\"
            feats = load_features(item_id)
            score = predict_score(feats)
            return {"score": score}
        """,
    )

    graph = model.build(root=str(tmp_path))
    payload = model.to_payload(graph)
    assert payload["meta"]["apiRoutes"] == 2
    assert payload["meta"]["scripts"] == 0  # `app = FastAPI()` is NOT a script entrypoint

    flows = {f["routeLabel"]: f for f in graph.step_flows}
    assert set(flows) == {"GET /health", "POST /predict"}
    assert [s["calleeName"] for s in flows["POST /predict"]["steps"]] == [
        "load_features",
        "predict_score",
    ]
    assert flows["POST /predict"]["docstring"] == "Score one item."


def test_cli_main_unwrap_and_bare_script(tmp_path: pathlib.Path) -> None:
    _write(
        tmp_path,
        "src/core.py",
        """
        def fetch():
            return [1, 2]

        def summarize(xs):
            return len(xs)
        """,
    )
    _write(
        tmp_path,
        "src/job.py",
        """
        from src.core import fetch, summarize

        def main():
            \"\"\"Run batch job.\"\"\"
            xs = fetch()
            return summarize(xs)

        if __name__ == "__main__":
            raise SystemExit(main())
        """,
    )
    _write(
        tmp_path,
        "src/bare_run.py",
        """
        from src.core import fetch
        rows = fetch()
        """,
    )

    graph = model.build(root=str(tmp_path))
    flows = {f["name"]: f for f in graph.step_flows}
    assert flows["job.__main__"]["delegatedTo"] == "main"
    assert flows["job.__main__"]["displayTitle"] == "job.__main__ → main"
    assert [s["calleeName"] for s in flows["job.__main__"]["steps"]] == ["fetch", "summarize"]
    assert "bare_run.py" in flows


def test_pure_library_package_generalization(tmp_path: pathlib.Path) -> None:
    _write(
        tmp_path,
        "src/math_utils.py",
        """
        \"\"\"Vector utilities.\"\"\"
        def norm(xs: list[float]) -> float:
            return sum(xs)
        """,
    )
    _write(
        tmp_path,
        "src/stats.py",
        """
        from src.math_utils import norm

        def zscore(xs: list[float]) -> float:
            return norm(xs)
        """,
    )

    graph = model.build(root=str(tmp_path))
    assert graph.step_flows == []
    assert len(graph.files) == 2
    assert graph.file_view["edges"][0]["callCount"] == 1


def test_include_tests_and_cycles_and_syntax_errors(
    sample_project: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    graph_with_tests = model.build(root=str(sample_project), include_tests=True)
    assert "tests/test_dummy.py" in [f["path"] for f in graph_with_tests.files]

    _write(
        tmp_path,
        "src/cyc.py",
        """
        def ping(n):
            return pong(n)

        def pong(n):
            return ping(n)
        """,
    )
    _write(tmp_path, "src/broken.py", "def bad(:\n    pass\n")

    graph = model.build(root=str(tmp_path))
    assert len(graph.parse_errors) == 1
    assert graph.parse_errors[0]["file"] == "src/broken.py"
    assert len(graph.derived["cyclic"]) == 2


def test_mermaid_determinism_and_security(
    sample_project: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    _write(
        sample_project,
        "src/xss.py",
        """
        def evil(x: str = "</script><img src=x onerror=alert(1)>"):
            return x
        """,
    )

    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
    render.main(["--root", str(sample_project), "--name", "demo", "--out-dir", str(out1)])
    render.main(["--root", str(sample_project), "--name", "demo", "--out-dir", str(out2)])

    html1 = (out1 / "demo.html").read_text(encoding="utf-8")
    html2 = (out2 / "demo.html").read_text(encoding="utf-8")
    mmd1 = (out1 / "demo.mmd").read_text(encoding="utf-8")
    mmd2 = (out2 / "demo.mmd").read_text(encoding="utf-8")

    assert html1 == html2
    assert mmd1 == mmd2
    assert mmd1.startswith("flowchart TD\n")
    assert "subgraph ARTIFACTS" in mmd1
    assert "⚡" in mmd1
    assert '-.->|"read"|' in mmd1

    tpl = (SCRIPTS_DIR / "graph-template.html").read_text(encoding="utf-8")
    assert tpl.count("%%GRAPH_DATA%%") == 1
    assert "%%GRAPH_DATA%%" not in html1
    assert ".par-grid" not in tpl
    assert "makeNestedTree" not in tpl
    assert "FILE_COLORS" not in tpl
    assert ".par-rail" not in tpl
    assert "side-by-side" not in tpl
    assert "side-by-side" not in html1
    ptr_down_block = tpl.split('svg.addEventListener("pointerdown"', 1)[1].split(
        'svg.addEventListener("pointermove"', 1
    )[0]
    assert "setPointerCapture" not in ptr_down_block
    assert "dragMoved" in tpl and "setPointerCapture" in tpl
    assert "user-select:none" in tpl
    assert 'id="subnav"' in tpl
    assert "groupConsecutiveSteps" in tpl
    assert "fileEdgeCalledNames" in tpl
    assert "fileDisplayName" in tpl
    assert "Project Map" in tpl
    assert "Dependencies & Config" in tpl
    assert "Entrypoints" in tpl
    assert "makeFnAcc" in tpl
    assert "FILES.filter((f) => f.hasDefinitions)" in tpl
    assert "stageFileIds" in tpl
    assert "DAG & Pipeline Configuration" in tpl
    assert "Project & Tooling Configuration" in tpl
    assert "Artifacts & Diagnostics" in tpl
    assert "Steps (" in tpl
    assert "Local Functions in " not in tpl
    assert "appendLocalFunctionsSection" not in tpl
    assert "times total" not in tpl
    jump_block = tpl.split("function jumpToNode(", 1)[1].split("\n}\n", 1)[0]
    assert "isEntrypointFile" in jump_block
    assert '"fn-acc-" + n.id' in jump_block
    assert 'kind:"module"' in jump_block
    assert 'kind:"flow"' in jump_block
    assert 'kind:"artifacts"' in jump_block
    skill_md = (SCRIPTS_DIR.parent / "SKILL.md").read_text(encoding="utf-8")
    assert "NOT" in skill_md and ".mmd" in skill_md
    _assert_safe_offline_html(html1, tpl)
    assert "</script><img" not in html1
    assert "\\u003c/script\\u003e\\u003cimg" in html1


def test_dependencies_and_config_extraction_and_secret_safety(tmp_path: pathlib.Path) -> None:
    _write(
        tmp_path,
        "pyproject.toml",
        """
        [project]
        name = "demo-proj"
        requires-python = ">=3.12"
        dependencies = ["pandas>=2.2", "lightgbm>=4.3"]

        [dependency-groups]
        dev = ["pytest>=8.0"]

        [tool.ruff]
        line-length = 100
        """,
    )
    _write(tmp_path, "requirements-extra.txt", "scikit-learn>=1.5 # ml\n-e .\n")
    _write(
        tmp_path,
        "requirements-url.txt",
        "privpkg @ git+https://user:URL_SECRET_TOKEN@example.com/org/repo.git\n",
    )
    _write(tmp_path, "configs/train.yaml", "learning_rate: 0.05\napi_key: SUPER_SECRET_YAML_VAL\n")
    _write(tmp_path, "configs/secrets/db.yaml", "host: SECRET_DIR_VAL\n")
    _write(tmp_path, ".env", "DB_PASSWORD=SUPER_SECRET_ENV_VAL\n")
    _write(tmp_path, ".env.example", "DB_URL=postgres://SUPER_SECRET_EXAMPLE_VAL\n")
    _write(tmp_path, "jupytext.toml", 'formats = "notebooks///ipynb,notebooks/py///py:percent"\n')
    _write(
        tmp_path,
        "src/utils/yaml.py",
        """
        def parse_yaml_helper():
            return 1
        """,
    )
    _write(
        tmp_path,
        "src/app.py",
        """
        import json
        import pandas as pd
        import yaml

        def fit():
            import lightgbm as lgb
            return json, pd, yaml, lgb
        """,
    )

    graph = model.build(root=str(tmp_path))
    env = graph.project_env
    assert env["pythonRequires"] == ">=3.12"

    declared = {(d["name"], d["group"], d["source"]): d["spec"] for d in env["declared"]}
    assert declared[("pandas", "dependencies", "pyproject.toml")] == ">=2.2"
    assert declared[("lightgbm", "dependencies", "pyproject.toml")] == ">=4.3"
    assert declared[("pytest", "dev", "pyproject.toml")] == ">=8.0"
    assert declared[("scikit-learn", "extra", "requirements-extra.txt")] == ">=1.5"
    assert "URL_SECRET_TOKEN" not in declared[("privpkg", "url", "requirements-url.txt")]

    imported = {item["name"]: item["fileIds"] for item in env["imported"]}
    assert set(imported) == {"lightgbm", "pandas", "yaml"}
    assert imported["lightgbm"] == ["M1"]
    assert "json" not in imported

    cfg_map = {c["path"]: c for c in env["configs"]}
    assert ".env" not in cfg_map
    assert "configs/secrets/db.yaml" not in cfg_map
    assert cfg_map["pyproject.toml"]["keys"] == ["project", "dependency-groups", "tool.ruff"]
    assert cfg_map["configs/train.yaml"]["keys"] == ["learning_rate", "api_key"]
    assert cfg_map[".env.example"]["keys"] == ["DB_URL"]
    assert cfg_map["jupytext.toml"]["role"] == "notebook pairing"
    assert cfg_map["jupytext.toml"]["keys"] == ["formats"]

    out_dir = tmp_path / "out"
    render.main(["--root", str(tmp_path), "--name", "demo", "--out-dir", str(out_dir)])
    html = (out_dir / "demo.html").read_text(encoding="utf-8")
    assert "SUPER_SECRET_ENV_VAL" not in html
    assert "SUPER_SECRET_YAML_VAL" not in html
    assert "SUPER_SECRET_EXAMPLE_VAL" not in html
    assert "SECRET_DIR_VAL" not in html
    assert "URL_SECRET_TOKEN" not in html
    _assert_safe_offline_html(html)
    assert "learning_rate" in html
    assert "DB_URL" in html


def test_extraction_precision_and_edge_cases(tmp_path: pathlib.Path) -> None:
    _write(
        tmp_path,
        "src/lib.py",
        """
        from pathlib import Path
        import numpy as np

        class Form:
            def submit(self, payload):
                return payload

        class Scaler:
            def transform(self, df):
                return df

        def worker(x: int) -> int:
            return x + 1

        def use_annotated(s: Scaler, obj, mdl, df):
            np.save("models/arr.npy", df)
            val = getattr(obj, "x", None)
            dyn = getattr(mdl, "fn")(val)
            out = Form().submit(dyn)
            return s.transform(out)
        """,
    )
    _write(
        tmp_path,
        "src/runner.py",
        """
        from concurrent.futures import ThreadPoolExecutor
        from pathlib import Path
        from src.lib import worker

        def main(df):
            with open("data/out.csv", "w") as f:
                f.write("ok")
            out_path = Path("data/local.csv")
            df.to_csv(out_path)
            with ThreadPoolExecutor(max_workers=2) as ex:
                return list(ex.map(worker, [1, 2]))

        if __name__ == "__main__":
            main(None)
        """,
    )
    _write(tmp_path, "tests/test_smoke.py", "def test_ok():\n    assert True\n")

    graph = model.build(root=str(tmp_path))
    by_name = {n["name"]: n for n in graph.nodes}
    assert "arr.npy" in by_name and by_name["arr.npy"]["kind"] == "artifact"

    edges = {
        (
            next(n["name"] for n in graph.nodes if n["id"] == e["f"]),
            next(n["name"] for n in graph.nodes if n["id"] == e["t"]),
            e["kind"],
        ): e
        for e in graph.edges
    }
    assert ("use_annotated", "Scaler.transform", "call") in edges
    assert edges[("use_annotated", "Form.submit", "call")]["parallel"] is False
    assert ("use_annotated", "arr.npy", "write") in edges

    # Only `getattr(mdl, "fn")(val)` is flagged, never plain `getattr(obj, "x", None)`
    assert len(graph.unresolved) == 1
    assert graph.unresolved[0]["reason"] == "dynamic getattr() dispatch"

    # Unwrapped __main__ -> main() sees `with open(...)`, local Path I/O, and `ex.map`, and lib is tier 1
    by_file = {f["path"]: f for f in graph.files}
    assert by_file["src/lib.py"]["tier"] == 1
    runner_flow = next(f for f in graph.step_flows if f["name"] == "runner.__main__")
    reads_writes = {p for s in runner_flow["steps"] for p in s["writes"]}
    assert reads_writes == {"data/out.csv", "data/local.csv"}
    assert any(s["calleeName"] == "worker" and s["parallel"] for s in runner_flow["steps"])

    # Explicit tests/ path and root *.py + --include-tests
    explicit_tests = astparse.discover_files(["tests"], tmp_path, include_tests=False)
    assert [p.relative_to(tmp_path).as_posix() for p in explicit_tests] == ["tests/test_smoke.py"]

    root_proj = tmp_path / "root_only"
    _write(root_proj, "app.py", "print(1)\n")
    _write(root_proj, "tests/test_root.py", "def test_r():\n    pass\n")
    both_files = astparse.discover_files([], root_proj, include_tests=True)
    assert [p.relative_to(root_proj).as_posix() for p in both_files] == [
        "app.py",
        "tests/test_root.py",
    ]


def test_excluded_data_and_models_dirs(tmp_path: pathlib.Path) -> None:
    _write(tmp_path, "src/app.py", "def run():\n    return 1\n")
    _write(tmp_path, "data/scratch.py", "x = 1\n")
    _write(tmp_path, "models/export.py", "y = 2\n")
    _write(tmp_path, "docs/helper.py", "z = 3\n")

    found = astparse.discover_files(["."], tmp_path)
    rels = [p.relative_to(tmp_path).as_posix() for p in found]
    assert rels == ["src/app.py"]


def test_airflow_classic_dag_edges_stages_and_configs(tmp_path: pathlib.Path) -> None:
    _write(
        tmp_path,
        "pyproject.toml",
        """
        [project]
        name = "airflow-sales"
        dependencies = ["apache-airflow>=2.8"]
        """,
    )
    _write(tmp_path, "ruff.toml", "line-length = 100\n")
    _write(tmp_path, "airflow.cfg", "[core]\ndags_folder = dags\n")
    _write(tmp_path, "dags/config/sales.yaml", "schedule: daily\napi_token: SECRET_DAG_VAL\n")
    _write(tmp_path, "configs/dag_alerts.yaml", "slack_channel: alerts\n")
    _write(tmp_path, "configs/logging.yaml", "level: INFO\n")
    _write(
        tmp_path,
        "dags/tasks/extract.py",
        """
        def fetch_orders(day: str) -> list[dict]:
            return [{"day": day}]

        def validate_orders(rows: list[dict]) -> list[dict]:
            return rows
        """,
    )
    _write(
        tmp_path,
        "dags/tasks/transform.py",
        """
        def clean_sales(env: str = "dev") -> dict:
            return {"env": env}
        """,
    )
    _write(
        tmp_path,
        "plugins/services/scorer.py",
        """
        class ModelScorer:
            def __init__(self, model_path: str):
                self.model_path = model_path

            def score(self, payload: dict) -> float:
                return 0.95
        """,
    )
    _write(
        tmp_path,
        "plugins/operators/custom_op.py",
        """
        from airflow.models import BaseOperator
        from services.scorer import ModelScorer

        class ScoringOperator(BaseOperator):
            def __init__(self, model_path: str, **kwargs):
                super().__init__(**kwargs)
                self.scorer = ModelScorer(model_path)

            def execute(self, context):
                return self.scorer.score(context)
        """,
    )
    _write(
        tmp_path,
        "dags/sales_dag.py",
        """
        import logging
        from airflow import DAG
        from airflow.operators.bash import BashOperator
        from airflow.operators.python import PythonOperator
        from airflow.models.baseoperator import chain
        from airflow.utils.task_group import TaskGroup
        from operators.custom_op import ScoringOperator
        from tasks.transform import clean_sales

        logger = logging.getLogger(__name__)

        def extract_wrapper(ds: str):
            from tasks.extract import fetch_orders, validate_orders

            logger.info("Extracting %s", ds)
            rows = fetch_orders(ds)
            return validate_orders(rows)

        def transform_callable(ti, env: str = "dev"):
            _ = ti.xcom_pull(task_ids="fetch_orders")
            return clean_sales(env=env)

        with DAG(dag_id="sales_etl", schedule="@daily") as dag:
            with TaskGroup("ingestion") as tg_ingest:
                t_fetch = PythonOperator(
                    task_id="fetch_orders",
                    python_callable=extract_wrapper,
                    op_args=["{{ ds }}"],
                )
                t_dbt = BashOperator(task_id="dbt_run", bash_command="dbt run")
                t_fetch >> t_dbt

            t_clean = PythonOperator(
                task_id="transform",
                python_callable=transform_callable,
                op_kwargs={"env": "prod"},
            )
            t_score = ScoringOperator(task_id="score_daily", model_path="models/v1.pkl")
            chain(tg_ingest, t_clean, t_score)
        """,
    )

    graph = model.build(root=str(tmp_path))
    by_path = {f["path"]: f for f in graph.files}
    assert by_path["dags/sales_dag.py"]["isEntrypointFile"] is True
    assert by_path["dags/sales_dag.py"]["tier"] == 0
    assert by_path["dags/tasks/extract.py"]["tier"] == 1
    assert by_path["dags/tasks/transform.py"]["tier"] == 1
    assert by_path["plugins/operators/custom_op.py"]["tier"] == 1

    # Cross-file call edges exist and are non-zero
    file_id_by_path = {f["path"]: f["id"] for f in graph.files}
    f_edges = {(e["source"], e["target"]): e for e in graph.file_view["edges"]}
    for src_p, dst_p in (
        ("dags/sales_dag.py", "dags/tasks/extract.py"),
        ("dags/sales_dag.py", "dags/tasks/transform.py"),
        ("dags/sales_dag.py", "plugins/operators/custom_op.py"),
        ("plugins/operators/custom_op.py", "plugins/services/scorer.py"),
    ):
        edge = f_edges[(file_id_by_path[src_p], file_id_by_path[dst_p])]
        assert edge["callCount"] > 0

    unused_names = {
        next(n["name"] for n in graph.nodes if n["id"] == uid) for uid in graph.derived["unused"]
    }
    assert "ScoringOperator.execute" not in unused_names

    # DAG step flow has structured stages in topological order with deps
    assert len(graph.step_flows) == 1
    flow = graph.step_flows[0]
    assert flow["trigger"] == "dag"
    assert flow["displayTitle"] == "DAG sales_etl"
    stage_titles = [s["title"] for s in flow["stages"]]
    assert "ingestion" in stage_titles
    assert any("transform" in s["calleeName"] or "clean_sales" in s["calleeName"] for s in flow["steps"])
    score_step = next(s for s in flow["steps"] if "ScoringOperator" in s["calleeName"])
    assert score_step["directDeps"]
    assert all("sectionDisplay" not in s for s in flow["steps"])

    # Internal packages must NOT leak into imported third-party packages
    imported_names = {item["name"] for item in graph.project_env["imported"]}
    assert imported_names == {"airflow"}

    # Configs separated by category & secret values excluded
    cfg_cat = {c["path"]: c["category"] for c in graph.project_env["configs"]}
    assert cfg_cat["airflow.cfg"] == "dag"
    assert cfg_cat["dags/config/sales.yaml"] == "dag"
    assert cfg_cat["configs/dag_alerts.yaml"] == "dag"
    assert cfg_cat["configs/logging.yaml"] == "app"
    assert cfg_cat["pyproject.toml"] == "project"
    assert cfg_cat["ruff.toml"] == "project"
    assert graph.unresolved == []

    out_dir = tmp_path / "out"
    render.main(["--root", str(tmp_path), "--name", "airflow-demo", "--out-dir", str(out_dir)])
    html = (out_dir / "airflow-demo.html").read_text(encoding="utf-8")
    assert "SECRET_DAG_VAL" not in html


def test_airflow_taskflow_api_nested_tasks_and_groups(tmp_path: pathlib.Path) -> None:
    _write(
        tmp_path,
        "dags/ml/data.py",
        """
        def load_region(region: str) -> dict:
            return {"region": region}

        def list_chunks() -> list[int]:
            return [1, 2]
        """,
    )
    _write(
        tmp_path,
        "dags/ml/train.py",
        """
        def fit_model(data: dict) -> dict:
            return {"model": data}

        def eval_model(mdl: dict) -> float:
            return 0.9
        """,
    )
    _write(
        tmp_path,
        "dags/ml_pipeline.py",
        """
        from airflow.decorators import dag, task, task_group
        from ml.data import list_chunks, load_region
        from ml.train import eval_model, fit_model

        @dag(dag_id="ml_training", schedule="@weekly")
        def ml_training():
            @task
            def ingest(region: str):
                return load_region(region)

            @task
            def score_chunk(chunk: int):
                return chunk * 2

            @task_group(group_id="modeling")
            def modeling_group(dataset):
                @task
                def train(d):
                    return fit_model(d)

                @task
                def evaluate(m):
                    return eval_model(m)

                m = train(dataset)
                return evaluate(m)

            data = ingest.override(task_id="ingest_eu")("eu")
            chunks = list_chunks()
            scores = score_chunk.expand(chunk=chunks)
            metrics = modeling_group(data)
            scores >> metrics

        ml_training()
        """,
    )

    graph = model.build(root=str(tmp_path))
    assert len(graph.step_flows) == 1
    flow = graph.step_flows[0]
    assert flow["trigger"] == "dag"
    assert flow["displayTitle"] == "DAG ml_training"

    file_id_by_path = {f["path"]: f["id"] for f in graph.files}
    f_edges = {(e["source"], e["target"]): e for e in graph.file_view["edges"]}
    assert f_edges[(file_id_by_path["dags/ml_pipeline.py"], file_id_by_path["dags/ml/data.py"])]["callCount"] > 0
    assert f_edges[(file_id_by_path["dags/ml_pipeline.py"], file_id_by_path["dags/ml/train.py"])]["callCount"] > 0

    stage_titles = [s["title"] for s in flow["stages"]]
    assert "modeling" in stage_titles
    mod_stage = next(s for s in flow["stages"] if s["title"] == "modeling")
    step_by_id = {s["id"]: s for s in flow["steps"]}
    mod_callees = [step_by_id[sid]["calleeName"] for sid in mod_stage["stepIds"]]
    assert "fit_model" in mod_callees
    assert "eval_model" in mod_callees

    expand_steps = [s for s in flow["steps"] if s["parallel"]]
    assert len(expand_steps) == 1
    assert expand_steps[0]["parallelKind"] == "airflow.expand"
    assert graph.unresolved == []


def test_production_reexports_comment_sections_and_phase_unwrapping(
    tmp_path: pathlib.Path,
) -> None:
    _write(tmp_path, "pkg/__init__.py", "")
    _write(
        tmp_path,
        "pkg/services/__init__.py",
        """
        from .billing import BaseClient, BillingClient, make_client
        """,
    )
    _write(
        tmp_path,
        "pkg/services/billing.py",
        """
        import pandas as pd

        class BaseClient:
            def base_helper(self) -> int:
                return 1

        class BillingClient(BaseClient):
            def fetch_billing(self, conn) -> object:
                df = pd.read_sql("SELECT u.id FROM db.users", conn)
                return self.base_helper(), df

        def make_client() -> BillingClient:
            return BillingClient()
        """,
    )
    _write(
        tmp_path,
        "pkg/comment_job.py",
        """
        from pkg.services import make_client

        def run_job(conn):
            # --- Load ---
            client = make_client()
            # Step 2: Transform
            return client.fetch_billing(conn)

        if __name__ == "__main__":
            run_job(None)
        """,
    )
    _write(
        tmp_path,
        "pkg/phase_job.py",
        """
        from pkg.services import BillingClient, make_client

        def load_phase():
            return make_client()

        def export_phase(client: BillingClient):
            return client.fetch_billing(None)

        def main():
            c = load_phase()
            return export_phase(c)

        if __name__ == "__main__":
            main()
        """,
    )

    graph = model.build(["pkg"], root=str(tmp_path))
    assert [n for n in graph.nodes if n["kind"] == "artifact"] == []
    edges_by_names = {
        (
            next(n["name"] for n in graph.nodes if n["id"] == e["f"]),
            next(n["name"] for n in graph.nodes if n["id"] == e["t"]),
        )
        for e in graph.edges
        if e["kind"] == "call"
    }
    assert ("BillingClient.fetch_billing", "BaseClient.base_helper") in edges_by_names
    assert ("run_job", "BillingClient.fetch_billing") in edges_by_names
    assert ("export_phase", "BillingClient.fetch_billing") in edges_by_names

    flows = {f["name"]: f for f in graph.step_flows}
    comment_flow = flows["comment_job.__main__"]
    assert comment_flow["stageKind"] == "stages"
    assert [st["title"] for st in comment_flow["stages"]] == ["Load", "Transform"]
    assert all("sectionDisplay" not in s for s in comment_flow["steps"])

    phase_flow = flows["phase_job.__main__"]
    assert phase_flow["stageKind"] == "phases"
    assert phase_flow["delegatedTo"] == "main"
    assert phase_flow["stages"] == [{"title": "main", "stepCount": 2, "stepIds": ["S1", "S2"]}]
    assert [s["calleeName"] for s in phase_flow["steps"]] == ["load_phase", "export_phase"]
    assert all(
        s["phaseTitle"] == "main" and s["phaseAnchorStepId"] is None
        for s in phase_flow["steps"]
    )
    assert all("sectionDisplay" not in s for s in phase_flow["steps"])


def test_airflow_orchestrator_absorbs_step_mains_across_operators(tmp_path):
    """Orchestrator DAG absorbs step main.py entrypoints across Python, Bash, Pod, custom & factory ops."""
    _write(
        tmp_path,
        "src/extract/client.py",
        """
        def fetch_raw(date_str: str):
            return {"date": date_str}
        """,
    )
    _write(
        tmp_path,
        "src/extract/main.py",
        """
        from src.extract.client import fetch_raw

        def main(ds="2026-01-01"):
            return fetch_raw(ds)

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "src/transform/cleaner.py",
        """
        def clean_rows(ds: str):
            return ds.strip()
        """,
    )
    _write(
        tmp_path,
        "src/transform/main.py",
        """
        from src.transform.cleaner import clean_rows

        def main():
            return clean_rows("2026-01-01")

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "src/train/trainer.py",
        """
        def fit_model(epochs: int):
            return epochs
        """,
    )
    _write(
        tmp_path,
        "src/train/main.py",
        """
        from src.train.trainer import fit_model

        def main():
            return fit_model(5)

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "src/score/scorer.py",
        """
        def run_scoring():
            return [1.0]
        """,
    )
    _write(
        tmp_path,
        "src/score/main.py",
        """
        from src.score.scorer import run_scoring

        def main():
            return run_scoring()

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "src/publish/sink.py",
        """
        def push_metrics():
            return True
        """,
    )
    _write(
        tmp_path,
        "src/publish/main.py",
        """
        from src.publish.sink import push_metrics

        def main():
            return push_metrics()

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "dags/main.py",
        """
        from airflow import DAG
        from airflow.operators.bash import BashOperator
        from airflow.operators.python import PythonOperator
        from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
        from src.extract.main import main as extract_main

        class CustomStepOperator:
            def __init__(self, task_id: str, script: str):
                self.task_id = task_id
                self.script = script

        def make_publish_task(task_id: str, script: str):
            return BashOperator(task_id=task_id, bash_command=f"python {script}")

        with DAG(dag_id="prod_pipeline") as dag:
            extract = PythonOperator(task_id="extract", python_callable=extract_main)
            transform = BashOperator(
                task_id="transform",
                bash_command="python src/transform/main.py --date {{ ds }}",
            )
            train = KubernetesPodOperator(
                task_id="train",
                name="train-pod",
                cmds=["python", "-m", "src.train.main"],
            )
            score = CustomStepOperator(task_id="score", script="src/score/main.py")
            publish = make_publish_task("publish", "src/publish/main.py")
            notify = BashOperator(task_id="notify", bash_command="echo done")
            extract >> transform >> train >> score >> publish >> notify

        if __name__ == "__main__":
            dag.test()
        """,
    )

    graph = model.build(["dags", "src"], root=str(tmp_path))
    meta = model.to_payload(graph)["meta"]
    assert meta["entrypoints"] == 1
    assert meta["dags"] == 1
    assert len(graph.step_flows) == 1
    assert graph.unresolved == []

    flow = graph.step_flows[0]
    assert flow["trigger"] == "dag"
    assert flow["file"] == "dags/main.py"
    assert [st["title"] for st in flow["stages"]] == [
        "extract",
        "transform",
        "train",
        "score",
        "publish",
        "notify",
    ]
    assert all(st.get("operator") for st in flow["stages"])
    file_id_by_path = {f["path"]: f["id"] for f in graph.files}
    assert [st.get("fileIds") for st in flow["stages"][:5]] == [
        [file_id_by_path["src/extract/main.py"]],
        [file_id_by_path["src/transform/main.py"]],
        [file_id_by_path["src/train/main.py"]],
        [file_id_by_path["src/score/main.py"]],
        [file_id_by_path["src/publish/main.py"]],
    ]
    assert "fileIds" not in flow["stages"][5]
    assert all("fileId" not in st for st in flow["stages"])

    step_callees = {s.get("calleeName") for s in flow["steps"]}
    assert {
        "fetch_raw",
        "clean_rows",
        "fit_model",
        "run_scoring",
        "push_metrics",
    }.issubset(step_callees)

    tiers = {f["path"]: f["tier"] for f in graph.files}
    assert {p for p, t in tiers.items() if t == 0} == {"dags/main.py"}
    assert {p for p, t in tiers.items() if t == 1} == {
        "src/extract/main.py",
        "src/transform/main.py",
        "src/train/main.py",
        "src/score/main.py",
        "src/publish/main.py",
    }
    assert {p for p, t in tiers.items() if t == 2} == {
        "src/extract/client.py",
        "src/transform/cleaner.py",
        "src/train/trainer.py",
        "src/score/scorer.py",
        "src/publish/sink.py",
    }

    ep_files = {f["path"] for f in graph.files if f["isEntrypointFile"]}
    assert ep_files == {"dags/main.py"}

    fe_pairs = {(e["source"], e["target"]): e["callCount"] for e in graph.file_view["edges"]}
    for step_mod in (
        "src/extract/main.py",
        "src/transform/main.py",
        "src/train/main.py",
        "src/score/main.py",
        "src/publish/main.py",
    ):
        assert fe_pairs[(file_id_by_path["dags/main.py"], file_id_by_path[step_mod])] > 0


def test_airflow_custom_operator_helper_multiline_and_flat_imports(
    tmp_path: pathlib.Path,
) -> None:
    """Custom operator with multiline helper path-builder, f-string task_id, and flat imports."""
    _write(
        tmp_path,
        "src/common/shared.py",
        """
        def load_config(env: str) -> dict:
            return {"env": env}

        def format_output(score: float) -> str:
            return f"{score:.2f}"
        """,
    )
    _write(
        tmp_path,
        "src/eval/other.py",
        """
        def judge(cfg: dict) -> float:
            return 0.99 if cfg else 0.0
        """,
    )
    _write(
        tmp_path,
        "src/jobs/prepare.py",
        """
        import shared

        cfg = shared.load_config("prod")
        """,
    )
    _write(
        tmp_path,
        "src/jobs/evaluate.py",
        """
        import shared
        from other import judge

        def main():
            cfg = shared.load_config("prod")
            score = judge(cfg)
            return shared.format_output(score)

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "src/jobs/summary.py",
        """
        def publish_summary(label: str) -> str:
            return label
        """,
    )
    _write(
        tmp_path,
        "dags/eval_dag.py",
        """
        from airflow import DAG
        from external_ops import CustomJobOperator, build_uri
        from jobs.summary import publish_summary

        ENV = "prod"

        def build_eval_dag(stage_prefix: str = "nightly"):
            with DAG(dag_id=f"{ENV}_eval_dag") as dag:
                prepare = CustomJobOperator(
                    task_id=f"{ENV}_prepare",
                    py_files=[
                        build_uri("common/shared.py"),
                        build_uri("eval/other.py"),
                    ],
                    entry=build_uri("jobs", "prepare.py"),
                )
                evaluate = CustomJobOperator(
                    task_id=f"{stage_prefix}_evaluate",
                    entry=build_uri("jobs/evaluate.py"),
                    py_files=[
                        build_uri("common/shared.py"),
                        build_uri("eval/other.py"),
                    ],
                )
                summary = CustomJobOperator(
                    task_id=f"{ENV}_summary",
                    handler=publish_summary,
                )
                prepare >> evaluate >> summary
            return dag
        """,
    )

    graph = model.build(root=str(tmp_path))
    meta = model.to_payload(graph)["meta"]
    assert meta["entrypoints"] == 1
    assert meta["dags"] == 1
    assert meta["scripts"] == 0
    assert len(graph.step_flows) == 1
    assert graph.unresolved == []
    assert graph.derived["unused"] == []

    flow = graph.step_flows[0]
    assert flow["trigger"] == "dag"
    assert flow["displayTitle"] == "DAG prod_eval_dag"
    stage_titles = [st["title"] for st in flow["stages"]]
    assert stage_titles == ["prod_prepare", "{stage_prefix}_evaluate", "prod_summary"]
    assert all(st.get("operator") == "CustomJobOperator" for st in flow["stages"])

    file_id_by_path = {f["path"]: f["id"] for f in graph.files}
    assert flow["stages"][0].get("fileIds") == [file_id_by_path["src/jobs/prepare.py"]]
    assert flow["stages"][1].get("fileIds") == [file_id_by_path["src/jobs/evaluate.py"]]

    steps_by_callee = {s["calleeName"]: s for s in flow["steps"]}
    for expected in ("shared.load_config", "judge", "shared.format_output", "publish_summary"):
        assert expected in steps_by_callee
        assert steps_by_callee[expected]["targetNodeId"] is not None

    tiers = {f["path"]: f["tier"] for f in graph.files}
    assert tiers["dags/eval_dag.py"] == 0
    assert tiers["src/jobs/prepare.py"] == 1
    assert tiers["src/jobs/evaluate.py"] == 1
    assert tiers["src/jobs/summary.py"] == 1
    assert tiers["src/common/shared.py"] == 2
    assert tiers["src/eval/other.py"] == 2

    fe_pairs = {(e["source"], e["target"]): e["callCount"] for e in graph.file_view["edges"]}
    assert fe_pairs[(file_id_by_path["dags/eval_dag.py"], file_id_by_path["src/jobs/prepare.py"])] > 0
    assert fe_pairs[(file_id_by_path["dags/eval_dag.py"], file_id_by_path["src/jobs/evaluate.py"])] > 0
    assert fe_pairs[(file_id_by_path["src/jobs/evaluate.py"], file_id_by_path["src/common/shared.py"])] > 0
    assert fe_pairs[(file_id_by_path["src/jobs/evaluate.py"], file_id_by_path["src/eval/other.py"])] > 0

    imported_names = {item["name"] for item in graph.project_env["imported"]}
    assert "shared" not in imported_names
    assert "other" not in imported_names
    assert "external_ops" in imported_names


def test_flat_import_resolution_safety_and_edge_cases(tmp_path: pathlib.Path) -> None:
    """Leaf fallback stays symbol-verified, respects ambiguity, handles aliases/classes and URIs."""
    _write(
        tmp_path,
        "src/utils/yaml.py",
        """
        def parse_yaml_helper():
            return {}
        """,
    )
    _write(
        tmp_path,
        "src/utils/json.py",
        """
        def parse_json_helper():
            return {}
        """,
    )
    _write(
        tmp_path,
        "src/app.py",
        """
        import json
        import yaml

        def run_app(raw: str):
            return yaml.safe_load(raw), json.loads(raw)
        """,
    )
    shadow_graph = model.build(root=str(tmp_path))
    shadow_imported = {item["name"] for item in shadow_graph.project_env["imported"]}
    assert "yaml" in shadow_imported
    assert shadow_graph.file_view["edges"] == []

    proj = tmp_path / "flat_cases"
    _write(proj, "src/pkg_a/utils.py", "def only_a():\n    return 1\n")
    _write(proj, "src/pkg_b/utils.py", "def only_b():\n    return 2\n")
    _write(
        proj,
        "src/other/ambig_job.py",
        """
        import utils

        def run():
            return utils.only_a()
        """,
    )
    _write(proj, "src/team_a/common/helpers.py", "def team_fn():\n    return 'a'\n")
    _write(proj, "src/team_b/common/helpers.py", "def team_fn():\n    return 'b'\n")
    _write(
        proj,
        "src/team_a/jobs/run.py",
        """
        from helpers import team_fn

        def execute():
            return team_fn()
        """,
    )
    _write(
        proj,
        "src/shared_mod/common_lib.py",
        """
        def ping():
            return "ok"
        """,
    )
    _write(
        proj,
        "src/eval_mod/judger.py",
        """
        class Judge:
            def score(self):
                return 1.0

        def make_verdict():
            return "pass"
        """,
    )
    _write(
        proj,
        "src/jobs/step_a.py",
        """
        import common_lib as cl
        from judger import Judge, make_verdict as verdict

        def main():
            cl.ping()
            Judge().score()
            return verdict()

        if __name__ == "__main__":
            main()
        """,
    )
    _write(proj, "src/jobs/step_b.py", "def main():\n    return 42\n\nif __name__ == '__main__':\n    main()\n")
    _write(
        proj,
        "dags/uri_dag.py",
        """
        from airflow import DAG
        from ext import CustomOp, make_uri

        with DAG(dag_id="uri_dag") as dag:
            CustomOp(task_id="a", entry=make_uri("gs://bucket/v2/jobs/step_a.py")) >> CustomOp(task_id="b", entry=make_uri("gs://bucket/v2/jobs/step_b.py"))
        """,
    )

    graph = model.build(root=str(proj))
    f_by_id = {f["id"]: f["path"] for f in graph.files}
    fe_paths = {(f_by_id[e["source"]], f_by_id[e["target"]]) for e in graph.file_view["edges"]}
    assert ("src/other/ambig_job.py", "src/pkg_a/utils.py") not in fe_paths
    assert ("src/other/ambig_job.py", "src/pkg_b/utils.py") not in fe_paths
    assert ("src/team_a/jobs/run.py", "src/team_a/common/helpers.py") in fe_paths
    assert ("src/team_a/jobs/run.py", "src/team_b/common/helpers.py") not in fe_paths

    flow = next(f for f in graph.step_flows if f["trigger"] == "dag")
    assert [st["title"] for st in flow["stages"]] == ["a", "b"]
    callees = {s["calleeName"]: s["targetNodeId"] for s in flow["steps"]}
    assert callees["cl.ping"] is not None
    assert callees["Judge.score"] is not None
    assert callees["verdict"] is not None


def _write_spine_sample_modules(base: pathlib.Path) -> None:
    _write(base, "src/cfg_loader.py", "def parse_cli_cfg(raw):\n    return {'limit': 10}\n")
    _write(base, "src/env_mod.py", "def configure_env(cfg):\n    return cfg\n")
    _write(
        base,
        "src/rules_mod.py",
        """
        def filter_items(rows):
            return rows

        def cap_items(rows):
            return rows
        """,
    )
    _write(base, "src/worker_mod.py", "def process_item(item):\n    return item\n")


def test_main_unwrap_with_bootstrap_and_spine_phases(tmp_path: pathlib.Path) -> None:
    """__main__ with cross-file bootstrap unwraps terminal main() into identical spine phases as CLI."""
    _write_spine_sample_modules(tmp_path)
    _write(
        tmp_path,
        "src/batch_job.py",
        """
        import argparse
        from concurrent.futures import ThreadPoolExecutor
        from src.cfg_loader import parse_cli_cfg
        from src.env_mod import configure_env
        from src.rules_mod import cap_items, filter_items
        from src.worker_mod import process_item

        def _load_candidates(cfg):
            return [cfg]

        def _normalize_local(rows):
            return rows

        def _log_banner():
            return "ready"

        def main(cfg):
            configure_env(cfg)
            _log_banner()
            cands = _load_candidates(cfg)
            norm = _normalize_local(cands)
            pending = filter_items(norm)
            capped = cap_items(pending)
            with ThreadPoolExecutor(max_workers=2) as pool:
                return list(pool.map(process_item, capped))

        if __name__ == "__main__":
            parser = argparse.ArgumentParser()
            args = parser.parse_args()
            cfg = parse_cli_cfg(args)
            main(cfg)
        """,
    )
    _write(
        tmp_path,
        "src/cli_job.py",
        """
        from concurrent.futures import ThreadPoolExecutor
        from src.env_mod import configure_env
        from src.rules_mod import cap_items, filter_items
        from src.worker_mod import process_item

        def _load_candidates(cfg):
            return [cfg]

        def _normalize_local(rows):
            return rows

        def _log_banner():
            return "ready"

        @app.command()
        def run_cli(cfg):
            configure_env(cfg)
            _log_banner()
            cands = _load_candidates(cfg)
            norm = _normalize_local(cands)
            pending = filter_items(norm)
            capped = cap_items(pending)
            with ThreadPoolExecutor(max_workers=2) as pool:
                return list(pool.map(process_item, capped))
        """,
    )

    graph = model.build(["src"], root=str(tmp_path))
    flows = {f["name"]: f for f in graph.step_flows}
    main_flow = flows["batch_job.__main__"]
    cli_flow = flows["run_cli"]

    assert main_flow["delegatedTo"] == "main"
    assert main_flow["stageKind"] == "phases"
    assert cli_flow["stageKind"] == "phases"

    expected_titles = ["configure_env", "_log_banner", "filter_items", "cap_items", "process_item"]
    assert [st["title"] for st in main_flow["stages"]] == expected_titles
    assert [st["title"] for st in cli_flow["stages"]] == expected_titles
    assert [st["stepCount"] for st in main_flow["stages"]] == [1, 1, 3, 1, 1]
    assert [st["stepCount"] for st in cli_flow["stages"]] == [1, 1, 3, 1, 1]

    by_callee = {s["calleeName"]: s for s in main_flow["steps"]}
    filter_phase = by_callee["filter_items"]["phaseId"]
    assert by_callee["_load_candidates"]["phaseId"] == filter_phase
    assert by_callee["_normalize_local"]["phaseId"] == filter_phase
    assert by_callee["_load_candidates"]["phaseAnchorStepId"] == by_callee["filter_items"]["id"]
    assert by_callee["_log_banner"]["phaseId"] != filter_phase
    assert by_callee["process_item"]["parallel"] is True


def test_dag_delegated_script_uses_shared_spine_phases(tmp_path: pathlib.Path) -> None:
    """DAG custom operator delegating to bootstrap+main() script preserves task stage + spine phases."""
    _write_spine_sample_modules(tmp_path)
    _write(
        tmp_path,
        "src/step_job.py",
        """
        import argparse
        from concurrent.futures import ThreadPoolExecutor
        from src.cfg_loader import parse_cli_cfg
        from src.env_mod import configure_env
        from src.rules_mod import cap_items, filter_items
        from src.worker_mod import process_item

        def _load_candidates(cfg):
            return [cfg]

        def _normalize_local(rows):
            return rows

        def main(cfg):
            configure_env(cfg)
            cands = _load_candidates(cfg)
            norm = _normalize_local(cands)
            pending = filter_items(norm)
            capped = cap_items(pending)
            with ThreadPoolExecutor(max_workers=2) as pool:
                return list(pool.map(process_item, capped))

        if __name__ == "__main__":
            parser = argparse.ArgumentParser()
            args = parser.parse_args()
            cfg = parse_cli_cfg(args)
            main(cfg)
        """,
    )
    _write(
        tmp_path,
        "dags/pipeline_dag.py",
        """
        from airflow import DAG
        from custom_pkg import FictionalStepOperator, make_path

        with DAG(dag_id="fictional_dag") as dag:
            run_step = FictionalStepOperator(
                task_id="run_step",
                script_uri=make_path("src/step_job.py"),
            )
        """,
    )

    graph = model.build(["dags", "src"], root=str(tmp_path))
    meta = model.to_payload(graph)["meta"]
    assert meta["entrypoints"] == 1
    assert meta["dags"] == 1
    assert meta["scripts"] == 0
    assert len(graph.step_flows) == 1

    flow = graph.step_flows[0]
    assert flow["stageKind"] == "tasks"
    assert len(flow["stages"]) == 1
    stage = flow["stages"][0]
    assert stage["title"] == "run_step"
    assert stage["operator"] == "FictionalStepOperator"
    file_id_by_path = {f["path"]: f["id"] for f in graph.files}
    assert stage["fileIds"] == [file_id_by_path["src/step_job.py"]]

    phase_runs: list[tuple[str, str]] = []
    for st in flow["steps"]:
        if not phase_runs or phase_runs[-1][0] != st["phaseId"]:
            phase_runs.append((st["phaseId"], st["phaseTitle"]))
    assert [title for _, title in phase_runs] == [
        "configure_env",
        "filter_items",
        "cap_items",
        "process_item",
    ]
    by_callee = {s["calleeName"]: s for s in flow["steps"]}
    assert by_callee["_load_candidates"]["phaseId"] == by_callee["filter_items"]["phaseId"]
    assert by_callee["_normalize_local"]["phaseId"] == by_callee["filter_items"]["phaseId"]


def test_spine_negative_cases_unwrap_local_chain_and_recursion(tmp_path: pathlib.Path) -> None:
    """Two locals or non-terminal local do not unwrap; pure local chains & recursion stay safe."""
    _write(tmp_path, "src/sink_mod.py", "def emit_result(val):\n    return val\n")
    _write(
        tmp_path,
        "src/two_locals.py",
        """
        def setup_local():
            return 1

        def run_local(x):
            return x + 1

        if __name__ == "__main__":
            v = setup_local()
            run_local(v)
        """,
    )
    _write(
        tmp_path,
        "src/non_terminal.py",
        """
        from src.sink_mod import emit_result

        def run_local():
            return 1

        if __name__ == "__main__":
            res = run_local()
            emit_result(res)
        """,
    )
    _write(
        tmp_path,
        "src/local_chain.py",
        """
        def step_one():
            return [1]

        def step_two(xs):
            return [x + 1 for x in xs]

        def step_three(xs):
            return sum(xs)

        def main():
            a = step_one()
            b = step_two(a)
            return step_three(b)

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "src/recursive_job.py",
        """
        def main(n: int = 3):
            if n <= 0:
                return 0
            return main(n - 1)

        if __name__ == "__main__":
            main()
        """,
    )

    graph = model.build(["src"], root=str(tmp_path))
    flows = {f["name"]: f for f in graph.step_flows}

    two_flow = flows["two_locals.__main__"]
    assert two_flow["delegatedTo"] == ""
    assert two_flow["stages"] == [
        {"title": "two_locals.__main__", "stepCount": 2, "stepIds": ["S1", "S2"]}
    ]
    assert [s["calleeName"] for s in two_flow["steps"]] == [
        "setup_local",
        "run_local",
    ]
    assert all(s["phaseAnchorStepId"] is None for s in two_flow["steps"])

    non_term_flow = flows["non_terminal.__main__"]
    assert non_term_flow["delegatedTo"] == ""
    assert non_term_flow["stages"] == [
        {"title": "emit_result", "stepCount": 2, "stepIds": ["S1", "S2"]}
    ]
    assert [s["calleeName"] for s in non_term_flow["steps"]] == [
        "run_local",
        "emit_result",
    ]
    assert all(s["phaseAnchorStepId"] == "S2" for s in non_term_flow["steps"])

    local_flow = flows["local_chain.__main__"]
    assert local_flow["delegatedTo"] == "main"
    assert local_flow["stages"] == [{"title": "main", "stepCount": 3, "stepIds": ["S1", "S2", "S3"]}]
    assert [s["calleeName"] for s in local_flow["steps"]] == ["step_one", "step_two", "step_three"]
    assert all(
        s["phaseTitle"] == "main" and s["phaseAnchorStepId"] is None
        for s in local_flow["steps"]
    )

    rec_flow = flows["recursive_job.__main__"]
    assert rec_flow["delegatedTo"] == "main"
    assert rec_flow["stages"] == [{"title": "main", "stepCount": 1, "stepIds": ["S1"]}]
    assert [s["calleeName"] for s in rec_flow["steps"]] == ["main"]
    assert rec_flow["steps"][0]["phaseAnchorStepId"] is None


def test_calls_source_order_and_html_spine_rendering(tmp_path: pathlib.Path) -> None:
    """Edges carry source call lines for Calls sorting, and HTML renders deterministic phases."""
    _write(
        tmp_path,
        "src/ops.py",
        """
        def alpha():
            return 1

        def beta():
            return 2

        def zeta():
            return 3
        """,
    )
    _write(
        tmp_path,
        "src/caller.py",
        """
        from src.ops import alpha, beta, zeta

        def orchestrate():
            z = zeta()
            a = alpha()
            b = beta()
            return z, a, b

        if __name__ == "__main__":
            orchestrate()
        """,
    )

    graph = model.build(["src"], root=str(tmp_path))
    by_name = {n["name"]: n for n in graph.nodes}
    orch_id = by_name["orchestrate"]["id"]
    out_edges = [e for e in graph.edges if e["f"] == orch_id and e["kind"] == "call"]
    ordered_targets = [
        next(n["name"] for n in graph.nodes if n["id"] == e["t"])
        for e in sorted(out_edges, key=lambda e: e["calls"][0]["line"])
    ]
    assert ordered_targets == ["zeta", "alpha", "beta"]

    out1 = tmp_path / "h1"
    out2 = tmp_path / "h2"
    render.main(["--root", str(tmp_path), "--name", "spine", "--out-dir", str(out1)])
    render.main(["--root", str(tmp_path), "--name", "spine", "--out-dir", str(out2)])
    html1 = (out1 / "spine.html").read_text(encoding="utf-8")
    html2 = (out2 / "spine.html").read_text(encoding="utf-8")
    assert html1 == html2
    for marker in ("groupPhases", "phase-block", "phase-details", "expandAndSortCallsites"):
        assert marker in html1


def test_nested_closure_scope_and_nested_steps_standalone(tmp_path: pathlib.Path) -> None:
    """Nested closures record `CallSite.scope` and emit depth-1 nested steps under parent calls."""
    _write(
        tmp_path,
        "src/dispatch.py",
        """
        from concurrent.futures import ThreadPoolExecutor

        def run_batch(items, handler):
            return [handler(x) for x in items]

        def run_pool(items, handler):
            with ThreadPoolExecutor(max_workers=2) as pool:
                return list(pool.map(handler, items))
        """,
    )
    _write(
        tmp_path,
        "src/leaf.py",
        """
        def check_item(item):
            return bool(item)

        def transform_item(item, cfg):
            return (item, cfg)
        """,
    )
    _write(
        tmp_path,
        "src/job.py",
        """
        from functools import partial
        from src.dispatch import run_batch, run_pool
        from src.leaf import check_item, transform_item

        def build_cfg():
            return {"mode": "fast"}

        def prepare_items():
            return [1, 2, 3]

        def execute():
            cfg = build_cfg()
            items = prepare_items()

            def _handle_one(item, cfg_arg):
                def _inner_probe(x):
                    return check_item(x)

                ok = _inner_probe(item)
                return transform_item(ok, cfg_arg)

            def _self_ref():
                check_item(1)
                return run_batch([], handler=_self_ref)

            a = run_batch(items, handler=partial(_handle_one, cfg_arg=cfg))
            b = run_pool(a, _self_ref)
            return b

        if __name__ == "__main__":
            execute()
        """,
    )

    graph = model.build(["src"], root=str(tmp_path))
    by_name = {n["name"]: n for n in graph.nodes}
    exec_id = by_name["execute"]["id"]
    check_id = by_name["check_item"]["id"]
    tr_id = by_name["transform_item"]["id"]

    check_edge = next(e for e in graph.edges if e["f"] == exec_id and e["t"] == check_id)
    assert sorted(c["scope"] for c in check_edge["calls"]) == ["_handle_one._inner_probe", "_self_ref"]
    tr_edge = next(e for e in graph.edges if e["f"] == exec_id and e["t"] == tr_id)
    assert tr_edge["calls"][0]["scope"] == "_handle_one"

    flow = next(f for f in graph.step_flows if f["file"] == "src/job.py")
    assert flow["delegatedTo"] == "execute"
    steps = flow["steps"]

    parent_batch = next(s for s in steps if s["calleeName"] == "run_batch" and not s["nestedInStepId"])
    parent_pool = next(s for s in steps if s["calleeName"] == "run_pool" and not s["nestedInStepId"])

    nested_batch = [s for s in steps if s["nestedInStepId"] == parent_batch["id"]]
    assert [s["calleeName"] for s in nested_batch] == ["transform_item"]
    assert nested_batch[0]["viaScope"] == "_handle_one"
    assert nested_batch[0]["phaseId"] == parent_batch["phaseId"]
    assert nested_batch[0]["phaseAnchorStepId"] == parent_batch["phaseAnchorStepId"]
    assert nested_batch[0]["callerNodeId"] == exec_id
    # `item` was shadowed by `_handle_one`'s parameter; `cfg` is captured, `transform_item` uses `cfg_arg`.
    assert nested_batch[0]["directDeps"] == []

    nested_pool = [s for s in steps if s["nestedInStepId"] == parent_pool["id"]]
    assert [s["calleeName"] for s in nested_pool] == ["check_item", "run_batch"]
    assert all(s["viaScope"] == "_self_ref" for s in nested_pool)
    assert all(s["phaseId"] == parent_pool["phaseId"] for s in nested_pool)


def test_nested_closure_steps_in_dag_delegated_script(tmp_path: pathlib.Path) -> None:
    """Delegated script closures emit nested steps inside DAG stages without corrupting DAG boundaries."""
    _write(
        tmp_path,
        "src/common/runner.py",
        """
        def map_records(records, fn):
            return [fn(r) for r in records]
        """,
    )
    _write(
        tmp_path,
        "src/common/leaf_ops.py",
        """
        def score_record(rec):
            return rec
        """,
    )
    _write(
        tmp_path,
        "src/jobs/stage_worker.py",
        """
        from src.common.runner import map_records
        from src.common.leaf_ops import score_record

        def main():
            recs = [1, 2]

            def _per_record(rec):
                return score_record(rec)

            return map_records(recs, worker_cb=_per_record)

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "dags/pipeline_dag.py",
        """
        from airflow.decorators import dag, task

        class RunScriptOp:
            def __init__(self, task_id, script_path):
                self.task_id = task_id

        @dag(dag_id="demo_nested_dag")
        def build_dag():
            @task
            def tail_check():
                return True

            step_a = RunScriptOp(task_id="worker_stage", script_path="src/jobs/stage_worker.py")
            step_b = tail_check()
            step_a >> step_b
        """,
    )

    graph = model.build(root=str(tmp_path))
    assert len(graph.step_flows) == 1
    flow = graph.step_flows[0]
    steps = flow["steps"]

    parent = next(s for s in steps if s["calleeName"] == "map_records")
    nested = [s for s in steps if s.get("nestedInStepId") == parent["id"]]
    assert [s["calleeName"] for s in nested] == ["score_record"]
    assert nested[0]["viaScope"] == "_per_record"
    assert nested[0]["phaseId"] == parent["phaseId"]
    assert nested[0]["sourceFileId"] == parent["sourceFileId"]
    assert nested[0]["callerNodeId"] == parent["callerNodeId"]

    tail = next(s for s in steps if "tail_check" in s["calleeName"])
    tail_dep_ids = {d["stepId"] for d in tail["directDeps"]}
    assert parent["id"] in tail_dep_ids
    assert nested[0]["id"] not in tail_dep_ids


def test_html_callsite_chips_context_badges_and_nested_steps(tmp_path: pathlib.Path) -> None:
    """Rendered HTML includes per-callsite chips, context highlighting, step badges, and nested steps."""
    _write(
        tmp_path,
        "src/shared.py",
        """
        def check_code(code):
            return bool(code)
        """,
    )
    _write(
        tmp_path,
        "src/wrapper.py",
        """
        def run_items(items, cb):
            return [cb(i) for i in items]
        """,
    )
    _write(
        tmp_path,
        "src/alpha/entry.py",
        """
        from src.shared import check_code
        from src.wrapper import run_items

        def main():
            check_code("a1")

            def _cb(x):
                return check_code(x)

            run_items(["a2"], fn=_cb)
            check_code("a3")

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "src/beta/entry.py",
        """
        from src.shared import check_code

        def main():
            check_code("b1")

        if __name__ == "__main__":
            main()
        """,
    )

    out1 = tmp_path / "o1"
    out2 = tmp_path / "o2"
    render.main(["--root", str(tmp_path), "--name", "ui_check", "--out-dir", str(out1)])
    render.main(["--root", str(tmp_path), "--name", "ui_check", "--out-dir", str(out2)])

    html1 = (out1 / "ui_check.html").read_text(encoding="utf-8")
    html2 = (out2 / "ui_check.html").read_text(encoding="utf-8")
    assert html1 == html2

    tpl = (SCRIPTS_DIR / "graph-template.html").read_text(encoding="utf-8")
    for marker in (
        "expandAndSortCallsites",
        "findStepHit",
        "buildStepNavCtx",
        "makeContextBanner",
        "makeCallsiteChip",
        "makeNestedStepsWrap",
        "ctx-banner",
        "ctx-active",
        "step-badge",
        "chip-loc",
        "chip-scope",
        "step-nested-wrap",
    ):
        assert marker in tpl

    _assert_safe_offline_html(html1, tpl)
    assert "makeNestedTree" not in tpl
    assert "times total" not in tpl

    data = _extract_payload(html1)
    shared_node = next(n for n in data["nodes"] if n["name"] == "check_code")
    inc_edges = [e for e in data["edges"] if e["t"] == shared_node["id"] and e["kind"] == "call"]
    all_calls = [c for e in inc_edges for c in e["calls"]]
    assert len(all_calls) == 4
    assert any(c.get("scope") == "_cb" for c in all_calls)

    alpha_flow = next(f for f in data["stepFlows"] if f["file"] == "src/alpha/entry.py")
    nested_steps = [s for s in alpha_flow["steps"] if s.get("nestedInStepId")]
    assert len(nested_steps) == 1
    assert nested_steps[0]["calleeName"] == "check_code"
    assert nested_steps[0]["viaScope"] == "_cb"
    assert nested_steps[0]["sourceFileId"]
    assert nested_steps[0]["callerNodeId"]


def test_notebook_single_stage_breadcrumbs_and_zero_step_flow(tmp_path: pathlib.Path) -> None:
    """Notebooks emit a single filename stage; headings stay per-step breadcrumbs without empty/defs stages."""
    _write(
        tmp_path,
        "src/ops.py",
        """
        def fetch_data():
            return [1, 2, 3]

        def compute_score(xs):
            return sum(xs)

        def save_report(val):
            return str(val)
        """,
    )
    _write(
        tmp_path,
        "notebooks/py/01_explore.py",
        """
        # %% [markdown]
        # # 1. Setup & Fetch

        # %%
        from src.ops import compute_score, fetch_data, save_report
        raw = fetch_data()

        # %% [markdown]
        # # 2. Local Helpers

        # %%
        def _normalize(xs):
            return xs

        # %% [markdown]
        # # 3. Quick Inspect

        # %%
        print(len(raw))

        # %% [markdown]
        # # 4) Score

        # %%
        total = compute_score(raw)

        # %% [markdown]
        # # 1.2. Deep Dive

        # %%
        checked = compute_score(raw)

        # %% [markdown]
        # # 6. Save

        # %%
        out = save_report(checked)
        """,
    )
    _write(
        tmp_path,
        "notebooks/py/02_pure_eda.py",
        """
        # %% [markdown]
        # # 1. Intro

        # %%
        x = 1

        # %% [markdown]
        # # 2. Defs Only

        # %%
        def unused_local():
            return 1

        # %% [markdown]
        # # 3. Wrap-up

        # %%
        print(x)
        """,
    )
    _write(
        tmp_path,
        "notebooks/py/03_no_headings.py",
        """
        # %%
        from src.ops import fetch_data
        raw = fetch_data()
        """,
    )

    graph = model.build(root=str(tmp_path))
    flows = {f["name"]: f for f in graph.step_flows}

    exp = flows["01_explore.py"]
    assert exp["stageKind"] == "stages"
    assert exp["stages"] == [
        {"title": "01_explore.py", "stepCount": 4, "stepIds": ["S1", "S2", "S3", "S4"]}
    ]
    assert [s["phaseTitle"] for s in exp["steps"]] == ["01_explore.py"] * 4
    assert [s["section"] for s in exp["steps"]] == [
        "1. Setup & Fetch",
        "4) Score",
        "1.2. Deep Dive",
        "6. Save",
    ]
    assert [s["sectionDisplay"] for s in exp["steps"]] == [
        "Setup & Fetch",
        "Score",
        "1.2. Deep Dive",
        "Save",
    ]

    eda = flows["02_pure_eda.py"]
    assert eda["stageKind"] == "stages"
    assert eda["steps"] == []
    assert eda["stages"] == [{"title": "02_pure_eda.py", "stepCount": 0, "stepIds": []}]

    nh = flows["03_no_headings.py"]
    assert nh["stageKind"] == "stages"
    assert nh["stages"] == [{"title": "03_no_headings.py", "stepCount": 1, "stepIds": ["S1"]}]
    assert nh["steps"][0]["section"] == ""
    assert nh["steps"][0]["sectionDisplay"] == ""


def test_html_ordered_module_calls_pinned_map_and_wide_menus(tmp_path: pathlib.Path) -> None:
    """Rendered HTML includes ordered Calls list, click-pinned Project Map, wide menus, and notebook stage markers."""
    _write(
        tmp_path,
        "src/steps.py",
        """
        def prepare_input(val):
            return val

        def validate_item(val):
            return bool(val)

        def finalize_output(flag):
            return flag
        """,
    )
    _write(
        tmp_path,
        "src/orchestrator.py",
        """
        from src.steps import finalize_output, prepare_input, validate_item

        def process_very_long_pipeline_function_name(seed):
            def _inner_validator(v):
                return validate_item(v)

            prepped = prepare_input(seed)
            ok = _inner_validator(prepped)
            return finalize_output(ok)

        if __name__ == "__main__":
            process_very_long_pipeline_function_name("x")
        """,
    )
    _write(
        tmp_path,
        "notebooks/py/01_notes_and_code.py",
        """
        # %% [markdown]
        # # Intro Notes

        # %%
        flag = True

        # %% [markdown]
        # # Execute Helper

        # %%
        from src.steps import finalize_output
        finalize_output(flag)
        """,
    )

    out1 = tmp_path / "r1"
    out2 = tmp_path / "r2"
    render.main(["--root", str(tmp_path), "--name", "ux_v2", "--out-dir", str(out1)])
    render.main(["--root", str(tmp_path), "--name", "ux_v2", "--out-dir", str(out2)])

    html1 = (out1 / "ux_v2.html").read_text(encoding="utf-8")
    html2 = (out2 / "ux_v2.html").read_text(encoding="utf-8")
    assert html1 == html2

    tpl = (SCRIPTS_DIR / "graph-template.html").read_text(encoding="utf-8")
    assert tpl.count("%%GRAPH_DATA%%") == 1
    for marker in (
        "makeFnCallsSection",
        "makeFnCallRow",
        "fn-call-list",
        "fn-call-row",
        "applyBoxHighlight",
        "clearOverviewPin",
        "ov-hc-actions",
        "col-resizer",
        "bindColResizer",
        "stage-empty",
        "flowUsesStageSubnav",
        "describeStageSteps",
        "describeStepGroup",
        "stepBreadcrumb",
        "step-crumb",
        "stage-desc",
        "sub-item-desc",
    ):
        assert marker in tpl

    data = _extract_payload(html1)
    nb_flow = next(f for f in data["stepFlows"] if f["name"] == "01_notes_and_code.py")
    assert nb_flow["stageKind"] == "stages"
    assert nb_flow["stages"] == [
        {"title": "01_notes_and_code.py", "stepCount": 1, "stepIds": ["S1"]}
    ]
    assert nb_flow["steps"][0]["sectionDisplay"] == "Execute Helper"

    _assert_safe_offline_html(html1, tpl)
    assert "makeNestedTree" not in tpl
    assert "times total" not in tpl


def test_dag_multi_file_stage_emits_all_file_ids_and_depth_one_unwrap(
    tmp_path: pathlib.Path,
) -> None:
    """Multi-file DAG TaskGroup stage emits all absorbed fileIds[] and keeps main() unwrap depth=1."""
    _write(
        tmp_path,
        "src/step_a/leaf.py",
        """
        def leaf_op():
            return 1
        """,
    )
    _write(
        tmp_path,
        "src/step_a/main.py",
        """
        from src.step_a.leaf import leaf_op

        def run_inner():
            return leaf_op()

        def main():
            return run_inner()

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "src/step_b/main.py",
        """
        def finish():
            return "ok"

        def main():
            return finish()

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "dags/multi_dag.py",
        """
        from airflow import DAG
        from airflow.operators.bash import BashOperator
        from airflow.utils.task_group import TaskGroup

        with DAG(dag_id="multi_file_dag") as dag:
            with TaskGroup("multi_step") as tg:
                a = BashOperator(task_id="a", bash_command="python src/step_a/main.py")
                b = BashOperator(task_id="b", bash_command="python src/step_b/main.py")
                a >> b
        """,
    )

    graph = model.build(["dags", "src"], root=str(tmp_path))
    assert len(graph.step_flows) == 1
    flow = graph.step_flows[0]
    assert len(flow["stages"]) == 1
    stage = flow["stages"][0]
    file_id_by_path = {f["path"]: f["id"] for f in graph.files}
    assert stage["title"] == "multi_step"
    assert "fileId" not in stage
    assert stage["fileIds"] == [
        file_id_by_path["src/step_a/main.py"],
        file_id_by_path["src/step_b/main.py"],
    ]

    tiers = {f["path"]: f["tier"] for f in graph.files}
    assert tiers["src/step_a/main.py"] == 1
    assert tiers["src/step_b/main.py"] == 1

    callees = [s["calleeName"] for s in flow["steps"]]
    assert "run_inner" in callees
    assert "finish" in callees
    assert "leaf_op" not in callees


def test_same_file_phase_collapse_depth_two_modules_and_cross_module_phases(
    tmp_path: pathlib.Path,
) -> None:
    """Same-file unsectioned entrypoints collapse to 1 phase; depth>=2 stays in Modules; cross-module keeps anchored phases."""
    _write(
        tmp_path,
        "src/deep_lib.py",
        """
        def deep_leaf(x: int) -> int:
            return x + 1

        def deep_transform(x: int) -> int:
            return deep_leaf(x) * 2
        """,
    )
    _write(
        tmp_path,
        "src/service.py",
        """
        def fetch_remote():
            return [1, 2]

        def publish_remote(val):
            return len(val)
        """,
    )
    _write(
        tmp_path,
        "src/same_file_delegated.py",
        """
        from src.deep_lib import deep_transform

        def helper_a():
            return deep_transform(1)

        def helper_b(v):
            return v + 1

        def run_pipeline():
            a = helper_a()
            return helper_b(a)

        if __name__ == "__main__":
            run_pipeline()
        """,
    )
    _write(
        tmp_path,
        "src/same_file_cli.py",
        """
        def prep_one():
            return "a"

        def prep_two(x):
            return x + "b"

        @app.command()
        def run_local_cli():
            x = prep_one()
            return prep_two(x)
        """,
    )
    _write(
        tmp_path,
        "src/cross_module_job.py",
        """
        from src.service import fetch_remote, publish_remote

        def _local_side():
            return "side"

        def _local_prep(x):
            return list(x)

        def main():
            raw = fetch_remote()
            _local_side()
            prepped = _local_prep(raw)
            return publish_remote(prepped)

        if __name__ == "__main__":
            main()
        """,
    )

    graph = model.build(["src"], root=str(tmp_path))
    flows = {f["name"]: f for f in graph.step_flows}

    deleg_flow = flows["same_file_delegated.__main__"]
    assert deleg_flow["delegatedTo"] == "run_pipeline"
    assert deleg_flow["stageKind"] == "phases"
    assert deleg_flow["stages"] == [
        {"title": "run_pipeline", "stepCount": 2, "stepIds": ["S1", "S2"]}
    ]
    assert [s["calleeName"] for s in deleg_flow["steps"]] == ["helper_a", "helper_b"]
    assert all(
        s["phaseTitle"] == "run_pipeline" and s["phaseAnchorStepId"] is None
        for s in deleg_flow["steps"]
    )

    cli_flow = flows["run_local_cli"]
    assert cli_flow["stageKind"] == "phases"
    assert cli_flow["stages"] == [
        {"title": "run_local_cli", "stepCount": 2, "stepIds": ["S1", "S2"]}
    ]
    assert [s["calleeName"] for s in cli_flow["steps"]] == ["prep_one", "prep_two"]
    assert all(
        s["phaseTitle"] == "run_local_cli" and s["phaseAnchorStepId"] is None
        for s in cli_flow["steps"]
    )

    # Depth >= 2 functions stay out of StepFlow steps and remain indexed in Modules + edges
    assert "deep_transform" not in {s["calleeName"] for s in deleg_flow["steps"]}
    assert "deep_leaf" not in {s["calleeName"] for s in deleg_flow["steps"]}
    by_name = {n["name"]: n for n in graph.nodes}
    assert "deep_transform" in by_name
    assert "deep_leaf" in by_name
    edge_pairs = {
        (e["f"], e["t"]) for e in graph.edges if e["kind"] == "call"
    }
    assert (by_name["helper_a"]["id"], by_name["deep_transform"]["id"]) in edge_pairs
    assert (by_name["deep_transform"]["id"], by_name["deep_leaf"]["id"]) in edge_pairs

    # Cross-module unsectioned entrypoint keeps anchored phases without reordering steps
    cross_flow = flows["cross_module_job.__main__"]
    assert cross_flow["stageKind"] == "phases"
    assert [st["title"] for st in cross_flow["stages"]] == [
        "fetch_remote",
        "_local_side",
        "publish_remote",
    ]
    assert [st["stepCount"] for st in cross_flow["stages"]] == [1, 1, 2]
    assert [s["calleeName"] for s in cross_flow["steps"]] == [
        "fetch_remote",
        "_local_side",
        "_local_prep",
        "publish_remote",
    ]
    by_callee = {s["calleeName"]: s for s in cross_flow["steps"]}
    assert by_callee["_local_prep"]["phaseId"] == by_callee["publish_remote"]["phaseId"]
    assert (
        by_callee["_local_prep"]["phaseAnchorStepId"]
        == by_callee["publish_remote"]["id"]
    )

    # Modules & execOrder contract unchanged: entrypoints have execOrder == 0, called modules > 0
    by_file = {f["path"]: f for f in graph.files}
    for ep_path in (
        "src/same_file_delegated.py",
        "src/same_file_cli.py",
        "src/cross_module_job.py",
    ):
        assert by_file[ep_path]["isEntrypointFile"] is True
        assert by_file[ep_path]["hasDefinitions"] is True
        assert by_file[ep_path]["execOrder"] == 0
    for mod_path in ("src/service.py", "src/deep_lib.py"):
        assert by_file[mod_path]["isEntrypointFile"] is False
        assert by_file[mod_path]["hasDefinitions"] is True
    assert {by_file["src/service.py"]["execOrder"], by_file["src/deep_lib.py"]["execOrder"]} == {
        1,
        2,
    }

    # HTML + Mermaid determinism, offline/XSS checks, and template markers
    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
    render.main(["--root", str(tmp_path), "--name", "phase_check", "--out-dir", str(out1)])
    render.main(["--root", str(tmp_path), "--name", "phase_check", "--out-dir", str(out2)])
    html1 = (out1 / "phase_check.html").read_text(encoding="utf-8")
    html2 = (out2 / "phase_check.html").read_text(encoding="utf-8")
    mmd1 = (out1 / "phase_check.mmd").read_text(encoding="utf-8")
    mmd2 = (out2 / "phase_check.mmd").read_text(encoding="utf-8")
    assert html1 == html2
    assert mmd1 == mmd2

    tpl = (SCRIPTS_DIR / "graph-template.html").read_text(encoding="utf-8")
    assert tpl.count("%%GRAPH_DATA%%") == 1
    for marker in (
        "calledModuleFiles",
        "Defined in this file (",
        "in flow · step #",
        "not called directly",
        "appendDefinedInFileSection",
        'ph.anchorStepId || (showTitle && ph.title)',
    ):
        assert marker in tpl
    for removed in (
        "entrypointModuleFiles",
        "Entrypoint files",
        "nav-subgroup",
        "nav-sub-lbl",
    ):
        assert removed not in tpl
    _assert_safe_offline_html(html1, tpl)


def test_notebook_and_dag_non_regression_with_same_file_helpers(
    tmp_path: pathlib.Path,
) -> None:
    """Notebooks and Airflow DAGs keep their exact stage/task behavior with same-file helpers."""
    _write(
        tmp_path,
        "notebooks/py/01_local_only.py",
        """
        # %% [markdown]
        # # 1. Prep

        # %%
        def nb_prep():
            return [1, 2]

        def nb_finish(xs):
            return sum(xs)

        data = nb_prep()

        # %% [markdown]
        # # 2. Run

        # %%
        result = nb_finish(data)
        """,
    )
    _write(
        tmp_path,
        "src/local_step/inner.py",
        """
        def inner_op(x):
            return x * 10
        """,
    )
    _write(
        tmp_path,
        "src/local_step/main.py",
        """
        from src.local_step.inner import inner_op

        def local_a():
            return inner_op(2)

        def local_b(v):
            return v + 1

        def main():
            a = local_a()
            return local_b(a)

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "src/remote_step/svc.py",
        """
        def run_svc():
            return "done"
        """,
    )
    _write(
        tmp_path,
        "src/remote_step/main.py",
        """
        from src.remote_step.svc import run_svc

        def main():
            return run_svc()

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "dags/mix_dag.py",
        """
        from airflow import DAG
        from airflow.operators.bash import BashOperator

        with DAG(dag_id="mix_dag") as dag:
            task_local = BashOperator(
                task_id="task_local",
                bash_command="python src/local_step/main.py",
            )
            task_remote = BashOperator(
                task_id="task_remote",
                bash_command="python src/remote_step/main.py",
            )
            task_local >> task_remote
        """,
    )

    graph = model.build(root=str(tmp_path))
    flows = {f["name"]: f for f in graph.step_flows}

    nb_flow = flows["01_local_only.py"]
    assert nb_flow["stageKind"] == "stages"
    assert nb_flow["stages"] == [
        {"title": "01_local_only.py", "stepCount": 2, "stepIds": ["S1", "S2"]}
    ]
    assert [s["calleeName"] for s in nb_flow["steps"]] == ["nb_prep", "nb_finish"]
    assert [s["sectionDisplay"] for s in nb_flow["steps"]] == ["Prep", "Run"]

    dag_flow = flows["mix_dag"]
    assert dag_flow["stageKind"] == "tasks"
    assert [st["title"] for st in dag_flow["stages"]] == ["task_local", "task_remote"]
    by_file = {f["path"]: f for f in graph.files}
    assert dag_flow["stages"][0]["fileIds"] == [by_file["src/local_step/main.py"]["id"]]
    assert dag_flow["stages"][1]["fileIds"] == [by_file["src/remote_step/main.py"]["id"]]

    dag_callees = [s["calleeName"] for s in dag_flow["steps"]]
    assert dag_callees == ["local_a", "local_b", "run_svc"]
    assert "inner_op" not in dag_callees
    assert any(n["name"] == "inner_op" for n in graph.nodes)

    assert by_file["notebooks/py/01_local_only.py"]["isEntrypointFile"] is True
    assert by_file["notebooks/py/01_local_only.py"]["hasDefinitions"] is True
    assert by_file["notebooks/py/01_local_only.py"]["execOrder"] == 0
    assert by_file["dags/mix_dag.py"]["isEntrypointFile"] is True
    assert by_file["dags/mix_dag.py"]["execOrder"] == 0
    assert by_file["src/local_step/main.py"]["isEntrypointFile"] is False
    assert by_file["src/local_step/main.py"]["execOrder"] > 0
    assert by_file["src/remote_step/main.py"]["isEntrypointFile"] is False
    assert by_file["src/remote_step/main.py"]["execOrder"] > 0


def test_p0_value_references_not_marked_unused(tmp_path: pathlib.Path) -> None:
    """Functions used as .transform(fn), type=fn, UDF, decorator, default, or alias are not unused."""
    _write(tmp_path, "src/__init__.py", "")
    _write(
        tmp_path,
        "src/refs.py",
        """
        import argparse

        def clean_df(df):
            return df

        def parse_dt(raw: str) -> str:
            return raw

        def score_fn(x):
            return x

        def default_norm(v):
            return v

        def alias_fn(v):
            return v

        def register_hook(fn):
            return fn

        @register_hook
        def decorated_worker(fn=default_norm):
            return fn

        def dead_fn():
            return 0
        """,
    )
    _write(
        tmp_path,
        "src/app.py",
        """
        import argparse
        from src.refs import alias_fn, clean_df, decorated_worker, parse_dt, score_fn

        def build_udf(spark, df):
            fn_alias = alias_fn
            udf_col = F.udf(score_fn)
            parser = argparse.ArgumentParser()
            parser.add_argument("--dt", type=parse_dt)
            decorated_worker()
            return df.transform(clean_df)

        if __name__ == "__main__":
            build_udf(None, None)
        """,
    )

    graph = model.build(root=str(tmp_path))
    by_name = {n["name"]: n for n in graph.nodes if n["kind"] == "function"}
    unused_ids = set(graph.derived["unused"])

    for used_name in ("clean_df", "parse_dt", "score_fn", "default_norm", "alias_fn", "register_hook", "decorated_worker"):
        assert by_name[used_name]["id"] not in unused_ids
        assert by_name[used_name]["isUnused"] is False
    assert by_name["dead_fn"]["id"] in unused_ids
    assert by_name["dead_fn"]["isUnused"] is True


def test_p0_callback_callsite_resolution_and_parallel_wrapper_propagation(
    tmp_path: pathlib.Path,
) -> None:
    """Resolved callback args create wrapper->target edges and propagate ThreadPoolExecutor parallelism."""
    _write(tmp_path, "src/__init__.py", "")
    _write(
        tmp_path,
        "src/parallel_util.py",
        """
        from concurrent.futures import ThreadPoolExecutor

        def run_parallel(items, worker_fn, write_batch=None, on_final_response=None, entity_label=None):
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(worker_fn, items))
            if write_batch:
                write_batch(results)
            if on_final_response:
                on_final_response(results)
            if entity_label:
                labels = [entity_label(r) for r in results]
                return labels
            return results

        def dyn_wrapper(x, dyn_cb):
            return dyn_cb(x)
        """,
    )
    _write(
        tmp_path,
        "src/worker.py",
        """
        from src.parallel_util import dyn_wrapper, run_parallel

        def call_llm(item):
            return item

        def persist_rows(rows):
            return len(rows)

        def log_done(rows):
            return rows

        def fmt_label(r):
            return str(r)

        def get_dynamic():
            return call_llm

        def run_job(items):
            def _work(x):
                return call_llm(x)

            out = run_parallel(
                items,
                worker_fn=_work,
                write_batch=persist_rows,
                on_final_response=log_done,
                entity_label=lambda r: fmt_label(r),
            )
            dyn_wrapper(items[0], get_dynamic()())
            return out

        if __name__ == "__main__":
            run_job(["a", "b"])
        """,
    )

    graph = model.build(root=str(tmp_path))
    by_name = {n["name"]: n for n in graph.nodes if n["kind"] == "function"}
    edges = {(e["f"], e["t"]): e for e in graph.edges if e["kind"] == "call"}

    w_id = by_name["run_parallel"]["id"]
    job_id = by_name["run_job"]["id"]
    llm_id = by_name["call_llm"]["id"]
    pers_id = by_name["persist_rows"]["id"]
    log_id = by_name["log_done"]["id"]
    fmt_id = by_name["fmt_label"]["id"]

    for target_id in (llm_id, pers_id, log_id, fmt_id):
        assert (w_id, target_id) in edges

    assert edges[(w_id, llm_id)]["parallel"] is True
    assert edges[(job_id, w_id)]["parallel"] is True
    assert graph.nodes and by_name["run_parallel"]["isParallel"] is True
    assert by_name["run_job"]["isParallel"] is True
    assert by_name["call_llm"]["isParallel"] is True
    assert model.to_payload(graph)["meta"]["parallelCalls"] > 0

    mmd = model.to_mermaid(graph)
    assert "⚡" in mmd

    unres_reasons = [u["reason"] for u in graph.unresolved]
    assert "callback parameter 'dyn_cb'" in unres_reasons
    assert all("worker_fn" not in r and "write_batch" not in r for r in unres_reasons)


def test_p0_class_constants_dataset_artifacts_and_producer_consumer_edges(
    tmp_path: pathlib.Path,
) -> None:
    """Config.* literal attributes resolve to dataset artifacts, populate reads/writes, and connect stages."""
    _write(tmp_path, "src/__init__.py", "")
    _write(
        tmp_path,
        "src/config.py",
        """
        class Config:
            ZONE = "silver"
            NS = "sales"
            TABLE_ORDERS = "orders"
            PART_COLS = ["dt"]
        """,
    )
    _write(
        tmp_path,
        "src/io_helper.py",
        """
        def read_table(zone, namespace, dataset):
            return []

        def write_table(df, zone, namespace, dataset, mode="append", partition_by=None):
            return None
        """,
    )
    _write(
        tmp_path,
        "src/extract/main.py",
        """
        from src.config import Config
        from src.io_helper import write_table

        def main():
            df = ["row1"]
            write_table(
                df,
                zone=Config.ZONE,
                namespace=Config.NS,
                dataset=Config.TABLE_ORDERS,
                mode="overwrite",
                partition_by=Config.PART_COLS,
            )

        if __name__ == "__main__":
            main()
        """,
    )
    _write(
        tmp_path,
        "src/train/main.py",
        """
        from src.config import Config
        from src.io_helper import read_table

        def main(dynamic_name):
            data = read_table(zone=Config.ZONE, namespace=Config.NS, dataset=Config.TABLE_ORDERS)
            extra = read_table(zone=Config.ZONE, namespace=Config.NS, dataset=dynamic_name)
            return data or extra

        if __name__ == "__main__":
            main("x")
        """,
    )
    _write(
        tmp_path,
        "dags/orders_dag.py",
        """
        from airflow import DAG
        from airflow.operators.bash import BashOperator

        with DAG("orders_pipeline") as dag:
            t_ext = BashOperator(task_id="extract_orders", bash_command="python src/extract/main.py")
            t_trn = BashOperator(task_id="train_orders", bash_command="python src/train/main.py")
        """,
    )

    graph = model.build(root=str(tmp_path))
    payload = model.to_payload(graph)
    assert payload["meta"]["artifacts"] >= 1

    ds_arts = [n for n in graph.nodes if n["kind"] == "artifact" and n.get("artifactKind") == "dataset"]
    assert len(ds_arts) == 1
    art = ds_arts[0]
    assert art["file"] == "silver/sales/orders"
    assert art["zone"] == "silver"
    assert art["namespace"] == "sales"
    assert art["dataset"] == "orders"
    assert art["writeModes"] == ["overwrite"]
    assert art["partitionBy"] == ["dt"]

    dag_flow = graph.step_flows[0]
    ext_stage, trn_stage = dag_flow["stages"]
    assert "silver/sales/orders" in ext_stage["writes"]
    assert "silver/sales/orders" in trn_stage["reads"]
    assert any(se["from"] == 0 and se["to"] == 1 and "dataset:silver/sales/orders" in se["labels"] for se in dag_flow["stageEdges"])
    assert any(
        s["id"] in ext_stage["stepIds"] and "silver/sales/orders" in s.get("writes", ())
        for s in dag_flow["steps"]
    )
    assert any(
        s["id"] in trn_stage["stepIds"] and "silver/sales/orders" in s.get("reads", ())
        for s in dag_flow["steps"]
    )
    assert any("non-literal read dataset" in u["reason"] for u in graph.unresolved)


def test_p1_airflow_metadata_dummy_conditional_variables_and_runtime_deps(
    tmp_path: pathlib.Path,
) -> None:
    """Airflow operators, Dummy/conditional tasks, Variable.get keys, PIP_PACKAGES, and submodules."""
    _write(tmp_path, "src/__init__.py", "")
    _write(
        tmp_path,
        "src/extract/main.py",
        """
        from google import genai
        from google.cloud import bigquery

        def run_extract():
            return genai, bigquery

        if __name__ == "__main__":
            run_extract()
        """,
    )
    _write(
        tmp_path,
        "dags/prd_dag.py",
        """
        from airflow import DAG
        from airflow.datasets import Dataset
        from airflow.models import Variable
        from airflow.operators.empty import EmptyOperator
        from airflow.operators.dummy import DummyOperator
        from airflow.operators.python import PythonOperator
        from airflow.providers.google.cloud.operators.bigquery import BigQueryInsertJobOperator
        from airflow.providers.google.cloud.operators.dataproc import DataprocSubmitJobOperator

        ENVIRONMENT = "prd"
        cfg = Variable.get("pipeline_cfg", deserialize_json=True)
        PROJECT_ID = cfg["project_id"]
        BATCH_SIZE = cfg.get("batch_size", 100)
        API_SECRET = cfg.get("api_secret", "topsecret_val")

        def send_alert():
            return PROJECT_ID

        with DAG("enterprise_dag") as dag:
            start = EmptyOperator(task_id="start_pipeline")
            extract = DataprocSubmitJobOperator(
                task_id="extract_customer_transactions_silver_daily",
                main="src/extract/main.py",
                arguments=["--env", "prd"],
                pyfiles=["src/common.zip"],
                metadata={"PIP_PACKAGES": "google-genai==1.5.0 pandas>=2.2, <3.0", "API_TOKEN": "supersecret"},
                outlets=[Dataset("silver/sales/orders")],
            )
            bq_load = BigQueryInsertJobOperator(task_id="load_to_bigquery_mart")
            end = DummyOperator(task_id="end_pipeline")
            start >> extract >> bq_load >> end
            if ENVIRONMENT == "prd":
                notify = PythonOperator(task_id="send_prd_alert", python_callable=send_alert)
                bq_load >> notify >> end
        """,
    )

    graph = model.build(root=str(tmp_path))
    payload = model.to_payload(graph)
    raw_json = json.dumps(payload)
    assert "topsecret_val" not in raw_json
    assert "supersecret" not in raw_json

    dag_flow = graph.step_flows[0]
    stages_by_title = {st["title"]: st for st in dag_flow["stages"]}
    long_tid = "extract_customer_transactions_silver_daily"
    assert long_tid in stages_by_title
    ext_st = stages_by_title[long_tid]
    assert ext_st["taskId"] == long_tid
    assert ext_st["operator"] == "DataprocSubmitJobOperator"
    assert ext_st["operatorMeta"]["main"] == "src/extract/main.py"
    assert ext_st["operatorMeta"]["arguments"] == ["--env", "prd"]
    assert ext_st["operatorMeta"]["pyfiles"] == ["src/common.zip"]
    assert ext_st["operatorMeta"]["outlets"] == ["silver/sales/orders"]
    assert "API_TOKEN" not in ext_st["operatorMeta"]["metadata"]

    for tid in ("start_pipeline", "load_to_bigquery_mart", "send_prd_alert", "end_pipeline"):
        assert tid in stages_by_title
    assert stages_by_title["start_pipeline"]["isDummy"] is True
    assert stages_by_title["end_pipeline"]["isDummy"] is True
    alert_st = stages_by_title["send_prd_alert"]
    assert alert_st["conditional"] is True
    assert "ENVIRONMENT == 'prd'" in alert_st["condition"]

    mmd = model.to_mermaid(graph)
    for tid in ("start_pipeline", long_tid, "load_to_bigquery_mart", "send_prd_alert", "end_pipeline"):
        assert tid in mmd
    assert "-.->|\"if ENVIRONMENT == 'prd'\"|" in mmd

    var_cfgs = [c for c in graph.project_env["configs"] if c.get("variableName") == "pipeline_cfg"]
    assert len(var_cfgs) == 1
    assert var_cfgs[0]["category"] == "dag"
    kd_map = {k["name"]: k for k in var_cfgs[0]["keyDetails"]}
    assert kd_map["project_id"]["required"] is True
    assert kd_map["batch_size"]["required"] is False
    assert kd_map["batch_size"]["hasDefault"] is True
    assert kd_map["batch_size"]["default"] == "100"
    assert kd_map["api_secret"]["default"] is None

    decl_map = {d["name"].lower(): d for d in graph.project_env["declared"]}
    assert decl_map["google-genai"]["spec"] == "==1.5.0"
    assert decl_map["google-genai"]["group"] == "runtime"
    assert decl_map["google-genai"]["source"] == "dags/prd_dag.py"
    assert decl_map["pandas"]["spec"] == ">=2.2,<3.0"

    imported_names = {p["name"] for p in graph.project_env["imported"]}
    assert {"google.genai", "google.cloud.bigquery"}.issubset(imported_names)
    assert "google.cloud" not in imported_names


def test_p2_stage_order_mermaid_fidelity_and_file_purpose(tmp_path: pathlib.Path) -> None:
    """stageOrder vs moduleRank, file purpose fallbacks, and Mermaid collapsing of intra-file private helpers."""
    _write(tmp_path, "src/__init__.py", "")
    _write(
        tmp_path,
        "src/shared.py",
        """
        # Compute daily revenue features
        # Author: data team

        def calc_rev():
            return 1

        def _shared_priv():
            return 2
        """,
    )
    _write(
        tmp_path,
        "src/step_one/main.py",
        """
        from src.shared import _shared_priv, calc_rev

        def _local_priv():
            return calc_rev()

        def run():
            _local_priv()
            return _shared_priv()

        if __name__ == "__main__":
            run()
        """,
    )
    _write(
        tmp_path,
        "dags/flow.py",
        """
        from airflow import DAG
        from airflow.operators.bash import BashOperator

        with DAG("purpose_dag") as dag:
            s1 = BashOperator(task_id="compute_revenue_stage", bash_command="python src/step_one/main.py")
        """,
    )

    graph = model.build(root=str(tmp_path))
    by_file = {f["path"]: f for f in graph.files}
    step_f = by_file["src/step_one/main.py"]
    shared_f = by_file["src/shared.py"]
    dag_f = by_file["dags/flow.py"]

    assert dag_f["isEntrypointFile"] is True
    assert dag_f["stageOrder"] == 0
    assert dag_f["moduleRank"] == 0
    assert step_f["stageOrder"] == 1
    assert step_f["moduleRank"] >= 1
    assert shared_f["stageOrder"] == 0
    assert shared_f["moduleRank"] >= 1
    assert shared_f["purpose"] == "Compute daily revenue features"
    assert step_f["purpose"] == "compute_revenue_stage"

    assert any(n["name"] == "_local_priv" for n in graph.nodes)
    assert any(n["name"] == "_shared_priv" for n in graph.nodes)

    mmd = model.to_mermaid(graph)
    assert "_local_priv" not in mmd
    assert "_shared_priv" in mmd
    assert "calc_rev" in mmd
    assert "compute_revenue_stage" in mmd

    tpl = (SCRIPTS_DIR / "graph-template.html").read_text(encoding="utf-8")
    assert '"Stage #" + f.stageOrder' in tpl
    assert '"Module rank #" + f.moduleRank' in tpl
    assert '"#" + f.execOrder + " in flow"' not in tpl


def test_p3_entrypoint_defined_in_file_and_sidebar_modules(tmp_path: pathlib.Path) -> None:
    """P3 removes Entrypoint files from sidebar and renders Defined in this file once per flow page."""
    _write(tmp_path, "src/__init__.py", "")
    _write(
        tmp_path,
        "src/lib.py",
        """
        def step_helper():
            return 1
        """,
    )
    _write(
        tmp_path,
        "dags/multi.py",
        """
        from airflow import DAG
        from airflow.operators.python import PythonOperator
        from src.lib import step_helper

        def task_a():
            return step_helper()

        def task_b():
            return _dag_helper()

        def _dag_helper():
            return 2

        with DAG("multi_stage_ep") as dag:
            a = PythonOperator(task_id="stage_one", python_callable=task_a)
            b = PythonOperator(task_id="stage_two", python_callable=task_b)
            a >> b
        """,
    )

    out1 = tmp_path / "o1"
    out2 = tmp_path / "o2"
    render.main(["--root", str(tmp_path), "--name", "p3_app", "--out-dir", str(out1)])
    render.main(["--root", str(tmp_path), "--name", "p3_app", "--out-dir", str(out2)])
    html1 = (out1 / "p3_app.html").read_text(encoding="utf-8")
    html2 = (out2 / "p3_app.html").read_text(encoding="utf-8")
    mmd1 = (out1 / "p3_app.mmd").read_text(encoding="utf-8")
    mmd2 = (out2 / "p3_app.mmd").read_text(encoding="utf-8")
    assert html1 == html2
    assert mmd1 == mmd2

    tpl = (SCRIPTS_DIR / "graph-template.html").read_text(encoding="utf-8")
    assert tpl.count("%%GRAPH_DATA%%") == 1
    for gone in ("Entrypoint files", "entrypointModuleFiles", "nav-subgroup", "nav-sub-lbl"):
        assert gone not in tpl
    for present in (
        "Defined in this file (",
        "in flow · step #",
        "not called directly",
        "appendDefinedInFileSection",
    ):
        assert present in tpl
    stage_sec_body = tpl.split("function renderStageSections(", 1)[1].split("function renderFlowPage(", 1)[0]
    assert "appendDefinedInFileSection" not in stage_sec_body
    _assert_safe_offline_html(html1, tpl)


def test_astparse_while_encoding_and_pep701_fstrings(tmp_path: pathlib.Path) -> None:
    """Airflow while loops, bad indentation/encoding, and multiline f-strings parse safely."""
    _write(
        tmp_path,
        "dags/while_dag.py",
        """
        from airflow import DAG
        from airflow.operators.python import PythonOperator

        def run_step():
            return 1

        with DAG("while_dag") as dag:
            flag = True
            while flag:
                t1 = PythonOperator(task_id="loop_step", python_callable=run_step)
                flag = False
        """,
    )
    _write(tmp_path, "src/bad_indent.py", "def broken():\nreturn 1\n")
    raw_bin = tmp_path / "src/non_utf8.py"
    raw_bin.write_bytes(b"x = '\xff\xfe'\n")
    _write(
        tmp_path,
        "src/fstring_cells.py",
        '''
        def render_sql():
            q = f"""
        # %% not a cell
        SELECT {1 + 1}
        """
            return q
        ''',
    )

    graph = model.build([], root=str(tmp_path))
    by_path = {f["path"]: f for f in graph.files}
    assert any("bad_indent.py" in pe["file"] for pe in graph.parse_errors)
    assert by_path["src/fstring_cells.py"]["isNotebook"] is False
    assert any(fl["name"] == "while_dag" for fl in graph.step_flows)


def test_secret_redaction_nested_defaults_and_filenames(tmp_path: pathlib.Path) -> None:
    """Secrets in defaults, nested args, Variable defaults, and secret filenames never leak."""
    _write(
        tmp_path,
        "dags/secret_dag.py",
        """
        from airflow import DAG
        from airflow.models import Variable
        from airflow.operators.python import PythonOperator

        def connect(cfg, token=None):
            return cfg

        def run(api_key: str = "sk-default-secret"):
            sec = Variable.get("SECRET_API_CFG", default_var='{"api_key": "v-secret-99"}')
            return connect({"password": "nested-secret", "ok": "safe_val"}, token="tok-secret")
        """,
    )
    _write(tmp_path, "config/api_key.json", '{"key": "file-secret"}\n')
    _write(tmp_path, "config/passwd.cfg", '[auth]\npass = file-secret\n')

    payload = model.to_payload(model.build([], root=str(tmp_path)))
    dumped = json.dumps(payload)
    for leaked in ("sk-default-secret", "v-secret-99", "nested-secret", "tok-secret", "file-secret"):
        assert leaked not in dumped
    assert "***" in dumped
    cfg_paths = {c["path"] for c in payload["projectEnv"]["configs"]}
    assert "config/api_key.json" not in cfg_paths
    assert "config/passwd.cfg" not in cfg_paths
    var_cfg = next(
        c for c in payload["projectEnv"]["configs"] if c["path"] == "Variable:SECRET_API_CFG"
    )
    secret_kd = next(k for k in var_cfg["keyDetails"] if k["name"] == "SECRET_API_CFG")
    assert secret_kd["required"] is False
    assert secret_kd["default"] is None
    assert secret_kd["hasDefault"] is True


def test_tarjan_scc_and_read_write_non_cycle(tmp_path: pathlib.Path) -> None:
    """Read/write artifact edges never form call cycles; downstream acyclic nodes stay acyclic."""
    _write(
        tmp_path,
        "src/cycles.py",
        """
        import pandas as pd

        def refresh():
            df = pd.read_csv("data/state.csv")
            df.to_csv("data/state.csv")

        def cycle_a():
            return cycle_b()

        def cycle_b():
            return cycle_a()

        def acyclic_caller():
            refresh()
            return cycle_a()
        """,
    )
    payload = model.to_payload(model.build([], root=str(tmp_path)))
    by_name = {n["name"]: n["id"] for n in payload["nodes"]}
    cyclic = set(payload["derived"]["cyclic"])
    assert by_name["cycle_a"] in cyclic
    assert by_name["cycle_b"] in cyclic
    assert by_name["refresh"] not in cyclic
    assert by_name["acyclic_caller"] not in cyclic


def test_alias_collision_internal_roots_and_duplicate_mains(tmp_path: pathlib.Path) -> None:
    """Nested modules never shadow stdlib/third-party names; colliding mains get unique titles."""
    _write(tmp_path, "src/app/yaml.py", "def parse():\n    return {}\n")
    _write(tmp_path, "src/app/other.py", "def noop():\n    return 1\n")
    _write(
        tmp_path,
        "src/jobs/a/main.py",
        """
        import yaml
        from app.other import noop

        yaml.safe_load("{}")
        noop()
        """,
    )
    _write(tmp_path, "src/jobs/b/main.py", "from app.yaml import parse\nparse()\n")

    payload = model.to_payload(model.build([], root=str(tmp_path)))
    imported = {p["name"] for p in payload["projectEnv"]["imported"]}
    assert "yaml" in imported
    titles = [f["displayTitle"] for f in payload["stepFlows"]]
    assert len(titles) == 2
    assert len(set(titles)) == 2


def test_subclass_mro_param_shadowing_and_callback_propagation(tmp_path: pathlib.Path) -> None:
    """Empty subclasses inherit methods, params shadow globals, and 2-hop callbacks propagate."""
    _write(
        tmp_path,
        "src/service.py",
        """
        from concurrent.futures import ThreadPoolExecutor

        class BaseRepo:
            def fetch(self):
                return 1

        class ChildRepo(BaseRepo):
            pass

        def helper():
            return 2

        def shadow(helper):
            return helper()

        def worker(x):
            return x + 1

        def dispatch(cb):
            with ThreadPoolExecutor() as pool:
                return list(pool.map(cb, [1, 2]))

        def runner(fn):
            return dispatch(cb=fn)

        def entry():
            repo = ChildRepo()
            repo.fetch()
            shadow(worker)
            return runner(worker)
        """,
    )
    graph = model.build([], root=str(tmp_path))
    by_name = {n["name"]: n for n in graph.nodes}
    call_pairs = {(e["f"], e["t"]) for e in graph.edges if e["kind"] == "call"}
    assert (by_name["entry"]["id"], by_name["BaseRepo.fetch"]["id"]) in call_pairs
    assert (by_name["shadow"]["id"], by_name["helper"]["id"]) not in call_pairs
    assert (by_name["dispatch"]["id"], by_name["worker"]["id"]) in call_pairs
    assert by_name["runner"]["isParallel"] is True


def test_artifact_gating_chained_io_and_for_defuse(tmp_path: pathlib.Path) -> None:
    """Non-path literals are gated out; chained I/O and for-loop def-use resolve accurately."""
    _write(
        tmp_path,
        "src/pipeline.py",
        """
        import pandas as pd

        def read_env(name):
            return name

        def load_config(env):
            return env

        def fetch_rows():
            return pd.read_sql("SELECT * FROM events", object())

        def process_row(row):
            return row
        """,
    )
    _write(
        tmp_path,
        "run_it.py",
        """
        from pathlib import Path
        from src.pipeline import fetch_rows, load_config, process_row, read_env

        def main():
            cfg = load_config("prod")
            env = read_env("prod")
            df = fetch_rows()
            Path("data/out.txt").write_text("hi")
            df.dropna().to_csv("data/clean.csv")
            for item in fetch_rows():
                process_row(item)
            return cfg, env

        if __name__ == "__main__":
            main()
        """,
    )
    payload = model.to_payload(model.build(["src/pipeline.py", "run_it.py"], root=str(tmp_path)))
    art_files = {n["file"] for n in payload["nodes"] if n["kind"] == "artifact"}
    assert "data/out.txt" in art_files
    assert "data/clean.csv" in art_files
    assert "prod" not in art_files
    assert "SELECT * FROM events" not in art_files
    reasons = [u["reason"] for u in payload["unresolved"]]
    assert "non-literal read dataset" not in reasons

    flow = payload["stepFlows"][0]
    proc_step = next(s for s in flow["steps"] if s["calleeName"] == "process_row")
    assert proc_step["directDeps"]


def test_dag_self_xcom_nested_tg_partial_expand_and_mermaid(tmp_path: pathlib.Path) -> None:
    """DAG handles self-XCom, nested TaskGroups, partial().expand(), pip extras, and Mermaid."""
    _write(
        tmp_path,
        "dags/complex_dag.py",
        """
        from airflow.decorators import dag, task
        from airflow.utils.task_group import TaskGroup
        from airflow.operators.bash import BashOperator

        def _private_helper():
            return 1

        @task
        def extract():
            return [1, 2]

        @task
        def transform(x):
            return x * 2

        @task
        def load(rows):
            return len(rows)

        @dag(dag_id="complex_dag")
        def build_dag():
            if ENV == "prod":
                cond = BashOperator(
                    task_id="prod_only",
                    bash_command="echo prod",
                    metadata={"PIP_PACKAGES": "pandas>=2.2,<3.0, pkg[a,b]>=1.0,"},
                )
            with TaskGroup("outer"):
                with TaskGroup("inner"):
                    data = extract()
                    data = transform.partial(multiplier=2).expand(x=data)
                    load(data)
        build_dag()
        """,
    )
    graph = model.build([], root=str(tmp_path))
    mmd = model.to_mermaid(graph)
    declared = {d["name"]: d["spec"] for d in graph.project_env["declared"]}
    assert "pandas" in declared and declared["pandas"] == ">=2.2,<3.0"
    assert "pkg[a,b]" in declared or (
        "pkg" in declared and "[a,b]>=1.0" in declared["pkg"]
    )

    dag_flow = graph.step_flows[0]
    titles = [st["title"] for st in dag_flow["stages"]]
    assert titles == ["prod_only", "outer.inner"]
    inner_stage = dag_flow["stages"][1]
    assert set(inner_stage["taskIds"]) == {"extract", "transform", "load"}
    by_callee = {s["calleeName"]: s for s in dag_flow["steps"]}
    assert any(
        d["stepId"] == by_callee["extract"]["id"] for d in by_callee["transform"]["directDeps"]
    )
    assert any(
        d["stepId"] == by_callee["transform"]["id"] for d in by_callee["load"]["directDeps"]
    )
    assert any(
        s.get("parallel") and s.get("parallelKind") == "airflow.expand"
        for s in dag_flow["steps"]
    )
    assert any(st.get("conditional") and "ENV == 'prod'" in st.get("condition", "") for st in dag_flow["stages"])
    assert "-.->" in mmd and "ENV == 'prod'" in mmd
    assert any(n["name"] == "_private_helper" for n in graph.nodes)
    assert "_private_helper" in mmd


def test_template_contract_updated_ui_markers() -> None:
    """graph-template.html preserves updated UI/security markers and excludes removed legacy code."""
    tpl = (SCRIPTS_DIR / "graph-template.html").read_text(encoding="utf-8")
    assert tpl.count("%%GRAPH_DATA%%") == 1
    for present in (
        "TODO(security)",
        "--font-mono",
        "stage-nav-chips",
        "step-nested-item.flash",
        "Pinned · 2×click",
        "appendStageBadges",
        "appendStageNavChips",
        "makeExpandCollapseActions",
        "siblingFlow",
        "(defaulted)",
    ):
        assert present in tpl
    for removed in (".key-chip.opt", "stepHitsByTargetLine", "openTarget", "edgeRec.callCount"):
        assert removed not in tpl
    rendered = render.render_html(tpl, {"nodes": [], "files": [], "edges": [], "stepFlows": []})
    _assert_safe_offline_html(rendered, tpl)


def test_self_and_mutual_reassignment_no_recursion_error(tmp_path: pathlib.Path) -> None:
    """Self/mutual var_classes & var_aliases cycles never trigger RecursionError."""
    _write(
        tmp_path,
        "src/rebind.py",
        """
        class Builder:
            def configure(self):
                return self

            def build(self):
                self.x = self.x.step()
                return self

            def step(self):
                return self

        def direct_self(x):
            x = x.metodo()
            return x.outro()

        def preserve_ctor():
            b = Builder()
            b = b.configure()
            return b.build()

        def mutual(a, b):
            a = b.m()
            b = a.n()
            return a.run()

        def alias_cycle(x):
            f = x.m
            x = f()
            return x.outro()
        """,
    )
    _write(
        tmp_path,
        "run_rebind.py",
        """
        x = x.metodo()
        x.outro()
        """,
    )

    graph = model.build(["src/rebind.py", "run_rebind.py"], root=str(tmp_path))
    by_name = {n["name"]: n["id"] for n in graph.nodes}
    call_pairs = {(e["f"], e["t"]) for e in graph.edges if e["kind"] == "call"}
    assert (by_name["preserve_ctor"], by_name["Builder.build"]) in call_pairs

    out_dir = tmp_path / "out"
    rc = render.main(
        ["src/rebind.py", "run_rebind.py", "--root", str(tmp_path), "--out-dir", str(out_dir)]
    )
    assert rc == 0
    html = (out_dir / f"{render._sanitize_name(tmp_path.name)}.html").read_text(encoding="utf-8")
    _assert_safe_offline_html(html)
