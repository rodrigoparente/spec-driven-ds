"""Unit & smoke tests for `.claude/skills/code-graph/scripts`."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CG_SCRIPTS = REPO_ROOT / ".claude" / "skills" / "code-graph" / "scripts"
if str(CG_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(CG_SCRIPTS))

from adapters.airflow_link import _binop_strings  # noqa: E402
from adapters.script import ScriptAdapter  # noqa: E402
from cli import build_parser, run_pipeline  # noqa: E402
from core.model import DiscoveredFile, Param, Symbol  # noqa: E402
from core.resolve import build_context, resolve_callee  # noqa: E402
from parsing.discover import discover_files, is_blocked  # noqa: E402
from parsing.parse import parse_file  # noqa: E402
from parsing.parse_nb import _strip_magics  # noqa: E402
from render import _signature  # noqa: E402


def test_discover_shortest_rel_path_and_jupytext_no_space(tmp_path: Path) -> None:
    a = tmp_path / "a.py"
    a.write_text("#%%\nx = 1\n", encoding="utf-8")
    (tmp_path / "a.ipynb").write_text('{"cells": []}', encoding="utf-8")
    found = discover_files([], tmp_path, tmp_path, [], include_tests=False, no_notebooks=False)
    rels = [f.rel_path for f in found]
    assert "a.py" in rels
    assert "a.ipynb" not in rels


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
    assert all(f.kind != "notebook" for f in graph.flows)
