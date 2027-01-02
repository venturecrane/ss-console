"""Install one skill into a persona's own skills directory: the copy, its pages'
``<<SKILLS_DIR>>`` filled with that directory as each file is written, and the
spec stamp.

WHY THE TOKEN. A page that tells the model to ``read_file`` another skill's file
used to name ``/app/skills/<slug>/...``: the image's copy, which a skills-only
release never refreshes (a skills-only merge builds no image) and which carries
no spec stamp. A seat on an older image read older procedures than the release
it reported. The persona's own copy, ``<profile home>/skills``, is the
one boot and release both write (``bootstrap.translate._install_persona_skills``,
which ``skills_applier.sync.refresh_profiles`` calls), but its path holds the
persona slug, which the shared catalog page cannot know. So a page writes
``<<SKILLS_DIR>>/<slug>/...`` and install fills it with the directory it writes
into. The same token names the directory in translate's handoff prompt.

FILLED AS IT IS COPIED, NEVER AFTER. A file that holds the token is written
filled, atomically (``write_if_changed``: a temp file and ``os.replace``), in
place of the plain copy, so the persona copy never holds an unfilled page, even
mid-release while an email turn reads it. The fill works on bytes, so every file
kind is filled and no encoding can make it skip one. ``unfilled_files`` is the
check that it held: the skills release fails on any hit
(``skills_applier.sync.main``), and the seat check list asserts it at boot and
hourly (``operator/templates/seat-checks.sh``, step 6f).
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

from core.knowledge_base.spec_stamp import stamp_skill_md, write_if_changed

#: Written in a skill page wherever it names another skill's file.
SKILLS_DIR_TOKEN = "<<SKILLS_DIR>>"
_TOKEN = SKILLS_DIR_TOKEN.encode()
#: Bound once, as ``copytree`` binds its default: a skill install is not a
#: staged-script write (``test_a_managed_jobs_script_is_staged_exactly_once``).
_copy2 = shutil.copy2


def _filling_copier(skills_root: Path) -> Callable[[str, str], str]:
    """A ``copytree`` copy function that writes the token filled with ``skills_root``."""
    filled = str(skills_root).encode()

    def copy(src: str, dst: str) -> str:
        data = Path(src).read_bytes()
        if _TOKEN not in data:
            return _copy2(src, dst)
        write_if_changed(Path(dst), data.replace(_TOKEN, filled))
        shutil.copystat(src, dst)
        return dst

    return copy


def install_skill(src: Path, dest: Path, skills_root: Path, spec_block: str) -> None:
    """Copy one catalog skill into ``dest`` (under ``skills_root``), filled, then stamp it.

    ``dirs_exist_ok`` refreshes the body in place so a catalog update lands
    without churning unrelated builtin dirs. The stamp goes on AFTER the copy,
    because the copy restores the catalog's unstamped SKILL.md each time, which
    is also why the stamp replaces rather than appends.
    """
    shutil.copytree(src, dest, dirs_exist_ok=True, copy_function=_filling_copier(skills_root))
    stamp_skill_md(dest / "SKILL.md", spec_block)


def unfilled_files(root: Path) -> list[Path]:
    """Every file under ``root`` that still holds the token, or cannot be read to
    show it does not: either way a page may name a path no copy has."""
    found = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            if _TOKEN in path.read_bytes():
                found.append(path)
        except OSError:
            found.append(path)
    return found
