"""Tests for `presentation` deck package (pure-Python + optional pptx) and helper scripts."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DECK_SCRIPTS = REPO_ROOT / ".claude" / "skills" / "presentation" / "scripts"
if str(DECK_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(DECK_SCRIPTS))

from deck import check  # noqa: E402
from deck.metrics import count_wrapped_lines, measure_line_in  # noqa: E402

EXAMPLE_JSON = REPO_ROOT / ".claude" / "skills" / "presentation" / "assets" / "example.json"
TO_DOCX = REPO_ROOT / ".claude" / "skills" / "report" / "scripts" / "to_docx.py"
PAPERS = REPO_ROOT / ".claude" / "skills" / "research" / "scripts" / "papers.py"


def test_metrics_multi_word_bold_matches_plain_width_better_than_raw_markers() -> None:
    rich_txt = "**one two three four five**"
    plain_txt = "one two three four five"
    # Rich width ignores literal `**` markers.
    rich_w = measure_line_in(rich_txt, 14.0, rich=True)
    plain_bold_w = measure_line_in(plain_txt, 14.0, bold=True, rich=False)
    assert abs(rich_w - plain_bold_w) < 1e-6

    lines = count_wrapped_lines(rich_txt, width_in=2.4, size_pt=14.0, rich=True)
    assert lines >= 1


def test_deck_validate_example_json_clean() -> None:
    spec = json.loads(EXAMPLE_JSON.read_text(encoding="utf-8"))
    warnings = check(spec, EXAMPLE_JSON.parent)
    assert warnings == []


def test_deck_validate_catches_invalid_types_missing_keys_and_empty_image(tmp_path: Path) -> None:
    spec = {
        "title": "Test",
        "notes": False,
        "slides": [
            {"type": "title"},
            {"title": "Default content", "emphasis": "SOFT", "image": {}},
            {"type": "content", "callout": {"bullets": ["only one"]}},
            {"type": "content", "stats": [{"label": "Missing value"}]},
            {"type": "content", "bars": [{"label": "Bad", "value": "oops"}]},
        ],
    }
    warnings = check(spec, tmp_path)
    assert any("unknown slide type 'title'" in w for w in warnings)
    assert not any("unknown emphasis 'SOFT'" in w for w in warnings)
    assert any("missing 'path'" in w for w in warnings)
    assert any("callout bullets should have 2-5" in w for w in warnings)
    assert any("missing required 'value'" in w for w in warnings)
    assert any("non-numeric 'value'" in w for w in warnings)
    assert not any("no presenter notes" in w for w in warnings)


def test_deck_validate_rejects_unsupported_slide_combinations(tmp_path: Path) -> None:
    spec = {
        "title": "Test",
        "notes": False,
        "slides": [
            {
                "type": "summary",
                "stats": [{"value": "10", "label": "x"}, {"value": "20", "label": "y"}],
            },
            {
                "type": "conclusion",
                "bullets": ["a"],
                "stats": [{"value": "1", "label": "x"}, {"value": "2", "label": "y"}],
            },
            {"type": "agenda", "items": ["Intro"], "bullets": ["extra"], "footnote": "ignored"},
            {
                "type": "content",
                "title": "Callout",
                "subtitle": "Ignored",
                "callout": {"value": "42", "text": "ok"},
            },
            {"type": "content", "title": "Empty table row", "table": [[]]},
        ],
    }
    warnings = check(spec, tmp_path)
    assert any(
        "summary slide supports only one of bullets, numbered, or text" in w for w in warnings
    )
    assert any(
        "conclusion slide supports only one of bullets, numbered, or text" in w for w in warnings
    )
    assert any("agenda slide ignores evidence keys ['bullets']" in w for w in warnings)
    assert any("footnote is not rendered on agenda slides" in w for w in warnings)
    assert any("callout slide does not render subtitle" in w for w in warnings)


def test_deck_cli_check_and_help() -> None:
    help_res = subprocess.run(
        [sys.executable, str(DECK_SCRIPTS / "deck.py"), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_res.returncode == 0
    assert "--check" in help_res.stdout

    chk_res = subprocess.run(
        [sys.executable, str(DECK_SCRIPTS / "deck.py"), "--check", str(EXAMPLE_JSON)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert chk_res.returncode == 0


def test_deck_build_optional_pptx(tmp_path: Path) -> None:
    pytest.importorskip("pptx")
    from deck import build

    spec = json.loads(EXAMPLE_JSON.read_text(encoding="utf-8"))
    spec["theme"] = "swiss"
    spec["notes"] = False
    prs = build(spec, EXAMPLE_JSON.parent)
    out = tmp_path / "out.pptx"
    prs.save(out)
    assert out.is_file()
    for slide in prs.slides:
        if slide.has_notes_slide:
            assert slide.notes_slide.notes_text_frame.text == ""
        for shape in slide.shapes:
            if shape.has_text_frame:
                for p in shape.text_frame.paragraphs:
                    for r in p.runs:
                        assert r.font.name != "Calibri"


def test_to_docx_cli_validation(tmp_path: Path) -> None:
    res_help = subprocess.run(
        [sys.executable, str(TO_DOCX), "--help"], capture_output=True, text=True, check=False
    )
    assert res_help.returncode == 0

    pytest.importorskip("pypandoc")
    fake_docx = tmp_path / "a.docx"
    fake_docx.write_text("x", encoding="utf-8")
    res_bad = subprocess.run(
        [sys.executable, str(TO_DOCX), str(fake_docx)], capture_output=True, text=True, check=False
    )
    assert res_bad.returncode == 1
    assert ".md" in res_bad.stderr


def test_papers_cli_validation_and_arxiv_query() -> None:
    res_help = subprocess.run(
        [sys.executable, str(PAPERS), "--help"], capture_output=True, text=True, check=False
    )
    assert res_help.returncode == 0

    res_bad_limit = subprocess.run(
        [sys.executable, str(PAPERS), "attention", "--limit", "500"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_bad_limit.returncode != 0

    res_empty = subprocess.run(
        [sys.executable, str(PAPERS), "   "],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_empty.returncode != 0

    sys.path.insert(0, str(PAPERS.parent))
    import papers  # noqa: E402

    assert papers._format_arxiv_query('ti:"attention is all you need"') == (
        'ti:"attention is all you need"'
    )
