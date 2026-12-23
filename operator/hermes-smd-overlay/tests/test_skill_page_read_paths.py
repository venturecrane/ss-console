"""Every skill page names a skill file at the copy a skills release refreshes.

THE DEFECT. The router told the model to ``read_file`` other skills at
``/app/skills/<slug>/SKILL.md``. That is the image's copy, which a skills-only
release never refreshes (a skills-only merge builds no image), and which carries
no spec stamp. A seat on an older image read older drafting and chronology
procedures than the release it reported.

THE FIX. A page writes ``<<SKILLS_DIR>>/<slug>/...``, and
``translate._install_persona_skills`` fills the token with the directory it just
wrote. A skills release runs that same function (``sync.refresh_profiles``), so
the filled path is the copy the release refreshes.

This test runs the release's own refresh over every skill in the repo and reads
the pages it wrote. The location it accepts is the one the refresh wrote to, not
a typed path: any other skills root named in a page fails.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import yaml

from bootstrap import translate
from shared import skill_pages
from skills_applier import sync

REPO_SKILLS = Path(__file__).resolve().parents[2] / "skills"
#: An absolute path naming a skills root and an entry under it: ``<root>/skills/<x>/``.
_SKILL_PATH = re.compile(r"(/[^\s`'\"()\[\]]*?/skills)/[^\s/`'\")]+/")


def _released_profile(tmp_path: Path, catalog_src: Path, monkeypatch) -> Path:
    """Run a skills release's profile refresh over ``catalog_src``; return the
    skills directory it refreshed for the one persona that enables every skill."""
    home = tmp_path / "home"
    shutil.copytree(catalog_src, home / "skills", ignore=shutil.ignore_patterns("__pycache__"))
    names = sorted(p.name for p in (home / "skills").iterdir() if (p / "SKILL.md").is_file())
    (home / "profiles" / "p").mkdir(parents=True)
    cfg = tmp_path / "customer.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {"personas": [{"slug": "p", "skills": [{"name": n, "enabled": True} for n in names]}]}
        )
    )
    monkeypatch.delenv("SMD_SPEC_DIR", raising=False)
    assert sync.refresh_profiles(home, cfg) == ["p"]
    return home / "profiles" / "p" / "skills"


def _pages(root: Path) -> list[Path]:
    return [
        p
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.is_symlink() and p.suffix in skill_pages.PAGE_SUFFIXES
    ]


def _stray_roots(refreshed: Path) -> list[str]:
    """Each page path that names a skills root other than the refreshed one."""
    bad = []
    for page in _pages(refreshed):
        text = page.read_text(encoding="utf-8", errors="replace")
        if skill_pages.SKILLS_DIR_TOKEN in text:
            bad.append(f"{page.relative_to(refreshed)}: unfilled {skill_pages.SKILLS_DIR_TOKEN}")
        for root in _SKILL_PATH.findall(text):
            if root != str(refreshed):
                bad.append(f"{page.relative_to(refreshed)}: {root}")
    return bad


def test_every_repo_skill_page_names_the_refreshed_copy(tmp_path, monkeypatch):
    refreshed = _released_profile(tmp_path, REPO_SKILLS, monkeypatch)
    assert _stray_roots(refreshed) == []
    # It measured something: the router names other skills' files, filled with
    # the refreshed directory.
    router = (refreshed / "matter-inbox-router" / "SKILL.md").read_text(encoding="utf-8")
    assert f"{refreshed}/demand-letter-drafter/SKILL.md" in router
    assert f"{refreshed}/matter-records/SKILL.md" in router


def test_an_image_path_in_a_page_fails(tmp_path, monkeypatch):
    """A variation the fix was not built from: a new skill, a references page,
    an image path and a catalog path. The check must catch both."""
    src = tmp_path / "src"
    for name, files in {
        "alpha": {"SKILL.md": "Read `<<SKILLS_DIR>>/beta/references/notes.md` first."},
        "beta": {
            "SKILL.md": "body",
            "references/notes.md": "Then `/app/skills/alpha/SKILL.md` and /opt/data/skills/alpha/x.yaml",
        },
    }.items():
        for rel, body in files.items():
            (src / name / rel).parent.mkdir(parents=True, exist_ok=True)
            (src / name / rel).write_text(body)
    refreshed = _released_profile(tmp_path, src, monkeypatch)
    alpha = (refreshed / "alpha" / "SKILL.md").read_text()
    assert f"`{refreshed}/beta/references/notes.md`" in alpha
    assert sorted(_stray_roots(refreshed)) == [
        "beta/references/notes.md: /app/skills",
        "beta/references/notes.md: /opt/data/skills",
    ]


def test_the_token_is_filled_again_after_every_copy(tmp_path):
    """copytree restores the catalog's unfilled page on each boot and release."""
    catalog = tmp_path / "catalog"
    (catalog / "alpha").mkdir(parents=True)
    (catalog / "alpha" / "SKILL.md").write_text("see <<SKILLS_DIR>>/alpha/SKILL.md\n")
    persona = {"slug": "p", "skills": [{"name": "alpha", "enabled": True}]}
    profile = tmp_path / "profiles" / "p"
    for _ in range(2):
        translate._install_persona_skills(persona, profile, catalog)
        assert (profile / "skills" / "alpha" / "SKILL.md").read_text() == (
            f"see {profile / 'skills'}/alpha/SKILL.md\n"
        )
    assert "<<SKILLS_DIR>>" in (catalog / "alpha" / "SKILL.md").read_text()
