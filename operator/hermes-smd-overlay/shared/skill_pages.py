"""What an installed skill copy gets after the copy: the spec stamp, and its
pages' ``<<SKILLS_DIR>>`` filled with the directory the copy went into.

WHY THE TOKEN. A page that tells the model to ``read_file`` another skill's file
used to name ``/app/skills/<slug>/...``: the image's copy, which a skills-only
release never refreshes (a skills-only merge builds no image) and which carries
no spec stamp. A seat on an older image read older procedures than the release
it reported. The persona's own copy, ``/opt/data/profiles/<p>/skills``, is the
one boot and release both write (``bootstrap.translate._install_persona_skills``,
which ``skills_applier.sync.refresh_profiles`` calls), but its path holds the
persona slug, which the shared catalog page cannot know. So a page writes
``<<SKILLS_DIR>>/<slug>/...`` and install fills it with the directory it just
wrote. The same token names the directory in translate's handoff prompt.
"""

from __future__ import annotations

from pathlib import Path

from shared.spec_stamp import stamp_skill_md

#: Written in a skill page wherever it names another skill's file.
SKILLS_DIR_TOKEN = "<<SKILLS_DIR>>"
#: The page kinds in a skill directory the model reads, where the token is filled.
PAGE_SUFFIXES = (".md", ".yaml", ".yml")


def fill_skills_dir_token(skill_dir: Path, skills_root: Path) -> int:
    """Write ``skills_root`` in place of :data:`SKILLS_DIR_TOKEN` in one installed
    skill's pages. Returns the number of files changed. Must run after every
    copy, because the copy restores the catalog's unfilled page each time."""
    changed = 0
    for page in sorted(skill_dir.rglob("*")):
        if page.is_symlink() or not page.is_file() or page.suffix not in PAGE_SUFFIXES:
            continue
        try:
            text = page.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if SKILLS_DIR_TOKEN in text:
            page.write_text(text.replace(SKILLS_DIR_TOKEN, str(skills_root)), encoding="utf-8")
            changed += 1
    return changed


def finish_installed_skill(skill_dir: Path, skills_root: Path, spec_block: str) -> None:
    """Stamp a just-copied skill's ``SKILL.md`` and fill its pages' token."""
    stamp_skill_md(skill_dir / "SKILL.md", spec_block)
    fill_skills_dir_token(skill_dir, skills_root)
