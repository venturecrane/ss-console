"""Every skill page names a skill file at the copy a skills release refreshes.

THE DEFECT. The router told the model to ``read_file`` other skills at
``/app/skills/<slug>/SKILL.md``. That is the image's copy, which a skills-only
release never refreshes (a skills-only merge builds no image), and which carries
no spec stamp. A seat on an older image read older drafting and chronology
procedures than the release it reported.

THE FIX. A page writes ``<<SKILLS_DIR>>/<slug>/...``, and install
(``shared.skill_pages.install_skill``, called by
``translate._install_persona_skills``) writes it filled with the directory it
copies into. A skills release runs that same function (``sync.refresh_profiles``),
so the filled path is the copy the release refreshes.

This test runs the release's own refresh over every skill in the repo and reads
EVERY file it wrote, whatever its kind: no file may keep the token, and no page
may name a skills root other than the one the refresh wrote to (a location read
from what the code wrote, never typed). The one exemption is Python a skill runs
on the seat: it resolves its own files (``skill_helpers.py`` looks in the volume,
then the image) and is not text the model is told to read.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import pytest
import yaml
from core.caretaker import skills_volume as sync

from shared import skill_pages

REPO_SKILLS = Path(__file__).resolve().parents[2] / "skills"
#: An absolute path naming a skills root and an entry under it: ``<root>/skills/<x>/``.
_SKILL_PATH = re.compile(r"(/[^\s`'\"()\[\]]*?/skills)/[^\s/`'\")]+/")
#: Code a skill runs on the seat, which picks its own path (see the docstring).
_CODE = ".py"


def _customer(tmp_path: Path, slugs: dict[str, list[str]]) -> Path:
    cfg = tmp_path / "customer.yaml"
    cfg.write_text(
        yaml.safe_dump(
            {
                "personas": [
                    {"slug": slug, "skills": [{"name": n, "enabled": True} for n in names]}
                    for slug, names in slugs.items()
                ]
            }
        )
    )
    return cfg


def _released_home(tmp_path: Path, catalog_src: Path, personas: tuple[str, ...] = ("p",)) -> Path:
    """Seed a hermes home with ``catalog_src`` and one profile per persona, each
    enabling every skill; return the home."""
    home = tmp_path / "home"
    shutil.copytree(catalog_src, home / "skills", ignore=shutil.ignore_patterns("__pycache__"))
    for slug in personas:
        (home / "profiles" / slug).mkdir(parents=True)
    return home


def _all_skills(home: Path) -> list[str]:
    return sorted(p.name for p in (home / "skills").iterdir() if (p / "SKILL.md").is_file())


def _strays(refreshed: Path) -> list[str]:
    """Each file that keeps the token, or names a skills root but the refreshed one."""
    bad = []
    for path in sorted(refreshed.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        data = path.read_bytes()
        rel = path.relative_to(refreshed)
        if skill_pages.SKILLS_DIR_TOKEN.encode() in data:
            bad.append(f"{rel}: unfilled")
        if path.suffix == _CODE:
            continue
        for root in _SKILL_PATH.findall(data.decode("utf-8", errors="replace")):
            if root != str(refreshed):
                bad.append(f"{rel}: {root}")
    return bad


@pytest.fixture(autouse=True)
def _no_spec_dir(monkeypatch):
    monkeypatch.delenv("SMD_SPEC_DIR", raising=False)


def test_every_repo_skill_file_names_the_refreshed_copy(tmp_path):
    home = _released_home(tmp_path, REPO_SKILLS)
    cfg = _customer(tmp_path, {"p": _all_skills(home)})
    assert sync.refresh_profiles(home, cfg) == ["p"]
    refreshed = home / "profiles" / "p" / "skills"
    assert _strays(refreshed) == []
    assert sync.unfilled_profile_pages(home) == []
    # It measured something: the router names other skills' files, and a yaml
    # page held the token too, each filled with the refreshed directory.
    router = (refreshed / "matter-inbox-router" / "SKILL.md").read_text(encoding="utf-8")
    assert f"{refreshed}/demand-letter-drafter/SKILL.md" in router
    assert f"{refreshed}/document-drafter/SKILL.md" in router
    curriculum = refreshed / "rep-training" / "references" / "curriculum.yaml"
    assert f"{refreshed}/product-guide/references/" in curriculum.read_text(encoding="utf-8")


def test_a_variation_the_fix_was_not_built_from(tmp_path):
    """A new two-skill catalog, two personas, the token in a page of every kind
    (markdown, yaml, plain text, a non-UTF-8 file), an image path and a catalog
    path: every token is filled per persona, and both stray roots are caught."""
    src = tmp_path / "src"
    files: dict[str, bytes] = {
        "alpha/SKILL.md": b"Read `<<SKILLS_DIR>>/beta/references/notes.md` first.",
        "alpha/references/table.yaml": b"see: <<SKILLS_DIR>>/beta/SKILL.md\n",
        "alpha/references/notes.txt": b"<<SKILLS_DIR>>/beta/x\n",
        "alpha/references/latin1.md": "caf\u00e9 <<SKILLS_DIR>>/beta/y\n".encode("latin-1"),
        "beta/SKILL.md": b"body",
        "beta/references/notes.md": b"Then `/app/skills/alpha/SKILL.md` and /opt/data/skills/alpha/x.yaml",
    }
    for rel, body in files.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_bytes(body)
    os.chmod(src / "alpha" / "references" / "notes.txt", 0o640)
    home = _released_home(tmp_path, src, ("p", "q"))
    assert sync.refresh_profiles(
        home, _customer(tmp_path, {"p": ["alpha", "beta"], "q": ["alpha", "beta"]})
    ) == [
        "p",
        "q",
    ]
    for slug in ("p", "q"):
        refreshed = home / "profiles" / slug / "skills"
        root = str(refreshed).encode()
        for rel in ("alpha/SKILL.md", "alpha/references/table.yaml", "alpha/references/notes.txt"):
            assert root + b"/beta/" in (refreshed / rel).read_bytes(), rel
        assert (refreshed / "alpha/references/latin1.md").read_bytes() == (
            "caf\u00e9 ".encode("latin-1") + root + b"/beta/y\n"
        )
        # A filled page keeps the catalog file's mode, as a plain copy would.
        assert os.stat(refreshed / "alpha/references/notes.txt").st_mode & 0o777 == 0o640
        assert sorted(_strays(refreshed)) == [
            "beta/references/notes.md: /app/skills",
            "beta/references/notes.md: /opt/data/skills",
        ]


def test_the_persona_copy_never_holds_an_unfilled_page(tmp_path, monkeypatch):
    """Each token file is written filled in one replace, in place of the plain
    copy, so an email turn reading mid-release never sees the token; and a
    second install over the first leaves it filled."""
    catalog = tmp_path / "catalog"
    (catalog / "alpha").mkdir(parents=True)
    (catalog / "alpha" / "SKILL.md").write_text("see <<SKILLS_DIR>>/alpha/SKILL.md\n")
    dest = tmp_path / "profiles" / "p" / "skills"
    seen: list[bytes] = []
    real_replace = os.replace

    def watching_replace(a, b):
        seen.append(Path(a).read_bytes())
        real_replace(a, b)

    monkeypatch.setattr(os, "replace", watching_replace)
    for _ in range(2):
        skill_pages.install_skill(catalog / "alpha", dest / "alpha", dest, "")
        assert (dest / "alpha" / "SKILL.md").read_text() == f"see {dest}/alpha/SKILL.md\n"
    assert seen and all(b"<<SKILLS_DIR>>" not in data for data in seen)
    assert "<<SKILLS_DIR>>" in (catalog / "alpha" / "SKILL.md").read_text()


def test_a_release_with_an_unfilled_page_fails(tmp_path):
    """The skills release exits 1 (the applier keeps the previous version and
    retries) when a persona file still holds the token after the refresh."""
    src = tmp_path / "src"
    (src / "alpha").mkdir(parents=True)
    (src / "alpha" / "SKILL.md").write_text("see <<SKILLS_DIR>>/alpha/SKILL.md\n")
    home = _released_home(tmp_path, src)
    cfg = _customer(tmp_path, {"p": ["alpha"]})
    args = [
        "--source",
        str(src),
        "--dest",
        str(home / "skills"),
        "--enabled-skills-from",
        str(cfg),
        "--refresh-profiles",
        str(home),
        "--allow-root",
    ]
    assert sync.main(args) == 0
    stray = home / "profiles" / "p" / "skills" / "alpha" / "left.md"
    stray.write_text("<<SKILLS_DIR>>/alpha\n")  # a page left unfilled (an older install)
    (home / "profiles" / "p" / "skills" / "builtin").mkdir()
    (home / "profiles" / "p" / "skills" / "builtin" / "kept.md").write_text("<<SKILLS_DIR>>\n")
    assert sync.unfilled_profile_pages(home) == [
        stray,
        home / "profiles" / "p" / "skills" / "builtin" / "kept.md",
    ]
    assert sync.main(args) == 1


def test_a_profile_that_fails_to_refresh_with_no_unfilled_page_still_releases(
    tmp_path, monkeypatch
):
    """As before this change: one persona failing is logged and the release goes
    current. Its previous pages hold no token, so only an unfilled page fails it."""
    src = tmp_path / "src"
    (src / "alpha").mkdir(parents=True)
    (src / "alpha" / "SKILL.md").write_text("see <<SKILLS_DIR>>/alpha/SKILL.md\n")
    home = _released_home(tmp_path, src)
    cfg = _customer(tmp_path, {"p": ["alpha"]})
    args = ["--source", str(src), "--dest", str(home / "skills"), "--enabled-skills-from", str(cfg)]
    args += ["--refresh-profiles", str(home), "--allow-root"]
    assert sync.main(args) == 0

    def boom(*_a, **_k):
        raise OSError("disk full")

    from bootstrap import translate

    monkeypatch.setattr(translate, "_install_skill", boom)
    assert sync.refresh_profiles(home, cfg) == []
    assert sync.main(args) == 0
    (home / "profiles" / "p" / "skills" / "alpha" / "left.md").write_text("<<SKILLS_DIR>>\n")
    assert sync.main(args) == 1
