"""Metadata and convention checks for `.claude/skills/*/SKILL.md` and `settings.json`."""

from __future__ import annotations

import json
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


CORE_SKILLS = {
    "brainstorm",
    "code",
    "code-graph",
    "diagnose",
    "ds-playbook",
    "presentation",
    "report",
    "research",
    "spec",
}

AGENTS_DIR = REPO_ROOT / ".claude" / "agents"


def test_all_skills_frontmatter_and_description_length() -> None:
    skill_files = sorted(SKILLS_DIR.glob("*/SKILL.md"))
    assert CORE_SKILLS.issubset({p.parent.name for p in skill_files})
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
    deny = settings["permissions"].get("deny")
    assert isinstance(deny, list)
    assert {"Read(~/.ssh/**)", "Edit(~/.ssh/**)"}.issubset(set(deny))
    assert not any(rule.startswith("Write(") for rule in deny)


def test_ds_playbook_references_and_no_stale_crisp_ml_refs() -> None:
    playbook_dir = SKILLS_DIR / "ds-playbook"
    playbook_skill = playbook_dir / "SKILL.md"
    assert playbook_skill.is_file()
    assert not (SKILLS_DIR / "crisp-ml").exists()

    skill_txt = playbook_skill.read_text(encoding="utf-8")
    fm = _parse_frontmatter(skill_txt)
    assert fm.get("user-invocable") == "false"

    expected_refs = [
        "01-problem-framing.md",
        "02-data-audit.md",
        "03-data-preparation.md",
        "04-modeling.md",
        "05-evaluation-triage.md",
        "06-deployment.md",
        "07-monitoring.md",
        "08-experimentation.md",
    ]
    refs_dir = playbook_dir / "references"
    actual_refs = sorted(p.name for p in refs_dir.glob("*.md"))
    assert actual_refs == expected_refs
    for ref_name in expected_refs:
        assert ref_name in skill_txt, f"{ref_name} missing from ds-playbook/SKILL.md"

    files_to_check = [
        REPO_ROOT / "CLAUDE.md",
        REPO_ROOT / "README.md",
        *sorted(SKILLS_DIR.glob("*/SKILL.md")),
        *sorted(refs_dir.glob("*.md")),
        *sorted(AGENTS_DIR.glob("*.md")),
    ]
    for path in files_to_check:
        text = path.read_text(encoding="utf-8")
        assert "crisp-ml" not in text, f"Stale crisp-ml ref in {path}"
        assert ".agents/" not in text and ".cursor/" not in text, f"Dead agent dir in {path}"


def test_agents_frontmatter_and_readonly_boundaries() -> None:
    agent_files = sorted(AGENTS_DIR.glob("*.md"))
    assert {p.stem for p in agent_files} >= {"data-detective", "ds-reviewer"}
    for path in agent_files:
        txt = path.read_text(encoding="utf-8")
        fm = _parse_frontmatter(txt)
        assert fm.get("name") == path.stem
        desc = fm.get("description", "")
        assert 10 < len(desc) <= 250, f"{path} description is {len(desc)} chars (>250)"
        assert ".agents/" not in txt and ".cursor/" not in txt, f"Dead agent dir in {path}"
        tools = {t.strip() for t in fm.get("tools", "").split(",") if t.strip()}
        disallowed = {t.strip() for t in fm.get("disallowedTools", "").split(",") if t.strip()}
        write_tools = {"Edit", "Write", "NotebookEdit"}
        assert tools.isdisjoint(write_tools), f"{path} grants write tools"
        assert write_tools.issubset(disallowed), f"{path} missing read-only disallowedTools"
