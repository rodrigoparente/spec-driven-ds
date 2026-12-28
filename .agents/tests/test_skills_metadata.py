"""Metadata and convention checks for `.agents/skills/*/SKILL.md`, playbook, and hooks."""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
AGENTS_DIR = REPO_ROOT / ".agents"
SKILLS_DIR = AGENTS_DIR / "skills"
PLAYBOOK_DIR = AGENTS_DIR / "playbook"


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
    "presentation",
    "report",
    "research",
    "review",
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
    "spec-template.md",
    ".claude/agents/",
    ".claude/tools/",
    ".claude/hooks/",
    ".claude/skills/ml-playbook",
    "AskUserQuestion",
    "`diagnose`",
    ".cursor/",
    "plans/",
    "plan-template.md",
)


def test_portable_entrypoints_and_claude_bridge() -> None:
    assert (REPO_ROOT / "AGENTS.md").is_file()
    claude_md = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8").strip()
    assert claude_md == "@AGENTS.md"

    claude_skills = REPO_ROOT / ".claude" / "skills"
    assert claude_skills.is_symlink()
    assert claude_skills.resolve() == SKILLS_DIR.resolve()
    assert not (REPO_ROOT / ".claude" / "agents").exists()
    assert not (REPO_ROOT / ".claude" / "tools").exists()
    assert not (REPO_ROOT / ".claude" / "hooks").exists()
    assert not (REPO_ROOT / ".claude" / "tests").exists()


def test_all_skills_frontmatter_and_description_length() -> None:
    skill_files = sorted(SKILLS_DIR.glob("*/SKILL.md"))
    assert {p.parent.name for p in skill_files} == CORE_SKILLS
    for path in skill_files:
        txt = path.read_text(encoding="utf-8")
        fm = _parse_frontmatter(txt)
        assert fm.get("name") == path.parent.name
        desc = fm.get("description", "")
        assert 10 < len(desc) <= 250, f"{path} description is {len(desc)} chars (>250)"
        assert ".cursor/" not in txt, f"Dead agent dir in {path}"
        if fm.get("user-invocable") != "false":
            headings = [line.strip() for line in txt.splitlines() if line.startswith("## ")]
            assert headings in (
                ["## Process", "## Handoff"],
                ["## Process", "## Standards", "## Handoff"],
            ), f"{path} has non-standard section headings: {headings}"


def test_settings_json_and_agy_hooks_json() -> None:
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    raw = json.dumps(settings)
    assert "MultiEdit" not in raw
    assert "permissions" in settings
    deny = settings["permissions"].get("deny")
    assert isinstance(deny, list)
    assert {"Read(~/.ssh/**)", "Edit(~/.ssh/**)"}.issubset(set(deny))
    assert not any(rule.startswith("Write(") for rule in deny)
    for event_groups in settings["hooks"].values():
        for group in event_groups:
            for hook in group["hooks"]:
                assert ".agents/hooks/" in hook["command"]

    agy_hooks = json.loads((AGENTS_DIR / "hooks.json").read_text(encoding="utf-8"))
    cfg = agy_hooks["ds-workflow-guardrails"]
    for event in ("PreToolUse", "PostToolUse"):
        assert isinstance(cfg[event], list) and cfg[event]
        for group in cfg[event]:
            assert "matcher" in group and isinstance(group["hooks"], list)
            for handler in group["hooks"]:
                script_rel = handler["command"].split()[1]
                assert (AGENTS_DIR / script_rel).is_file(), f"Missing hook {script_rel}"
    assert isinstance(cfg["SessionStart"], list) and cfg["SessionStart"]
    for handler in cfg["SessionStart"]:
        assert "matcher" not in handler and "hooks" not in handler
        script_rel = handler["command"].split()[1]
        assert (AGENTS_DIR / script_rel).is_file(), f"Missing hook {script_rel}"


def test_ml_playbook_references_and_no_stale_refs() -> None:
    playbook_readme = PLAYBOOK_DIR / "README.md"
    assert playbook_readme.is_file()
    assert not (SKILLS_DIR / "ml-playbook").exists()
    assert not (SKILLS_DIR / "ds-playbook").exists()
    assert not (SKILLS_DIR / "crisp-ml").exists()
    assert not (SKILLS_DIR / "diagnose").exists()

    readme_txt = playbook_readme.read_text(encoding="utf-8")
    assert not readme_txt.startswith("---\n"), "Playbook README should not carry skill frontmatter"

    refs_dir = PLAYBOOK_DIR / "references"
    actual_refs = sorted(p.name for p in refs_dir.glob("*.md"))
    assert actual_refs == EXPECTED_PLAYBOOK_CARDS
    for ref_name in EXPECTED_PLAYBOOK_CARDS:
        assert ref_name in readme_txt, f"{ref_name} missing from playbook/README.md"
        card_text = (refs_dir / ref_name).read_text(encoding="utf-8")
        first_line = card_text.splitlines()[0]
        assert first_line.startswith(f"# {ref_name[:2]} — "), (
            f"{ref_name} title `{first_line}` does not match filename prefix"
        )
        for heading in ("## Key Questions", "## Standards & Traps", "## Spec & Checks"):
            assert heading in card_text, f"{ref_name} missing uniform heading `{heading}`"

    this_file = Path(__file__).resolve()
    files_to_check = [
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / "CLAUDE.md",
        REPO_ROOT / "README.md",
        playbook_readme,
        *sorted(refs_dir.glob("*.md")),
        *sorted(SKILLS_DIR.glob("*/SKILL.md")),
        *sorted(SKILLS_DIR.glob("*/references/*.md")),
        *sorted(SKILLS_DIR.glob("*/assets/*.md")),
        *sorted(SKILLS_DIR.glob("code/assets/*.py")),
        *sorted((AGENTS_DIR / "hooks").glob("*.py")),
        *sorted((AGENTS_DIR / "tools").glob("*.py")),
        *(p for p in sorted((AGENTS_DIR / "tests").glob("*.py")) if p != this_file),
    ]
    for path in files_to_check:
        text = path.read_text(encoding="utf-8")
        for token in STALE_TOKENS:
            assert token not in text, f"Stale ref `{token}` in {path}"


def test_review_skill_runs_forked_readonly() -> None:
    review_path = SKILLS_DIR / "review" / "SKILL.md"
    txt = review_path.read_text(encoding="utf-8")
    fm = _parse_frontmatter(txt)
    assert fm.get("context") == "fork"
    assert fm.get("user-invocable") == "true"
    assert "read-only" in fm.get("description", "").lower()
    allowed = {t.strip() for t in fm.get("allowed-tools", "").split(",") if t.strip()}
    assert {"Read", "Grep", "Glob", "Bash"}.issubset(allowed)
    assert not ({"Edit", "Write", "NotebookEdit"} & allowed)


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
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / "CLAUDE.md",
        REPO_ROOT / "README.md",
        PLAYBOOK_DIR / "README.md",
        *sorted((PLAYBOOK_DIR / "references").glob("*.md")),
        *sorted(SKILLS_DIR.glob("*/SKILL.md")),
        *sorted(SKILLS_DIR.glob("*/references/*.md")),
        *sorted(SKILLS_DIR.glob("*/assets/*.md")),
    ]
    root_ref_re = re.compile(r"`(\.(?:agents|claude)/[^`<>*\s]+)`")
    local_ref_re = re.compile(r"`((?:assets|references|scripts)/[^`<>*\s]+)`")
    for doc in docs:
        text = doc.read_text(encoding="utf-8")
        for raw_ref in root_ref_re.findall(text):
            ref = raw_ref.rstrip(".,;:)")
            assert (REPO_ROOT / ref).exists(), f"Broken ref `{ref}` in {doc}"
        if doc.is_relative_to(SKILLS_DIR):
            skill_dir = SKILLS_DIR / doc.relative_to(SKILLS_DIR).parts[0]
            for raw_ref in local_ref_re.findall(text):
                ref = raw_ref.rstrip(".,;:)")
                assert (skill_dir / ref).exists(), f"Broken skill-local ref `{ref}` in {doc}"


def test_brainstorm_references_exist() -> None:
    brainstorm_dir = SKILLS_DIR / "brainstorm"
    refs_dir = brainstorm_dir / "references"
    assert {p.name for p in refs_dir.glob("*.md")} == {"challenge.md"}
    assert not (brainstorm_dir / "assets" / "plan-template.md").exists()
    assert not (brainstorm_dir / "assets").exists()
    skill_text = (brainstorm_dir / "SKILL.md").read_text(encoding="utf-8")
    assert "references/challenge.md" in skill_text


def test_code_and_spec_assets_and_references_exist() -> None:
    code_dir = SKILLS_DIR / "code"
    assert (code_dir / "references" / "notebooks.md").is_file()
    code_skill_text = (code_dir / "SKILL.md").read_text(encoding="utf-8")
    assert "references/notebooks.md" in code_skill_text

    spec_dir = SKILLS_DIR / "spec"
    spec_assets = spec_dir / "assets"
    assert not (spec_assets / "spec-template.md").exists()
    spec_skill_text = (spec_dir / "SKILL.md").read_text(encoding="utf-8")
    for name in ("spec-ds.md", "spec-eng.md"):
        assert (spec_assets / name).is_file()
        assert f"assets/{name}" in spec_skill_text
    assert (spec_assets / "context-template.md").is_file()
    assert "## Roadmap" not in (spec_assets / "context-template.md").read_text(encoding="utf-8")
