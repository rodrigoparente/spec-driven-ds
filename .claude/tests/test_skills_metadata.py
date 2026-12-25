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


def test_skill_frontmatter_envelope_and_trigger_descriptions() -> None:
    for path in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        fm = _parse_frontmatter(path.read_text(encoding="utf-8"))
        invocable = fm.get("user-invocable")
        assert invocable in {"true", "false"}, f"{path} missing explicit user-invocable flag"
        desc = fm.get("description", "")
        assert "Not for" in desc, f"{path} description missing 'Not for' boundary"
        if invocable == "true":
            assert fm.get("argument-hint"), f"{path} missing argument-hint"
            assert "Use " in desc, f"{path} description missing 'Use ' trigger"


def test_internal_path_references_resolve() -> None:
    docs = [
        REPO_ROOT / "CLAUDE.md",
        REPO_ROOT / "README.md",
        *sorted(AGENTS_DIR.glob("*.md")),
        *sorted(SKILLS_DIR.glob("*/SKILL.md")),
        *sorted(SKILLS_DIR.glob("*/references/*.md")),
    ]
    claude_ref_re = re.compile(r"`(\.claude/[^`<>*\s]+)`")
    local_ref_re = re.compile(r"`((?:assets|references|scripts)/[^`<>*\s]+)`")
    for doc in docs:
        text = doc.read_text(encoding="utf-8")
        for raw_ref in claude_ref_re.findall(text):
            ref = raw_ref.rstrip(".,;:)")
            assert (REPO_ROOT / ref).exists(), f"Broken ref `{ref}` in {doc}"
        if doc.is_relative_to(SKILLS_DIR):
            skill_dir = SKILLS_DIR / doc.relative_to(SKILLS_DIR).parts[0]
            for raw_ref in local_ref_re.findall(text):
                ref = raw_ref.rstrip(".,;:)")
                assert (skill_dir / ref).exists(), f"Broken skill-local ref `{ref}` in {doc}"


def test_subagents_are_wired_into_calling_skills() -> None:
    callers = {
        "data-detective": {"brainstorm", "spec"},
        "ds-reviewer": {"code", "spec", "report"},
    }
    claude_md = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    for agent, skills in callers.items():
        agent_path = AGENTS_DIR / f"{agent}.md"
        assert agent_path.is_file(), f"Missing agent {agent_path}"
        assert f"`{agent}`" in claude_md, f"Agent `{agent}` missing from CLAUDE.md"
        agent_text = agent_path.read_text(encoding="utf-8")
        fm = _parse_frontmatter(agent_text)
        assert fm.get("model") == "inherit", f"{agent_path} model should be inherit"
        for heading in ("## Inputs", "## Rules & Boundaries", "## Output Format"):
            assert heading in agent_text, f"{agent_path} missing {heading}"
        for skill in skills:
            skill_text = (SKILLS_DIR / skill / "SKILL.md").read_text(encoding="utf-8")
            assert f".claude/agents/{agent}.md" in skill_text, (
                f"Skill `{skill}` does not reference `.claude/agents/{agent}.md`"
            )


def test_brainstorm_lenses_exist() -> None:
    brainstorm_dir = SKILLS_DIR / "brainstorm"
    refs_dir = brainstorm_dir / "references"
    expected = [
        "challenge.md",
        "lens-analysis.md",
        "lens-modeling.md",
        "lens-experiment.md",
        "lens-pipeline.md",
        "lens-serving.md",
        "lens-fix.md",
    ]
    skill_text = (brainstorm_dir / "SKILL.md").read_text(encoding="utf-8")
    for name in expected:
        assert (refs_dir / name).is_file(), f"Missing brainstorm reference {name}"
        assert f"references/{name}" in skill_text, (
            f"brainstorm/SKILL.md does not reference references/{name}"
        )
