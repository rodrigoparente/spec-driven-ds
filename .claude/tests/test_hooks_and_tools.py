"""Unit tests for `.claude/hooks/` and `.claude/tools/`."""

from __future__ import annotations

import ast
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / ".claude" / "hooks"))
sys.path.insert(0, str(REPO_ROOT / ".claude" / "tools"))

import check_notebook  # noqa: E402
import common  # noqa: E402
import nb_summary  # noqa: E402
import pre_tool  # noqa: E402
import session_start  # noqa: E402


# --- pre_tool.py ---
@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.local",
        ".envrc",
        ".env_prod",
        ".env-dev",
        "subdir/.env/keys.json",
        "notebooks/01-eda.ipynb",
        "notebooks/sub/02-model.ipynb",
    ],
)
def test_pre_tool_blocks_restricted_paths(path: str, tmp_path: Path) -> None:
    ctx = common.HookContext(root=tmp_path, file_path=path)
    assert pre_tool.denial_reason(ctx) != ""


@pytest.mark.parametrize(
    "path",
    [
        ".env.example",
        ".env.template",
        "notebooks/py/01-eda.py",
        "src/features.py",
    ],
)
def test_pre_tool_allows_safe_paths(path: str, tmp_path: Path) -> None:
    ctx = common.HookContext(root=tmp_path, file_path=path)
    assert pre_tool.denial_reason(ctx) == ""


def test_pre_tool_blocks_symlinked_ipynb(tmp_path: Path) -> None:
    outside = tmp_path.parent / "external_nb_target.ipynb"
    outside.write_text("{}", encoding="utf-8")
    try:
        nb_dir = tmp_path / "notebooks"
        nb_dir.mkdir()
        link = nb_dir / "linked.ipynb"
        link.symlink_to(outside)
        ctx = common.HookContext(root=tmp_path, file_path="notebooks/linked.ipynb")
        assert pre_tool.denial_reason(ctx) != ""
    finally:
        outside.unlink(missing_ok=True)


def test_pre_tool_blocks_ssh_and_grep_globs(tmp_path: Path) -> None:
    ssh_ctx = common.HookContext(root=tmp_path, file_path="~/.ssh/id_rsa")
    assert "ssh" in pre_tool.denial_reason(ssh_ctx).lower()

    grep_env = common.HookContext(root=tmp_path, raw_tool_input={"glob": "*.env"})
    assert pre_tool.denial_reason(grep_env) != ""

    grep_nb = common.HookContext(root=tmp_path, raw_tool_input={"glob": "*.ipynb"})
    assert pre_tool.denial_reason(grep_nb) != ""

    grep_nb_dir = common.HookContext(root=tmp_path, file_path="notebooks")
    assert pre_tool.denial_reason(grep_nb_dir) != ""

    grep_nb_py = common.HookContext(root=tmp_path, file_path="notebooks/py")
    assert pre_tool.denial_reason(grep_nb_py) == ""


def test_parse_payload_fails_closed_on_malformed_json(monkeypatch: pytest.MonkeyPatch) -> None:
    for bad in ("{not json", "[]", "null", "123"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(bad))
        ctx = common.parse_payload()
        assert ctx.parse_error is True
        assert pre_tool.denial_reason(ctx) != ""


# --- common.py ---
def test_run_ruff_preserves_syntax_error_diagnostic(tmp_path: Path) -> None:
    bad_file = tmp_path / "broken.py"
    bad_file.write_text("def foo(:\n    pass\n", encoding="utf-8")
    fatal, errs = common.run_ruff(REPO_ROOT, str(bad_file))
    assert fatal is True
    assert len(errs) == 1
    assert "SyntaxError" in errs[0] or "invalid-syntax" in errs[0] or "Expected" in errs[0]


def test_emit_post_tool_feedback_keeps_warnings_with_errors(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        common.emit_post_tool_feedback("ERR_MSG", "WARN_MSG")
    assert exc.value.code == 2
    stderr = capsys.readouterr().err
    assert "ERR_MSG" in stderr
    assert "WARN_MSG" in stderr


# --- session_start.py ---
def test_session_start_spec_status() -> None:
    assert session_start._spec_status("- Status: draft\n## Goal") == "draft"
    assert session_start._spec_status("Status: approved · Owner: me\n## Goal") == "approved"
    assert session_start._spec_status("Status: done\n## Goal") is None


# --- check_notebook.py ---
def test_check_notebook_pep701_multiline_fstring() -> None:
    src = (
        "# %% [markdown]\n"
        "# # Test\n"
        "# %%\n"
        "x = 1\n"
        'msg = f"""hello {x}\n'
        "# %%\n"
        "# %pip install fake\n"
        '"""\n'
    )
    errors, _ = check_notebook.problems_in(src, path=str(REPO_ROOT / "notebooks/py/01.py"))
    assert errors == []


def test_check_notebook_catches_makedirs_and_ignores_dataframe_prefix() -> None:
    code = (
        "import os\n"
        'os.makedirs("models", exist_ok=True)\n'
        'a = "./dataframe.csv"\n'
        'b = "../datasets/x.csv"\n'
        'c = "data/raw.csv"\n'
    )
    warnings = check_notebook.relative_path_problems(ast.parse(code))
    assert any("models" in w for w in warnings)
    assert any("data/raw.csv" in w for w in warnings)
    assert not any("dataframe" in w for w in warnings)
    assert not any("datasets" in w for w in warnings)


def test_check_notebook_missing_installs_scoped_to_cell_one_no_dup() -> None:
    src = (
        "# %% [markdown]\n"
        "# # Demo\n"
        "# %%\n"
        "import nonexistent_pkg_xyz\n"
        "# %%\n"
        "# # %pip install -q nonexistent_pkg_xyz\n"
    )
    _, warnings = check_notebook.problems_in(src, path="/tmp/nb.py", root=REPO_ROOT)
    pip_warns = [w for w in warnings if "nonexistent_pkg_xyz" in w]
    assert len(pip_warns) == 1


def test_check_notebook_cli_help() -> None:
    res = subprocess.run(
        [sys.executable, str(REPO_ROOT / ".claude/tools/check_notebook.py"), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    assert "usage:" in res.stdout.lower()


# --- nb_summary.py ---
def test_nb_summary_ansi_error_truncation_and_data_null(tmp_path: Path) -> None:
    nb = {
        "cells": [
            {
                "cell_type": "code",
                "execution_count": 1,
                "source": ["x = 1"],
                "outputs": [
                    {
                        "output_type": "stream",
                        "text": ["\x1b[?25lhello\x1b[0m\n"],
                    },
                    {
                        "output_type": "display_data",
                        "data": None,
                    },
                    {
                        "output_type": "error",
                        "ename": "ValueError",
                        "evalue": "E" * 200,
                        "traceback": ["\x1b[31m" + "T" * 200 + "\x1b[0m"],
                    },
                ],
            }
        ]
    }
    nb_path = tmp_path / "sample.ipynb"
    nb_path.write_text(json.dumps(nb), encoding="utf-8")
    out = nb_summary.summarize_notebook(str(nb_path), show_code=True, limit=40)
    assert "\x1b[" not in out
    assert "[truncated," in out
    assert "Ctrl+S" not in out  # all code cells ran


def test_nb_summary_rejects_negative_max() -> None:
    res = subprocess.run(
        [sys.executable, str(REPO_ROOT / ".claude/tools/nb_summary.py"), "x.ipynb", "--max", "-1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode != 0
