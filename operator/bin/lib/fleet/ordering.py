"""Which seats may take an artifact release yet: the ordering rule, once, for skills and bundles.

THE RULE (ADR 0100 W3). An artifact published at commit S (a skills manifest, a
tasks bundle) is written against the code a seat runs, and the only code an
artifact does not carry itself is the seat IMAGE's. So it goes to a seat only
once that seat's image commit is base(S) or descends from it, where

    base(S) = git log -1 --format=%H S -- <image paths>

the last commit at or before S that changed anything the image carries. Image
paths are the substrate list minus its .github/ lines minus the artifact paths,
from :func:`image_patterns` in operator/bin/substrate-paths-changed.py, the same
function deploy.yml's build-seat-image job uses to decide whether a merge builds
an image. So "the image a skills-only merge needs" is the image that merge did
not build: the newest one before it.

Before 2026-10-31 the rule was image commit at or after S itself, which was
sound only while every artifact merge also built an image (operator/skills/** was
an image path). Now a skills-only merge builds none, and waiting for an image at
S would wait for the next unrelated substrate merge.

A seat that already reports a NEWER version of the artifact waits too: promotion
never moves a seat backwards. Waiting is a deferral, never a halt.

A COMMIT MAIN NO LONGER HOLDS. Main's history can be rewritten, and then what was
published before names commits main does not have. Ancestry has no answer for one,
and no answer is not "earlier": :func:`image_follows` orders it against an image of
main by time.
"""

from __future__ import annotations

import importlib.util
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

from . import ids
from .runner import Runner, ToolingError

DETECT_SCRIPT = "operator/bin/substrate-paths-changed.py"
SUBSTRATE_PATHS = ".github/operator-substrate-paths.txt"
ARTIFACT_PATHS = ".github/operator-artifact-paths.txt"


@lru_cache(maxsize=4)
def _detect(repo: str) -> ModuleType:
    path = Path(repo) / DETECT_SCRIPT
    spec = importlib.util.spec_from_file_location("substrate_paths_changed", path)
    if spec is None or spec.loader is None:
        raise ToolingError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def image_pathspecs(repo: Path) -> list[str]:
    """The image path list as git pathspecs, read from ``repo``'s own lists."""
    detect = _detect(str(repo))
    include, exclude = detect.image_patterns(repo / SUBSTRATE_PATHS, repo / ARTIFACT_PATHS)
    return detect.git_pathspecs(include, exclude)


def base_commit(runner: Runner, repo: Path, sha: str) -> str | None:
    """base(S): the last commit at or before ``sha`` touching an image path, or None.

    None when this clone does not hold ``sha`` (the caller defers: never a
    guess), or no commit at or before it touched an image path. Any other git
    failure is a tooling error.
    """
    if not ids.SHA_RE.match(sha or ""):
        return None
    present = runner.run(["git", "-C", str(repo), "cat-file", "-e", f"{sha}^{{commit}}"], timeout=60)
    if present.rc != 0:
        return None
    res = runner.run(
        ["git", "-C", str(repo), "log", "-1", "--format=%H", sha, "--", *image_pathspecs(repo)], timeout=60
    )
    if not res.ok:
        raise ToolingError(f"git log for base({sha[:8]}) failed (rc={res.rc}): {res.text.strip()[-300:]}")
    found = res.stdout.strip()
    return found if ids.SHA_RE.match(found) else None


def stamp(version: str | None) -> str | None:
    """An artifact version's publish time (yyyymmddHHMM), or None when it is not one."""
    return version.split("-", 1)[0] if version and ids.SKILLS_VERSION_RE.match(version) else None


def release_stamp(release: dict[str, Any] | None) -> str | None:
    """A recorded release's publish time, read from its id (``img-``, ``skl-`` or ``bnd-<stamp>-<sha8>``)."""
    return stamp(str((release or {}).get("release_id") or "").partition("-")[2])


def image_follows(
    published: str | None,
    version: str | None,
    image: dict[str, Any] | None,
    at_or_after: Callable[[str, str], bool],
    left_main: Callable[[str], bool],
) -> bool:
    """Whether the image release ``image`` is at or after the artifact ``version`` published at commit ``published``.

    Ancestry decides whenever it can. ``left_main(sha)`` says main's history does
    not hold a commit, and then time decides: the image follows when it was built,
    and its own commit merged (``merged_at``), at or after the artifact was
    published. The merge time because an old commit built again today is still old
    code; only an image of main, because one built off it has no place in that order.
    What neither can tell is no.
    """
    built = (image or {}).get("ss_console_sha")
    if not published or not built:
        return False
    if at_or_after(published, built):
        return True
    if not left_main(published) or left_main(built):
        return False
    theirs, mine = stamp(version), release_stamp(image)
    merged = ids.parse_iso((image or {}).get("merged_at"))
    return bool(theirs and mine and merged and min(mine, merged.strftime("%Y%m%d%H%M")) >= theirs)


def deferrals(
    what: str,
    sha: str | None,
    version: str | None,
    seats: list[str],
    status: dict[str, dict[str, Any]],
    current_of: Callable[[dict[str, Any]], str | None],
    image_sha_of: Callable[[str | None], str | None],
    at_or_after: Callable[[str, str], bool],
    base_of: Callable[[str], str | None],
) -> dict[str, str]:
    """The seats that may not take an artifact published at ``sha`` this tick, with why.

    ``what`` names the artifact in the reasons ("skills", "bundle jobs").
    ``current_of(row)`` is the version a seat's fleet_status row reports now.
    """
    mine = stamp(version)
    out: dict[str, str] = {}
    base: str | None = None
    if sha and ids.SHA_RE.match(sha):
        base = base_of(sha)
    for seat in seats:
        row = status.get(seat) or {}
        current = current_of(row)
        theirs = stamp(current)
        if mine and theirs and theirs > mine:
            out[seat] = f"already runs newer {what} {current}"
            continue
        if not sha or not ids.SHA_RE.match(sha):
            out[seat] = f"the {what} release names no source commit"
            continue
        if not base:
            out[seat] = f"cannot find the image commit the {what} at {sha[:8]} need (base); waiting"
            continue
        image_sha = image_sha_of(row.get("image_ref"))
        if not image_sha:
            out[seat] = (
                f"its image is not a recorded release whose commit this controller holds; the {what} wait for one"
            )
        elif not at_or_after(base, image_sha):
            out[seat] = (
                f"waiting for the image: it runs {image_sha[:8]}, the {what} (written at {sha[:8]}) "
                f"need an image at or after {base[:8]}"
            )
    return out


# -- the bundle floor (2026-11-07) ----------------------------------------------------------
# What an IMAGE needs of a tasks bundle, the mirror of base(S) above: floor(X) is
# the last commit at or before X that changed a bundle path. A bundle built at S
# carries everything X's bundle paths say once S is floor(X) or descends from it.
# The seat image bakes floor(X) and its commit number (Dockerfile
# SMD_BUNDLE_FLOOR_*), the bundle manifest carries its own number
# (scripts/ci-publish-bundle.sh ss_console_seq), and the seat's self-test compares
# the two (operator/templates/tasks-bundle-commit-probe.py). The release tick uses
# floor(X) to point a seat at its bundle before the image boots (bundle_align.py).
BUNDLE_PATHS = ".github/operator-bundle-paths.txt"


def bundle_pathspecs(repo: Path) -> list[str]:
    """The tasks bundle's path list as git pathspecs, read from ``repo``'s own list."""
    detect = _detect(str(repo))
    return detect.git_pathspecs(detect.load_patterns(repo / BUNDLE_PATHS))


def bundle_floor(runner: Runner, repo: Path, sha: str) -> str | None:
    """floor(X): the last commit at or before ``sha`` touching a bundle path, or None.

    None when this clone does not hold ``sha`` or no commit at or before it
    touched a bundle path; any other git failure is a tooling error.
    """
    if not ids.SHA_RE.match(sha or ""):
        return None
    present = runner.run(["git", "-C", str(repo), "cat-file", "-e", f"{sha}^{{commit}}"], timeout=60)
    if present.rc != 0:
        return None
    res = runner.run(
        ["git", "-C", str(repo), "log", "-1", "--format=%H", sha, "--", *bundle_pathspecs(repo)], timeout=60
    )
    if not res.ok:
        raise ToolingError(f"git log for floor({sha[:8]}) failed (rc={res.rc}): {res.text.strip()[-300:]}")
    found = res.stdout.strip()
    return found if ids.SHA_RE.match(found) else None


def commit_seq(runner: Runner, repo: Path, sha: str) -> int:
    """How many commits ``sha`` has, itself included: a number that grows along every ancestry line.

    A descendant always counts more than its ancestor, so on main's single line
    two commits compare by it without git, which is how a seat (no git) orders
    its bundle against its image. A shallow clone counts only what it fetched, so
    it is refused rather than answered low.
    """
    if not ids.SHA_RE.match(sha or ""):
        raise ToolingError(f"commit_seq needs a 40-hex commit, not {sha!r}")
    shallow = runner.run(["git", "-C", str(repo), "rev-parse", "--is-shallow-repository"], timeout=60)
    if not shallow.ok or shallow.stdout.strip() != "false":
        raise ToolingError(f"{repo} is a shallow clone (or unreadable): it cannot count {sha[:8]}'s history")
    res = runner.run(["git", "-C", str(repo), "rev-list", "--count", sha], timeout=60)
    count = res.stdout.strip()
    if not res.ok or not count.isdigit() or int(count) < 1:
        raise ToolingError(f"git rev-list --count {sha[:8]} failed (rc={res.rc}): {res.text.strip()[-300:]}")
    return int(count)
