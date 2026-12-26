"""Metadata and convention checks for `.claude/skills/*/SKILL.md`, agents, and `settings.json`."""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = REPO_ROOT / ".claude" / "skills"
AGENTS_DIR = REPO_ROOT / ".claude" / "agents"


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
    "ml-playbook",
    "presentation",
    "report",
    "research",
    "spec",
}

EXPECTED_PLAYBOOK_CARDS = [
    "01-problem-framing.md",
    "02-data-audit.md",
    "03-data-preparation.md",
    "04-modeling.md",
    "05-evaluation-triage.md",
    "06-experimentation.md",
    "07-system-design.md",
    "08-reliability-delivery.md",
    "09-observability-maintenance.md",
]

STALE_TOKENS = (
    "crisp-ml",
    "ds-playbook",
    "data-detective",
    "ds-reviewer",
    "ds-hat.md",
    "mle-hat.md",
    ".agents/",
    ".cursor/",
)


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


def test_ml_playbook_references_and_no_stale_refs() -> None:
    playbook_dir = SKILLS_DIR / "ml-playbook"
    playbook_skill = playbook_dir / "SKILL.md"
    assert playbook_skill.is_file()
    assert not (SKILLS_DIR / "ds-playbook").exists()
    assert not (SKILLS_DIR / "crisp-ml").exists()

    skill_txt = playbook_skill.read_text(encoding="utf-8")
    fm = _parse_frontmatter(skill_txt)
    assert fm.get("user-invocable") == "false"

    refs_dir = playbook_dir / "references"
    actual_refs = sorted(p.name for p in refs_dir.glob("*.md"))
    assert actual_refs == EXPECTED_PLAYBOOK_CARDS
    for ref_name in EXPECTED_PLAYBOOK_CARDS:
        assert ref_name in skill_txt, f"{ref_name} missing from ml-playbook/SKILL.md"
        card_text = (refs_dir / ref_name).read_text(encoding="utf-8")
        first_line = card_text.splitlines()[0]
        assert first_line.startswith(f"# {ref_name[:2]} — "), (
            f"{ref_name} title `{first_line}` does not match filename prefix"
        )
        for heading in ("## Key Questions", "## Standards & Traps", "## Spec & Checks"):
            assert heading in card_text, f"{ref_name} missing uniform heading `{heading}`"

    this_file = Path(__file__).resolve()
    files_to_check = [
        REPO_ROOT / "CLAUDE.md",
        REPO_ROOT / "README.md",
        *sorted(SKILLS_DIR.glob("*/SKILL.md")),
        *sorted(SKILLS_DIR.glob("*/references/*.md")),
        *sorted(SKILLS_DIR.glob("*/assets/*.md")),
        *sorted(SKILLS_DIR.glob("code/assets/*.py")),
        *sorted(AGENTS_DIR.glob("*.md")),
        *sorted((REPO_ROOT / ".claude" / "hooks").glob("*.py")),
        *sorted((REPO_ROOT / ".claude" / "tools").glob("*.py")),
        *(p for p in sorted((REPO_ROOT / ".claude" / "tests").glob("*.py")) if p != this_file),
    ]
    for path in files_to_check:
        text = path.read_text(encoding="utf-8")
        for token in STALE_TOKENS:
            assert token not in text, f"Stale ref `{token}` in {path}"


def test_agents_frontmatter_and_readonly_boundaries() -> None:
    agent_files = sorted(AGENTS_DIR.glob("*.md"))
    assert {p.stem for p in agent_files} == {"reviewer"}
    for path in agent_files:
        txt = path.read_text(encoding="utf-8")
        fm = _parse_frontmatter(txt)
        assert fm.get("name") == path.stem
        desc = fm.get("description", "")
        assert 10 < len(desc) <= 250, f"{path} description is {len(desc)} chars (>250)"
        assert fm.get("model") == "inherit", f"{path} model should be inherit"
        tools = {t.strip() for t in fm.get("tools", "").split(",") if t.strip()}
        disallowed = {t.strip() for t in fm.get("disallowedTools", "").split(",") if t.strip()}
        write_tools = {"Edit", "Write", "NotebookEdit"}
        assert tools.isdisjoint(write_tools), f"{path} grants write tools"
        assert write_tools.issubset(disallowed), f"{path} missing read-only disallowedTools"
        for heading in ("## Inputs", "## Rules & Boundaries", "## Review Axes", "## Output Format"):
            assert heading in txt, f"{path} missing {heading}"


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
        *sorted(SKILLS_DIR.glob("*/assets/*.md")),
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
    claude_md = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "`reviewer`" in claude_md
    assert ".claude/agents/reviewer.md" in claude_md
    for skill in ("code", "spec", "report"):
        skill_text = (SKILLS_DIR / skill / "SKILL.md").read_text(encoding="utf-8")
        assert ".claude/agents/reviewer.md" in skill_text, (
            f"Skill `{skill}` does not reference `.claude/agents/reviewer.md`"
        )


def test_brainstorm_references_exist() -> None:
    brainstorm_dir = SKILLS_DIR / "brainstorm"
    refs_dir = brainstorm_dir / "references"
    assert {p.name for p in refs_dir.glob("*.md")} == {"challenge.md"}
    skill_text = (brainstorm_dir / "SKILL.md").read_text(encoding="utf-8")
    assert "references/challenge.md" in skill_text
