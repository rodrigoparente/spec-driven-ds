"""Unit & smoke tests for `.agents/skills/code-graph/scripts`."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CG_SCRIPTS = REPO_ROOT / ".agents" / "skills" / "code-graph" / "scripts"
if str(CG_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(CG_SCRIPTS))

from adapters.airflow import AirflowAdapter  # noqa: E402
from adapters.airflow_link import _binop_strings  # noqa: E402
from adapters.script import ScriptAdapter  # noqa: E402
from cli import build_parser, run_pipeline  # noqa: E402
from core.model import DiscoveredFile, Param, ProjectGraph, Symbol  # noqa: E402
from core.resolve import build_context, resolve_callee  # noqa: E402
from parsing.discover import discover_files, is_blocked  # noqa: E402
from parsing.parse import parse_file  # noqa: E402
from parsing.parse_nb import _strip_magics  # noqa: E402
from render import _signature, render_markdown  # noqa: E402


def test_discover_shortest_rel_path_and_jupytext_no_space(tmp_path: Path) -> None:
    a = tmp_path / "a.py"
    a.write_text("#%%\nx = 1\n", encoding="utf-8")
    (tmp_path / "a.ipynb").write_text('{"cells": []}', encoding="utf-8")
    found = discover_files([], tmp_path, tmp_path, [], include_tests=False, no_notebooks=False)
    rels = [f.rel_path for f in found]
    assert "a.py" in rels
    assert "a.ipynb" not in rels


def test_discover_nested_jupytext_pair_and_blocked_symlinks(tmp_path: Path) -> None:
    nested_py = tmp_path / "notebooks" / "py" / "sub" / "01-eda.py"
    nested_py.parent.mkdir(parents=True)
    nested_py.write_text("# %%\nx = 1\n", encoding="utf-8")
    nested_nb = tmp_path / "notebooks" / "sub" / "01-eda.ipynb"
    nested_nb.parent.mkdir(parents=True)
    nested_nb.write_text('{"cells": []}', encoding="utf-8")

    found = discover_files([], tmp_path, tmp_path, [], include_tests=False, no_notebooks=False)
    rels = [f.rel_path for f in found]
    assert "notebooks/py/sub/01-eda.py" in rels
    assert "notebooks/sub/01-eda.ipynb" not in rels

    secret = tmp_path / ".env"
    secret.write_text("SECRET=1\n", encoding="utf-8")
    env_link = tmp_path / "leaked.py"
    env_link.symlink_to(secret)
    assert is_blocked(env_link, tmp_path, tmp_path) is True

    claude_dir = tmp_path / ".claude"
    claude_dir.mkdir()
    claude_file = claude_dir / "hook.py"
    claude_file.write_text("x = 1\n", encoding="utf-8")
    claude_link = tmp_path / "hook_link.py"
    claude_link.symlink_to(claude_file)
    assert is_blocked(claude_link, tmp_path, tmp_path) is True

    agents_dir = tmp_path / ".agents"
    agents_dir.mkdir()
    agents_file = agents_dir / "hook.py"
    agents_file.write_text("x = 1\n", encoding="utf-8")
    agents_link = tmp_path / "agents_hook_link.py"
    agents_link.symlink_to(agents_file)
    assert is_blocked(agents_link, tmp_path, tmp_path) is True


def test_discover_is_blocked_symlink_to_ssh(tmp_path: Path) -> None:
    ssh_dir = Path.home() / ".ssh"
    link = tmp_path / "ssh_link"
    link.symlink_to(ssh_dir)
    assert is_blocked(link, tmp_path, tmp_path) is True


def test_parse_nb_preserves_multiline_string_and_strips_bash_cell() -> None:
    nb_src = 'x = """\n%not_a_magic\n"""\n'
    assert "%not_a_magic" in _strip_magics(nb_src)
    assert "# MAGIC" not in _strip_magics(nb_src)

    bash_cell = "%%bash\necho hi\n"
    stripped = _strip_magics(bash_cell)
    assert all(line.startswith("# MAGIC") for line in stripped.splitlines())


def test_resolve_chained_list_arg_and_staticmethod_self(tmp_path: Path) -> None:
    src = (
        "class Factory:\n"
        "    def __init__(self, items):\n"
        "        self.items = items\n"
        "    def run(self):\n"
        "        return 1\n"
        "    @staticmethod\n"
        "    def helper(self):\n"
        "        return self.run()\n"
        "def caller():\n"
        '    Factory(["a"]).run()\n'
    )
    fp = tmp_path / "mod.py"
    fp.write_text(src, encoding="utf-8")
    pf = parse_file(DiscoveredFile(fp, "mod.py", False))
    assert pf is not None
    ctx = build_context([pf], max_depth=3)

    caller = next(s for s in pf.symbols if s.name == "caller")
    assert resolve_callee('Factory(["a"]).run', "mod.py", ctx, owner=caller) is not None

    helper = next(s for s in pf.symbols if s.name == "helper")
    assert resolve_callee("self.run", "mod.py", ctx, owner=helper) is None


def test_airflow_binop_add_concatenates_without_space() -> None:
    import ast

    expr = ast.parse('"src/" + "train.py"', mode="eval").body
    assert isinstance(expr, ast.BinOp)
    assert _binop_strings(expr)[0] == "src/train.py"


def test_script_adapter_handles_raise_system_exit(tmp_path: Path) -> None:
    src = "def main():\n    return 0\nif __name__ == '__main__':\n    raise SystemExit(main())\n"
    fp = tmp_path / "app.py"
    fp.write_text(src, encoding="utf-8")
    pf = parse_file(DiscoveredFile(fp, "app.py", False))
    assert pf is not None
    ctx = build_context([pf], max_depth=2)
    flows = ScriptAdapter().extract(pf, ctx)
    assert len(flows) == 1
    assert flows[0].nodes[0].badge == "__main__"


def test_signature_renders_posonly_and_kwonly_separators() -> None:
    sym = Symbol(
        id="x:1:f",
        name="f",
        qualname="f",
        file="x.py",
        line=1,
        end_line=2,
        is_method=False,
        class_name="",
        params=[
            Param("a", "int", "", "posonly"),
            Param("b", "str", "", "positional"),
            Param("c", "bool", "False", "kwonly"),
        ],
        returns="None",
        docstring="",
    )
    assert _signature(sym) == "(a: int, /, b: str, *, c: bool = False) -> None"


def test_end_to_end_pipeline_and_no_notebooks(tmp_path: Path) -> None:
    (tmp_path / "nb.py").write_text("# %%\nprint(1)\n", encoding="utf-8")
    (tmp_path / "main.py").write_text(
        "def helper():\n    return 1\ndef run():\n    helper()\nif __name__ == '__main__':\n    run()\n",
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    args = build_parser().parse_args(
        ["--root", str(tmp_path), "--out-dir", str(out_dir), "--name", "demo", "--no-notebooks"]
    )
    graph = run_pipeline(args, cwd=tmp_path)
    assert (out_dir / "demo.html").is_file()
    assert (out_dir / "demo.md").is_file()
    assert graph.counts["skipped"] == 0
    assert all(f.kind != "notebook" for f in graph.flows)


def test_viewer_html_node_unwrapping_and_escape_pin_contract() -> None:
    import re

    viewer = (REPO_ROOT / ".agents" / "skills" / "code-graph" / "assets" / "viewer.html").read_text(
        encoding="utf-8"
    )
    assert viewer.count("__CODE_GRAPH_JSON__") == 1
    assert "const node = NODE[id].n;" in viewer
    assert "NODE[id].n.label" in viewer
    assert not re.search(r"NODE\[[^\]]+\]\.(?![fn]\b)", viewer)
    assert "pin(null);" not in viewer.split("/* ---------- chrome ---------- */", 1)[1]
    assert "clearPin()" in viewer


def _parse_project(tmp_path: Path, files: dict[str, str]):
    parsed = []
    for rel, src in files.items():
        fp = tmp_path / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(src, encoding="utf-8")
        pf = parse_file(DiscoveredFile(fp, rel, False))
        assert pf is not None
        parsed.append(pf)
    return parsed, build_context(parsed, max_depth=3)


def test_resolve_same_name_package_and_module(tmp_path: Path) -> None:
    _, ctx = _parse_project(
        tmp_path,
        {
            "src/foo/__init__.py": "",
            "src/foo/foo.py": (
                "def run():\n"
                "    return 1\n"
                "class Worker:\n"
                "    def work(self):\n"
                "        return run()\n"
            ),
            "src/foo/utils.py": "def helper():\n    return 2\n",
            "src/other.py": "def run():\n    return 99\n",
            "dags/use_a.py": "from foo import run\nrun()\n",
            "dags/use_b.py": "import foo\nfoo.run()\n",
            "dags/use_c.py": "import foo as f\nf.run()\n",
            "dags/use_d.py": "import foo\nfoo.foo.run()\n",
            "dags/use_e.py": "from foo import foo\nfoo.run()\n",
            "dags/use_f.py": "from foo import Worker\nWorker().work()\n",
            "dags/use_g.py": "import foo\nfoo.Worker().work()\n",
            "dags/use_h.py": "from foo import utils\nutils.helper()\n",
            "dags/use_i.py": "import foo\nfoo.utils.helper()\n",
        },
    )
    run_id = ctx.symbols_by_qualname["src.foo.foo.run"]
    work_id = ctx.symbols_by_qualname["src.foo.foo.Worker.work"]
    helper_id = ctx.symbols_by_qualname["src.foo.utils.helper"]

    assert resolve_callee("run", "dags/use_a.py", ctx) == run_id
    assert resolve_callee("foo.run", "dags/use_b.py", ctx) == run_id
    assert resolve_callee("f.run", "dags/use_c.py", ctx) == run_id
    assert resolve_callee("foo.foo.run", "dags/use_d.py", ctx) == run_id
    assert resolve_callee("foo.run", "dags/use_e.py", ctx) == run_id
    assert resolve_callee("Worker().work", "dags/use_f.py", ctx) == work_id
    assert resolve_callee("foo.Worker().work", "dags/use_g.py", ctx) == work_id
    assert resolve_callee("utils.helper", "dags/use_h.py", ctx) == helper_id
    assert resolve_callee("foo.utils.helper", "dags/use_i.py", ctx) == helper_id

    _, ctx2 = _parse_project(
        tmp_path / "reexport",
        {
            "src/foo/__init__.py": (
                "from .foo import run\nfrom .utils import helper\ndef init_fn():\n    return 0\n"
            ),
            "src/foo/foo.py": ("def run():\n    return 1\ndef only_in_mod():\n    return 3\n"),
            "src/foo/utils.py": "def helper():\n    return 2\n",
            "dags/use_from.py": "from foo import run, helper, init_fn\nrun()\nhelper()\ninit_fn()\n",
            "dags/use_mod.py": "import foo\nfoo.helper()\nfoo.init_fn()\nfoo.only_in_mod()\n",
        },
    )
    assert (
        resolve_callee("run", "dags/use_from.py", ctx2)
        == ctx2.symbols_by_qualname["src.foo.foo.run"]
    )
    assert (
        resolve_callee("helper", "dags/use_from.py", ctx2)
        == ctx2.symbols_by_qualname["src.foo.utils.helper"]
    )
    assert (
        resolve_callee("init_fn", "dags/use_from.py", ctx2)
        == ctx2.symbols_by_qualname["src.foo.init_fn"]
    )
    assert (
        resolve_callee("foo.helper", "dags/use_mod.py", ctx2)
        == ctx2.symbols_by_qualname["src.foo.utils.helper"]
    )
    assert (
        resolve_callee("foo.init_fn", "dags/use_mod.py", ctx2)
        == ctx2.symbols_by_qualname["src.foo.init_fn"]
    )
    assert (
        resolve_callee("foo.only_in_mod", "dags/use_mod.py", ctx2)
        == ctx2.symbols_by_qualname["src.foo.foo.only_in_mod"]
    )


def test_resolve_same_name_root_and_namespace_package(tmp_path: Path) -> None:
    _, ctx = _parse_project(
        tmp_path / "root_pkg",
        {
            "foo/__init__.py": "",
            "foo/foo.py": "def run():\n    return 1\n",
            "other.py": "def run():\n    return 2\n",
            "use_from.py": "from foo import run\nrun()\n",
            "use_mod.py": "import foo\nfoo.run()\n",
        },
    )
    run_id = ctx.symbols_by_qualname["foo.foo.run"]
    assert resolve_callee("run", "use_from.py", ctx) == run_id
    assert resolve_callee("foo.run", "use_mod.py", ctx) == run_id

    _, ns_ctx = _parse_project(
        tmp_path / "ns_pkg",
        {
            "src/bar/bar.py": "def run():\n    return 1\n",
            "src/bar/sub.py": "def helper():\n    return 2\n",
            "other.py": "def run():\n    return 9\n",
            "use_from.py": "from bar import run\nrun()\n",
            "use_self.py": "from bar import bar\nbar.run()\n",
            "use_sub.py": "from bar import sub\nsub.helper()\n",
        },
    )
    bar_run = ns_ctx.symbols_by_qualname["src.bar.bar.run"]
    sub_helper = ns_ctx.symbols_by_qualname["src.bar.sub.helper"]
    assert resolve_callee("run", "use_from.py", ns_ctx) == bar_run
    assert resolve_callee("bar.run", "use_self.py", ns_ctx) == bar_run
    assert resolve_callee("sub.helper", "use_sub.py", ns_ctx) == sub_helper


def test_resolve_same_name_ambiguity_stays_unresolved(tmp_path: Path) -> None:
    _, dup_ctx = _parse_project(
        tmp_path / "dup",
        {
            "src/foo/__init__.py": "def dup():\n    return 1\n",
            "src/foo/foo.py": "def dup():\n    return 2\n",
            "use.py": "from foo import dup\ndup()\n",
        },
    )
    assert resolve_callee("dup", "use.py", dup_ctx) is None

    _, conflict_ctx = _parse_project(
        tmp_path / "conflict",
        {
            "src/foo/__init__.py": "",
            "src/foo/foo.py": "def run():\n    return 1\n",
            "other/foo.py": "def run():\n    return 2\n",
            "use.py": "from foo import run\nrun()\n",
        },
    )
    assert resolve_callee("run", "use.py", conflict_ctx) is None

    _, sibling_ctx = _parse_project(
        tmp_path / "sibling",
        {
            "src/foo.py": "def run():\n    return 1\n",
            "src/foo/foo.py": "def run():\n    return 2\n",
            "use.py": "from foo import run\nrun()\n",
        },
    )
    assert resolve_callee("run", "use.py", sibling_ctx) is None


def test_airflow_match_module_same_name_package(tmp_path: Path) -> None:
    parsed, ctx = _parse_project(
        tmp_path,
        {
            "src/etl/__init__.py": "",
            "src/etl/etl.py": "def main():\n    return 0\n",
            "dags/dag.py": (
                "from airflow import DAG\n"
                "from airflow.operators.bash import BashOperator\n"
                "with DAG(dag_id='etl_dag'):\n"
                "    run = BashOperator(task_id='run', bash_command='python -m etl')\n"
            ),
        },
    )
    dag_pf = next(pf for pf in parsed if pf.path == "dags/dag.py")
    flows = AirflowAdapter().extract(dag_pf, ctx)
    assert len(flows) == 1
    assert flows[0].nodes[0].target_file == "src/etl/etl.py"


def _write_demo_dag_project(root: Path) -> None:
    files = {
        "src/extract.py": (
            "def helper():\n"
            '    print("x")\n'
            "    return len([1])\n"
            "\n"
            "def main():\n"
            '    """Fetch raw events from warehouse. Writes partitioned parquet."""\n'
            "    helper()\n"
            '    print("done")\n'
            "\n"
            'if __name__ == "__main__":\n'
            "    main()\n"
        ),
        "src/feat_user.py": (
            "def main():\n"
            '    """Build user aggregates."""\n'
            '    print("u")\n'
            "\n"
            'if __name__ == "__main__":\n'
            "    main()\n"
        ),
        "src/feat_item.py": ("def main():\n    print('i')\n"),
        "src/train.py": (
            "def score():\n"
            "    return abs(-1)\n"
            "\n"
            "def train_model():\n"
            '    """Train gradient boosted model. Logs metrics."""\n'
            "    score()\n"
            '    print("trained")\n'
        ),
        "dags/pipeline.py": (
            "from airflow import DAG\n"
            "from airflow.operators.bash import BashOperator\n"
            "from airflow.operators.empty import EmptyOperator\n"
            "from airflow.operators.python import PythonOperator\n"
            "from src.train import train_model\n"
            "\n"
            "include_items = True\n"
            'with DAG(dag_id="demo_pipeline"):\n'
            '    extract = BashOperator(task_id="extract", bash_command="python src/extract.py")\n'
            '    feat_user = BashOperator(task_id="feat_user", bash_command="python src/feat_user.py")\n'
            "    if include_items:\n"
            '        feat_item = BashOperator(task_id="feat_item", bash_command="python src/feat_item.py")\n'
            '    train = PythonOperator(task_id="train", python_callable=train_model)\n'
            '    end = EmptyOperator(task_id="end")\n'
            "    extract >> [feat_user, feat_item] >> train >> end\n"
        ),
    }
    for rel, content in files.items():
        fp = root / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")


def _split_gfm_cells(line: str) -> list[str]:
    import re

    inner = line.strip().removeprefix("|").removesuffix("|")
    return re.split(r"(?<!\\)\|", inner)


def _assert_gfm_tables_valid(md: str) -> None:
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        if lines[i].startswith("|") and lines[i].endswith("|"):
            expected = len(_split_gfm_cells(lines[i]))
            j = i + 1
            while j < len(lines) and lines[j].startswith("|") and lines[j].endswith("|"):
                assert len(_split_gfm_cells(lines[j])) == expected, f"Bad column count: {lines[j]}"
                j += 1
            assert j > i + 1, f"Table missing separator row: {lines[i]}"
            i = j
        else:
            i += 1


def test_render_markdown_diagram_stages_purpose_and_counts(tmp_path: Path) -> None:
    _write_demo_dag_project(tmp_path)
    out_dir = tmp_path / "out"
    args = build_parser().parse_args(
        ["--root", str(tmp_path), "--out-dir", str(out_dir), "--name", "demo"]
    )
    graph = run_pipeline(args, cwd=tmp_path)
    md = (out_dir / "demo.md").read_text(encoding="utf-8")
    lines = md.splitlines()

    assert lines[0] == "# demo — code graph"
    assert lines[1] == graph.summary_line
    assert "## Primary flow: `demo_pipeline`" in md
    assert "```mermaid\nflowchart TD\n" in md

    mermaid_block = md.split("```mermaid\n", 1)[1].split("\n```", 1)[0]
    for expected in (
        '  n1["extract"]',
        '  n2["feat_user"]',
        '  n3["feat_item (if include_items)"]',
        '  n4["train"]',
        '  n5["end"]',
        "  n1 --> n2",
        "  n1 --> n3",
        "  n2 --> n4",
        "  n3 --> n4",
        "  n4 --> n5",
    ):
        assert expected in mermaid_block

    stage_rows = [
        "| 1 | `extract` (`BashOperator`, `dags/pipeline.py:9`) | Fetch raw events from warehouse. |",
        "| 2 \\|\\| | `feat_user` (`BashOperator`, `dags/pipeline.py:10`) | Build user aggregates. |",
        "| 2 \\|\\| | `feat_item` (`BashOperator`, `dags/pipeline.py:12`) [if `include_items`] | - |",
        "| 3 | `train` (`PythonOperator`, `dags/pipeline.py:13`) | Train gradient boosted model. |",
        "| 4 | `end` (`EmptyOperator`, `dags/pipeline.py:14`) | - |",
    ]
    for row in stage_rows:
        assert row in md
    assert "Writes partitioned parquet." not in md
    assert "Logs metrics." not in md

    c = graph.counts
    assert "- **Flow shape:** 5 tasks, 5 edges, 4 stages" in md
    assert (
        f"- **Codebase totals:** {c['files']} files, {c['flows']} flows, "
        f"{c['symbols']} symbols, {c['calls']} calls ({c['skipped']} skipped)"
    ) in md
    assert "- **Parallel groups:** 1 (Stage 2: `feat_user` || `feat_item`)" in md
    assert "- **Conditional tasks:** 1 (`feat_item` [if `include_items`])" in md
    assert "- **Cycles:** 0" in md

    complexity_rows = [
        "| 1 | `src/extract.py` | 2 | 4 | 3 |",
        "| 2 \\|\\| | `src/feat_user.py` | 1 | 1 | 1 |",
        "| 2 \\|\\| | `src/feat_item.py` | 1 | 1 | 1 |",
        "| 3 | `src/train.py` | 2 | 3 | 2 |",
        "| 4 | - | 0 | 0 | 0 |",
    ]
    for row in complexity_rows:
        assert row in md
    _assert_gfm_tables_valid(md)


def test_render_markdown_cycles_and_taskgroup(tmp_path: Path) -> None:
    dag_file = tmp_path / "dags" / "cyclic.py"
    dag_file.parent.mkdir(parents=True)
    dag_file.write_text(
        "from airflow import DAG\n"
        "from airflow.operators.empty import EmptyOperator\n"
        "from airflow.utils.task_group import TaskGroup\n"
        'with DAG(dag_id="cyclic_dag"):\n'
        '    with TaskGroup(group_id="prep"):\n'
        '        a = EmptyOperator(task_id="a")\n'
        '        b = EmptyOperator(task_id="b")\n'
        "    a >> b >> a\n",
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    args = build_parser().parse_args(
        ["--root", str(tmp_path), "--out-dir", str(out_dir), "--name", "cyclic"]
    )
    run_pipeline(args, cwd=tmp_path)
    md = (out_dir / "cyclic.md").read_text(encoding="utf-8")

    assert "-. cycle .->" in md
    assert "- **Cycles:** 1 (`b` -> `a`)" in md
    assert "(prep)" in md
    _assert_gfm_tables_valid(md)


def test_render_markdown_empty_graph() -> None:
    graph = ProjectGraph(
        name="empty",
        counts={"files": 0, "flows": 0, "symbols": 0, "calls": 0, "skipped": 0},
        max_depth=4,
        adapters=[],
        files=[],
        symbols={},
        flows=[],
    )
    md = render_markdown(graph)
    lines = md.splitlines()
    assert lines[0] == "# empty — code graph"
    assert lines[1] == graph.summary_line
    assert "No execution flows found." in md
    assert "## At a glance" in md
    assert "0 flows" in md


def test_render_markdown_byte_identical_reruns(tmp_path: Path) -> None:
    import os
    import subprocess

    proj = tmp_path / "proj"
    _write_demo_dag_project(proj)
    cli = REPO_ROOT / ".agents" / "skills" / "code-graph" / "scripts" / "cli.py"
    out1, out2 = tmp_path / "out1", tmp_path / "out2"
    for seed, out in (("1", out1), ("42", out2)):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        subprocess.run(
            [
                sys.executable,
                str(cli),
                "--root",
                str(proj),
                "--out-dir",
                str(out),
                "--name",
                "proj",
            ],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
    assert (out1 / "proj.md").read_bytes() == (out2 / "proj.md").read_bytes()
    assert (out1 / "proj.html").read_bytes() == (out2 / "proj.html").read_bytes()
