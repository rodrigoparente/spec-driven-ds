"""Metadata and convention checks for `.claude/skills/*/SKILL.md` and `settings.json`."""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = REPO_ROOT / ".claude" / "skills"


def _parse_frontmatter(text: str) -> dict[str, str]:
    assert text.startswith("---\n"), "Missing YAML frontmatter opening"
    end = text.index("\n---\n", 4)
    block = text[4:end]
    out: dict[str, str] = {}
    for line in block.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def test_all_skills_frontmatter_and_description_length() -> None:
    skill_files = sorted(SKILLS_DIR.glob("*/SKILL.md"))
    assert len(skill_files) == 8
    for path in skill_files:
        txt = path.read_text(encoding="utf-8")
        fm = _parse_frontmatter(txt)
        assert fm.get("name") == path.parent.name
        desc = fm.get("description", "")
        assert 10 < len(desc) <= 250, f"{path} description is {len(desc)} chars (>250)"
        assert ".agents/" not in txt and ".cursor/" not in txt, f"Dead agent dir in {path}"
        if fm.get("user-invocable") != "false":
            assert "## Process" in txt, f"{path} missing ## Process"
            assert "## Handoff" in txt, f"{path} missing ## Handoff"


def test_settings_json_no_multiedit_and_has_permissions() -> None:
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    raw = json.dumps(settings)
    assert "MultiEdit" not in raw
    assert "permissions" in settings
    assert isinstance(settings["permissions"].get("deny"), list)
    assert len(settings["permissions"]["deny"]) > 0
    assert not re.search(r"MultiEdit", raw)
