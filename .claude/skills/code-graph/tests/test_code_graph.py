"""Synthetic contract and security test suite for the code-graph skill."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
VIEWER_HTML = SKILL_DIR / "assets" / "viewer.html"
CLI_PY = SCRIPTS_DIR / "cli.py"
REPO_ROOT = SKILL_DIR.parent.parent.parent


def _run_cli(
    args: list[str],
    cwd: Path,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(CLI_PY), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def _extract_json(html_path: Path) -> dict[str, Any]:
    text = html_path.read_text(encoding="utf-8")
    m = re.search(
        r'<script id="code-graph-data" type="application/json">(.*?)</script>',
        text,
        flags=re.DOTALL,
    )
    assert m is not None, "Missing embedded JSON script block"
    # Must parse as-is: the browser runs JSON.parse on the raw element text.
    return json.loads(m.group(1))


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    return path


def _flatten_step_callees(steps: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for st in steps:
        out.append(st["callee"])
        out.extend(_flatten_step_callees(st.get("children", [])))
    return out


def test_parse_resolve_and_reverse_callers(tmp_path: Path) -> None:
    _write(
        tmp_path / "pkg" / "__init__.py",
        "from .helpers import leaf_a\n",
    )
    _write(
        tmp_path / "pkg" / "reexport_user.py",
        """import pkg as p

def use_reexport():
    return p.leaf_a()
""",
    )
    _write(
        tmp_path / "pkg" / "alias_user.py",
        """import pkg.helpers as pkg

def use_same_name_alias():
    return pkg.leaf_b()
""",
    )
    _write(
        tmp_path / "pkg" / "helpers.py",
        '''"""Helper utilities."""

def leaf_a(x: int, *, flag: bool = False) -> int:
    """Compute alpha."""
    return x + (1 if flag else 0)

def leaf_b() -> str:
    return "b"

def deep_hop() -> None:
    leaf_b()

def cycle_one() -> None:
    cycle_two()

def cycle_two() -> None:
    cycle_one()

def dup_name() -> int:
    return 1
''',
    )
    _write(
        tmp_path / "pkg" / "other.py",
        """def dup_name() -> int:
    return 2

def call_missing_nested():
    return inner_closure()
""",
    )
    _write(
        tmp_path / "pkg" / "app.py",
        '''"""Main app module."""

from .helpers import leaf_a as helper_a, deep_hop, cycle_one
import pkg.helpers as hmod

def dec_wrap(fn):
    return fn

def make_default():
    return 9

class Trainer:
    def __init__(self, n: int) -> None:
        self.n = n

    def fit(self):
        return self

    def score(self) -> int:
        return helper_a(1)

class Worker:
    def _inner_step(self) -> int:
        return helper_a(1, flag=True)

    @dec_wrap
    def run(self, obj, val=make_default()) -> int:
        def inner_closure():
            helper_a(2)
            return hidden_nested_call()

        lam = lambda v=default_probe(): ignored_lambda_call(v)  # noqa: E731
        mapped = list(map(lambda x: helper_a(x), [1]))
        piped = obj.pipe(helper_a)
        chained = Trainer(1).fit().score()
        tr = Trainer(1)
        tr_fit = tr.fit()
        ext_chain = get_obj().mystery()
        items = [self._inner_step() for _ in range(1)]
        if check_ready():
            res = outer_wrap(hmod.leaf_b(), deep_hop())
            cycle_one()
        else:
            res = obj.unknown_method()
        dup_name()
        return await_or_val(res, items, lam, mapped, piped, chained, tr_fit, ext_chain)

async def async_entry() -> None:
    await deep_hop()

if __name__ == "__main__":
    async_entry()
''',
    )

    res = _run_cli(["--root", str(tmp_path), "--name", "demo", "--max-depth", "2"], tmp_path)
    assert res.returncode == 0, res.stderr
    data = _extract_json(tmp_path / "docs" / "code-graph" / "demo.html")
    syms = {s["qualname"]: s for s in data["symbols"].values()}

    run_sym = syms["pkg.app.Worker.run"]
    callees = [c["callee"] for c in run_sym["calls"]]
    # Traversal boundaries: nested closure/unpassed lambda bodies excluded, defaults/inline callbacks included
    assert "dec_wrap" not in callees  # decorator belongs to enclosing class body
    assert "make_default" not in callees
    assert "hidden_nested_call" not in callees
    assert "ignored_lambda_call" not in callees
    assert "default_probe" in callees
    # Order: comprehension before if, outer_wrap before its inner args, condition unbadged
    assert callees.index("self._inner_step") < callees.index("check_ready")
    assert callees.index("outer_wrap") < callees.index("hmod.leaf_b") < callees.index("deep_hop")

    call_by_name = {c["callee"]: c for c in run_sym["calls"]}
    assert call_by_name["check_ready"]["condition"] == ""
    assert call_by_name["outer_wrap"]["condition"] == "check_ready()"
    assert call_by_name["obj.unknown_method"]["condition"] == "not (check_ready())"
    # Resolution precedence & no guessed edges
    assert call_by_name["self._inner_step"]["is_internal"] is True
    assert (
        call_by_name["self._inner_step"]["target_symbol_id"]
        == syms["pkg.app.Worker._inner_step"]["id"]
    )
    assert call_by_name["hmod.leaf_b"]["is_internal"] is True
    assert call_by_name["obj.unknown_method"]["is_internal"] is False
    assert call_by_name["dup_name"]["is_internal"] is False  # ambiguous across two files

    # Nested function scoping & non-leakage to unique_leaf
    nested_sym = syms["pkg.app.Worker.run.inner_closure"]
    assert nested_sym["parent_symbol_id"] == run_sym["id"]
    assert nested_sym["calls"][0]["target_symbol_id"] == syms["pkg.helpers.leaf_a"]["id"]
    assert syms["pkg.other.call_missing_nested"]["calls"][0]["is_internal"] is False

    # Inline callback lambdas & .pipe(fn)
    helper_a_calls = [c for c in run_sym["calls"] if c["callee"] == "helper_a"]
    assert len(helper_a_calls) == 2
    assert all(c["target_symbol_id"] == syms["pkg.helpers.leaf_a"]["id"] for c in helper_a_calls)

    # 1-hop __init__.py re-exports & same-name submodule alias
    assert (
        syms["pkg.reexport_user.use_reexport"]["calls"][0]["target_symbol_id"]
        == syms["pkg.helpers.leaf_a"]["id"]
    )
    assert (
        syms["pkg.alias_user.use_same_name_alias"]["calls"][0]["target_symbol_id"]
        == syms["pkg.helpers.leaf_b"]["id"]
    )

    # Constructor & fluent return-self chains; unknown chains stay unlinked
    assert call_by_name["Trainer(1).fit"]["target_symbol_id"] == syms["pkg.app.Trainer.fit"]["id"]
    assert (
        call_by_name["Trainer(1).fit().score"]["target_symbol_id"]
        == syms["pkg.app.Trainer.score"]["id"]
    )
    assert call_by_name["tr.fit"]["target_symbol_id"] == syms["pkg.app.Trainer.fit"]["id"]
    assert call_by_name["get_obj().mystery"]["is_internal"] is False

    # Await rendering & max_depth / cycle guard
    async_sym = syms["pkg.app.async_entry"]
    assert async_sym["calls"][0]["is_await"] is True
    # Verify cycle guard when starting from cycle_one with deeper max-depth
    res_deep = _run_cli(["--root", str(tmp_path), "--name", "deep", "--max-depth", "5"], tmp_path)
    assert res_deep.returncode == 0
    deep_data = _extract_json(tmp_path / "docs" / "code-graph" / "deep.html")
    script_flow = next(fl for fl in deep_data["flows"] if fl["file"] == "pkg/app.py")
    assert script_flow["nodes"][0]["steps"][0]["label"] == "await deep_hop"

    # Reverse called_by accuracy
    leaf_b_callers = {cb["label"] for cb in syms["pkg.helpers.leaf_b"]["called_by"]}
    assert "pkg.app.Worker.run" in leaf_b_callers
    assert "pkg.helpers.deep_hop" in leaf_b_callers
    leaf_a_callers = {cb["label"] for cb in syms["pkg.helpers.leaf_a"]["called_by"]}
    assert "pkg.app.Worker.run.inner_closure" in leaf_a_callers
    assert "pkg.reexport_user.use_reexport" in leaf_a_callers


def test_airflow_dag_and_task_main_linking(tmp_path: Path) -> None:
    _write(tmp_path / "jobs" / "utils.py", "def normalize():\n    return 1\n")
    _write(
        tmp_path / "jobs" / "ingest" / "main.py",
        "from jobs.utils import normalize\ndef run():\n    normalize()\nrun()\n",
    )
    _write(
        tmp_path / "jobs" / "transform" / "runner.py",
        "from jobs.utils import normalize\ndef main():\n    normalize()\n",
    )
    _write(tmp_path / "jobs" / "dup_a" / "main.py", "x = 1\n")
    _write(tmp_path / "jobs" / "dup_b" / "main.py", "x = 2\n")
    _write(
        tmp_path / "dags" / "etl_dag.py",
        """from airflow import DAG
from airflow.decorators import dag, task
from airflow.operators.bash import BashOperator
from airflow.operators.python import PythonOperator
from functools import partial

def py_callable_fn():
    return helper_fn()

def helper_fn():
    return 42

with DAG("classic_etl") as dag_ctx:
    t_start = CustomStartJob(task_id="start_custom")
    t_ingest = PythonOperator(task_id="ingest_script", main="jobs/ingest/main.py")
    t_mod = BashOperator(task_id="mod_run", bash_command="python -m jobs.transform.runner")
    t_py = PythonOperator(task_id="py_cb", python_callable=py_callable_fn)
    t_lam = PythonOperator(task_id="lam_task", python_callable=lambda: helper_fn())
    t_lam_ext = PythonOperator(task_id="lam_ext", python_callable=lambda: unknown_ext())
    t_part = PythonOperator(task_id="part_task", python_callable=partial(helper_fn))
    t_ambig = BashOperator(task_id="ambig_task", bash_command="python main.py")
    if enable_extra():
        t_extra = CustomFinishOperator(task_id="extra_step")
    t_start >> [t_ingest, t_mod] >> t_py
    t_py << t_lam  # reversed arrow -> t_lam -> t_py
    t_part >> t_ambig
    t_ambig >> t_part  # deliberate cycle

g_dag = DAG(dag_id="assigned_dag")
g_one = DummyOperator(task_id="g1", dag=g_dag)
g_two = DummyOperator(task_id="g2", dag=g_dag)
chain(g_one, g_two)

@dag(dag_id="taskflow_etl")
def build_tf():
    @task
    def extract():
        return helper_fn()

    @task
    def load(payload):
        return payload

    data = extract()
    load(data)
""",
    )

    res = _run_cli(["--root", str(tmp_path), "--name", "af"], tmp_path)
    assert res.returncode == 0, res.stderr
    data = _extract_json(tmp_path / "docs" / "code-graph" / "af.html")
    dags = {fl["title"]: fl for fl in data["flows"] if fl["kind"] == "dag"}
    assert {"classic_etl", "assigned_dag", "taskflow_etl"} <= set(dags)

    classic = dags["classic_etl"]
    nodes_by_lbl = {n["label"]: n for n in classic["nodes"]}
    assert "start_custom" in nodes_by_lbl  # custom operator via >>
    assert nodes_by_lbl["extra_step"]["condition"] == "enable_extra()"
    assert nodes_by_lbl["extra_step"]["badge"] == ""

    # Topological order & cycle edge tagging
    order = [n["label"] for n in classic["nodes"]]
    assert order.index("start_custom") < order.index("ingest_script") < order.index("py_cb")
    assert order.index("lam_task") < order.index("py_cb")
    assert any(e["kind"] == "cycle" for e in classic["edges"])

    # 3-way linking
    assert nodes_by_lbl["py_cb"]["target_symbol_id"] is not None
    assert _flatten_step_callees(nodes_by_lbl["py_cb"]["steps"]) == ["helper_fn"]
    assert nodes_by_lbl["ingest_script"]["target_file"] == "jobs/ingest/main.py"
    assert nodes_by_lbl["ingest_script"]["sub_flow_id"] is not None
    assert nodes_by_lbl["mod_run"]["target_file"] == "jobs/transform/runner.py"
    assert nodes_by_lbl["mod_run"]["sub_flow_id"] is not None

    # Unwrapped partial/inline-lambda linking & unlinked safety for external lambda/ambiguous main.py
    syms = {s["qualname"]: s for s in data["symbols"].values()}
    helper_sym = syms["dags.etl_dag.helper_fn"]
    assert nodes_by_lbl["lam_task"]["target_symbol_id"] == helper_sym["id"]
    assert _flatten_step_callees(nodes_by_lbl["lam_task"]["steps"]) == ["helper_fn"]
    assert nodes_by_lbl["part_task"]["target_symbol_id"] == helper_sym["id"]
    assert nodes_by_lbl["lam_ext"]["target_symbol_id"] is None
    assert nodes_by_lbl["lam_ext"]["steps"] == []
    assert nodes_by_lbl["ambig_task"]["target_file"] is None

    # TaskFlow dataflow edge extract -> load & nested @task linking
    tf = dags["taskflow_etl"]
    assert [n["label"] for n in tf["nodes"]] == ["extract", "load"]
    assert len(tf["edges"]) == 1
    tf_nodes = {n["label"]: n for n in tf["nodes"]}
    assert tf_nodes["extract"]["target_symbol_id"] == syms["dags.etl_dag.build_tf.extract"]["id"]
    assert _flatten_step_callees(tf_nodes["extract"]["steps"]) == ["helper_fn"]
    helper_callers = {cb["label"] for cb in helper_sym["called_by"]}
    assert {
        "dags/etl_dag.py:lam_task",
        "dags/etl_dag.py:part_task",
        "dags.etl_dag.build_tf.extract",
    } <= helper_callers


def test_notebook_ipynb_percent_and_jupytext_dedupe(tmp_path: Path) -> None:
    _write(tmp_path / "src" / "utils.py", "def clean_df(x):\n    return x\n")
    nb_payload = {
        "cells": [
            {"cell_type": "markdown", "source": ["# Exploratory Analysis\n"]},
            {
                "cell_type": "code",
                "source": [
                    "%matplotlib inline\n",
                    "!echo hi\n",
                    "from src.utils import clean_df\n",
                    "clean_df(0)\n",
                    "\n",
                ],
                "outputs": [{"text": ["SECRET_OUTPUT_NEVER_PARSE"]}],
            },
            {"cell_type": "markdown", "source": ["## Run Step\n"]},
            {
                "cell_type": "code",
                "source": ["def local_prep(v):\n", "    return clean_df(v)\n", "local_prep(1)\n"],
                "outputs": [],
            },
        ],
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    _write(tmp_path / "notebooks" / "standalone.ipynb", json.dumps(nb_payload))
    # Jupytext pair: notebooks/py/eda.py + notebooks/eda.ipynb -> keep .py only
    _write(
        tmp_path / "notebooks" / "py" / "eda.py",
        "# %%\nfrom src.utils import clean_df\n# %% [markdown]\n# ## Step Two\n# %%\nclean_df(2)\n",
    )
    _write(tmp_path / "notebooks" / "eda.ipynb", json.dumps(nb_payload))

    res = _run_cli(["--root", str(tmp_path), "--name", "nbs"], tmp_path)
    assert res.returncode == 0, res.stderr
    html_text = (tmp_path / "docs" / "code-graph" / "nbs.html").read_text(encoding="utf-8")
    assert "SECRET_OUTPUT_NEVER_PARSE" not in html_text

    data = _extract_json(tmp_path / "docs" / "code-graph" / "nbs.html")
    nb_flows = {fl["file"]: fl for fl in data["flows"] if fl["kind"] == "notebook"}
    assert set(nb_flows) == {"notebooks/standalone.ipynb", "notebooks/py/eda.py"}
    standalone = nb_flows["notebooks/standalone.ipynb"]
    assert [n["label"] for n in standalone["nodes"]] == ["Exploratory Analysis", "Run Step"]
    assert standalone["nodes"][1]["steps"][0]["is_internal"] is True
    # Jupytext markdown heading (`# ## Step Two`) titles the following code cell
    eda_labels = [n["label"] for n in nb_flows["notebooks/py/eda.py"]["nodes"]]
    assert eda_labels == ["Step Two"]

    # --no-notebooks skips .ipynb while keeping percent .py
    res2 = _run_cli(["--root", str(tmp_path), "--name", "no_nb", "--no-notebooks"], tmp_path)
    assert res2.returncode == 0
    data2 = _extract_json(tmp_path / "docs" / "code-graph" / "no_nb.html")
    nb_files2 = [fl["file"] for fl in data2["flows"] if fl["kind"] == "notebook"]
    assert nb_files2 == ["notebooks/py/eda.py"]


def test_generic_adapters_and_library_silence(tmp_path: Path) -> None:
    _write(
        tmp_path / "pkg" / "lib.py",
        '''"""Pure library module."""
import logging
import re

logger = logging.getLogger(__name__)
PAT = re.compile(r"\\d+")

def helper() -> int:
    return 7
''',
    )
    _write(
        tmp_path / "pkg" / "service.py",
        """from airflow.decorators import task

@task
def not_an_api():
    return 1

@app.get("/health")
@auth_required()
def health():
    return None

class Routes:
    @router.post("/items")
    def create(self):
        return do_create()

@cli.command()
def sync():
    run_sync()
""",
    )
    _write(
        tmp_path / "pkg" / "cli_main.py",
        """import sys
from pkg.lib import helper

async def main() -> int:
    return helper()

if "__main__" == __name__:
    sys.exit(await main())
""",
    )
    _write(
        tmp_path / "pkg" / "top_runner.py",
        """from pkg.lib import helper
helper()
""",
    )

    res = _run_cli(["--root", str(tmp_path), "--name", "gen"], tmp_path)
    assert res.returncode == 0, res.stderr
    data = _extract_json(tmp_path / "docs" / "code-graph" / "gen.html")
    flow_files = {fl["file"] for fl in data["flows"]}
    assert "pkg/lib.py" not in flow_files
    assert "pkg/service.py" in flow_files
    assert "pkg/cli_main.py" in flow_files
    assert "pkg/top_runner.py" in flow_files

    svc_titles = {fl["title"] for fl in data["flows"] if fl["file"] == "pkg/service.py"}
    assert "pkg.service.health" in svc_titles  # zero-call handler emitted
    assert "pkg.service.Routes.create" in svc_titles
    assert "pkg.service.sync" in svc_titles
    assert "pkg.service.not_an_api" not in svc_titles

    cli_flow = next(fl for fl in data["flows"] if fl["file"] == "pkg/cli_main.py")
    assert cli_flow["nodes"][0]["label"] == "pkg.cli_main.main"


def test_discovery_safety_and_abort_guards(tmp_path: Path) -> None:
    _write(tmp_path / "good.py", "# -*- coding: latin-1 -*-\n# café\ndef ok():\n    return 1\n")
    _write(
        tmp_path / "bomb.py",
        'from pathlib import Path\nPath("TRIGGERED.txt").write_text("boom")\nraise SystemExit("EXECUTED")\n',
    )
    _write(tmp_path / "bad_syntax.py", "def broken(:\n    pass\n")
    (tmp_path / "bad_enc.py").write_bytes(b"\xff\xfe\x00\x81")
    _write(tmp_path / "bad_nb.ipynb", "{not valid json")
    _write(tmp_path / ".claude" / "skill.py", "def secret_cfg():\n    return 1\n")
    _write(tmp_path / "ignored" / "skip_me.py", "def s():\n    return 1\n")
    _write(tmp_path / "tests" / "test_sample.py", "def test_x():\n    assert True\n")

    sym_dir_target = tmp_path / "real_sub"
    _write(sym_dir_target / "inside.py", "def inside():\n    return 1\n")
    (tmp_path / "link_dir").symlink_to(sym_dir_target)

    # Missing explicit target aborts naming it
    miss = _run_cli(["does_not_exist.py", "--root", str(tmp_path)], tmp_path)
    assert miss.returncode != 0
    assert "does_not_exist.py" in miss.stderr

    # Invalid --name aborts
    bad_name = _run_cli(["--root", str(tmp_path), "--name", "bad/name!"], tmp_path)
    assert bad_name.returncode != 0

    # Agent dotdir contributes zero files even when named explicitly
    dot_run = _run_cli([".claude/skill.py", "--root", str(tmp_path), "--name", "dot"], tmp_path)
    assert dot_run.returncode == 0
    assert "files=0 " in dot_run.stdout

    # Explicit tests/ directory is pruned unless --include-tests
    test_dir_run = _run_cli(["tests", "--root", str(tmp_path), "--name", "tdir"], tmp_path)
    assert test_dir_run.returncode == 0
    assert "files=0 " in test_dir_run.stdout

    # Full run: skips broken files, excludes ignored/, does not follow link_dir, never runs bomb.py
    ok_run = _run_cli(
        [
            "--root",
            str(tmp_path),
            "--exclude",
            "ignored",
            "--exclude",
            "real_sub",
            "--name",
            "My Demo!",
        ],
        tmp_path,
    )
    assert ok_run.returncode != 0  # invalid explicit --name

    ok_run = _run_cli(
        ["--root", str(tmp_path), "--exclude", "ignored", "--exclude", "real_sub"],
        tmp_path,
    )
    assert ok_run.returncode == 0, ok_run.stderr
    assert "skipped=3" in ok_run.stdout
    assert not (tmp_path / "TRIGGERED.txt").exists()

    # Explicit file overrides --exclude
    ov = _run_cli(
        ["ignored/skip_me.py", "--root", str(tmp_path), "--exclude", "ignored", "--name", "ov"],
        tmp_path,
    )
    assert ov.returncode == 0
    assert "files=1 " in ov.stdout

    # Pre-existing symlink output destination aborts
    out_dir = tmp_path / "docs" / "code-graph"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "sym_out.html").symlink_to(tmp_path / "good.py")
    sym_abort = _run_cli(["--root", str(tmp_path), "--name", "sym_out"], tmp_path)
    assert sym_abort.returncode != 0


def test_render_security_offline_and_parity(tmp_path: Path) -> None:
    _write(
        tmp_path / "app.py",
        """def greet(msg: str = "</script><script>alert(1)</script><!--x") -> str:
    return emit("line1\\nline2\\t\\r")

def main():
    greet()

if __name__ == "__main__":
    main()
""",
    )

    res = _run_cli(["--root", str(tmp_path), "--name", "sec"], tmp_path)
    assert res.returncode == 0, res.stderr
    html_path = tmp_path / "docs" / "code-graph" / "sec.html"
    md_path = tmp_path / "docs" / "code-graph" / "sec.md"
    html_text = html_path.read_text(encoding="utf-8")
    md_text = md_path.read_text(encoding="utf-8")

    # Script breakout escaped
    assert "</script><script>alert(1)" not in html_text
    assert "<\\/script>" in html_text
    assert "<!--x" not in html_text  # HTML comment opener escaped as valid JSON

    # No external URLs (allow W3C SVG namespace only) and no unsafe DOM sinks in viewer template
    viewer_src = VIEWER_HTML.read_text(encoding="utf-8")
    for sink in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "localStorage",
        "sessionStorage",
    ):
        assert sink not in viewer_src
    cleaned_html = html_text.replace("http://www.w3.org/2000/svg", "")
    assert "http://" not in cleaned_html and "https://" not in cleaned_html

    # JSON <-> Markdown parity
    data = _extract_json(html_path)
    assert md_text.splitlines()[1] == data["meta"]["summary"]
    for fl in data["flows"]:
        assert fl["title"] in md_text
        for node in fl["nodes"]:
            assert node["label"] in md_text
    for sym in data["symbols"].values():
        assert sym["qualname"] in md_text

    # --no-md writes HTML only
    res2 = _run_cli(["--root", str(tmp_path), "--name", "onlyhtml", "--no-md"], tmp_path)
    assert res2.returncode == 0
    assert (tmp_path / "docs" / "code-graph" / "onlyhtml.html").exists()
    assert not (tmp_path / "docs" / "code-graph" / "onlyhtml.md").exists()


def test_callbacks_custom_operators_and_task_groups(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    _write(
        proj / "lib" / "work.py",
        "def execute_something():\n    return heavy_step()\n\ndef heavy_step():\n    return 1\n\ndef payload():\n    return 2\n\ndef publish(x):\n    return x\n",
    )
    _write(
        proj / "operators" / "report.py",
        "from airflow.models import BaseOperator\nfrom lib.work import publish\n\n"
        "class ReportOperator(BaseOperator):\n    def execute(self, context):\n"
        "        return publish(self._build())\n\n    def _build(self):\n        return 1\n",
    )
    _write(
        proj / "dags" / "pipe.py",
        "from concurrent.futures import ThreadPoolExecutor\nfrom threading import Thread\n"
        "from airflow import DAG\nfrom airflow.operators.empty import EmptyOperator\n"
        "from airflow.operators.python import PythonOperator\n"
        "from airflow.utils.task_group import TaskGroup\n"
        "from operators.report import ReportOperator\nfrom lib.work import execute_something\n\n"
        "def main():\n    payload = 1\n    print(payload)\n    def _generate():\n        return execute_something()\n"
        "    with ThreadPoolExecutor() as pool:\n        pool.submit(_generate)\n"
        "    Thread(target=_generate).start()\n\ndef prepare():\n    return 1\n\n"
        'with DAG("pipe") as dag:\n    start = EmptyOperator(task_id="start")\n'
        '    run = PythonOperator(task_id="run_main", python_callable=main)\n'
        '    report = ReportOperator(task_id="report")\n'
        '    with TaskGroup("quality") as qa:\n'
        '        a = PythonOperator(task_id="check_a", python_callable=prepare)\n'
        '        b = PythonOperator(task_id="check_b", python_callable=prepare)\n'
        "        a >> b\n"
        '    end = EmptyOperator(task_id="end")\n'
        "    start >> run >> report >> qa >> end\n",
    )
    out = tmp_path / "out"
    r = _run_cli(["--root", str(proj), "--out-dir", str(out), "--name", "cb"], tmp_path)
    assert r.returncode == 0, r.stderr
    data = _extract_json(out / "cb.html")
    dag = next(f for f in data["flows"] if f["kind"] == "dag")
    nodes = {n["label"]: n for n in dag["nodes"]}

    # A function passed to a pool / Thread is listed, with everything it calls; plain
    # variables that merely share a project function's name are not mistaken for callbacks.
    run_steps = nodes["run_main"]["steps"]
    callees = _flatten_step_callees(run_steps)
    assert {"_generate", "execute_something", "heavy_step"} <= set(callees)
    assert "payload" not in callees
    assert {s["via"] for s in run_steps if s["callee"] == "_generate"} == {"pool.submit", "Thread"}

    # Custom operator defined in another file: its execute() is the task body.
    assert nodes["report"]["target_symbol_id"].endswith("ReportOperator.execute")
    assert "publish" in _flatten_step_callees(nodes["report"]["steps"])

    # TaskGroup membership and `task >> group >> task` wiring (entry / exit tasks only).
    assert {nodes["check_a"]["group"], nodes["check_b"]["group"]} == {"quality"}
    ids = {n["label"]: n["id"] for n in dag["nodes"]}
    pairs = {(e["source"], e["target"]) for e in dag["edges"]}
    assert (ids["report"], ids["check_a"]) in pairs and (ids["check_b"], ids["end"]) in pairs
    assert (ids["report"], ids["check_b"]) not in pairs
    # Task caller replaces the module-level duplicate.
    prep = next(s for s in data["symbols"].values() if s["name"] == "prepare")
    assert {cb["kind"] for cb in prep["called_by"]} == {"task"}


def test_determinism_modularity_and_budgets(tmp_path: Path) -> None:
    _write(tmp_path / "mod.py", "def run():\n    return step()\ndef step():\n    return 1\nrun()\n")
    r1 = _run_cli(
        ["--root", str(tmp_path), "--out-dir", str(tmp_path / "o1"), "--name", "det"],
        tmp_path,
        {"PYTHONHASHSEED": "1"},
    )
    r2 = _run_cli(
        ["--root", str(tmp_path), "--out-dir", str(tmp_path / "o2"), "--name", "det"],
        tmp_path,
        {"PYTHONHASHSEED": "42"},
    )
    assert r1.returncode == 0 and r2.returncode == 0
    assert (tmp_path / "o1" / "det.html").read_bytes() == (
        tmp_path / "o2" / "det.html"
    ).read_bytes()
    assert (tmp_path / "o1" / "det.md").read_bytes() == (tmp_path / "o2" / "det.md").read_bytes()

    # Budget assertions
    py_files = sorted(SCRIPTS_DIR.rglob("*.py"))
    total_py_lines = 0
    for pf in py_files:
        lines = pf.read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 350, f"{pf} exceeds 350 lines ({len(lines)})"
        total_py_lines += len(lines)
    assert total_py_lines <= 2250, f"Total script lines {total_py_lines} > 2250"

    viewer_lines = VIEWER_HTML.read_text(encoding="utf-8").splitlines()
    assert len(viewer_lines) <= 850, f"viewer.html lines {len(viewer_lines)} > 850"

    # Ruff lint check on skill scripts
    ruff_bin = shutil.which("ruff") or str(REPO_ROOT / ".venv" / "bin" / "ruff")
    if Path(ruff_bin).exists():
        rc = subprocess.run(
            [ruff_bin, "check", str(SCRIPTS_DIR)], capture_output=True, text=True, check=False
        )
        assert rc.returncode == 0, rc.stdout + rc.stderr
