"""Never put a seat back on an image that lacks what the skills it is pointed at need.

A skills release asks whether the seat's image provides what its skills name (skills.py). An image release did not
ask the other way round, so a seat put back by hand on an earlier image kept the later skills: their scheduled runs
sent the broker verbs it did not know, and the firm's list and offer watch did not start, with nothing said (found in
review, 2026-12-30).

An ordinary release is never held here. It brings the image before the skills, so its image carries the commit the
seat's skills were published at, and what those skills name that it no longer has was taken out on purpose, with the
skills that follow it. Only an image WITHOUT that commit is asked. When main's history was rewritten after the skills
were published, no image of main carries their commit, and the publish times say which came first
(ordering.image_follows). The automatic way back after a failed self-test does not ask either: it returns the seat to
the image it ran those same skills on.
"""

from __future__ import annotations

from typing import Any, Callable

from . import ids, ordering
from .d1 import FleetStore
from .r2 import R2, pointer_key, skills_manifest_key
from .skills import capabilities_of, unmet_needs

#: How far back the skills to go back to are looked for. Images and bundles share the table.
RELEASES_READ = 200


def refusal(
    store: FleetStore,
    r2: R2,
    at_or_after: Callable[[str, str], bool],
    left_main: Callable[[str], bool],
    seat: str,
    image: str,
) -> str:
    """Why ``seat`` must not be put on ``image`` while it is pointed at its present skills ("" when it may)."""
    pointer = r2.get_json(pointer_key(seat))
    if not pointer:  # it runs the skills its image carries
        return ""
    version, manifest = pointer.get("version"), r2.get_json(str(pointer.get("manifest_key")))
    if manifest is None:
        return f"it cannot be told what the seat's skills ({version}) need: their manifest is not in the store"
    release = store.release_for_image(image)
    if ordering.image_follows(manifest.get("source_sha"), version, release, at_or_after, left_main):
        return ""
    caps, where = capabilities_of(store, r2, image)
    if caps is None:
        return f"it cannot be told whether image {image} has what the seat's skills ({version}) need ({where})"
    missing = unmet_needs(manifest, caps)
    if not missing:
        return ""
    return (
        f"image {image} lacks what the seat's skills ({version}) need: {'; '.join(missing[:12])}. The skills must go "
        f"back first: fleet release --skills {_before(store, r2, version, caps)} --only {seat}, then do this again"
    )


def _before(store: FleetStore, r2: R2, version: Any, caps: dict[str, Any]) -> str:
    """The newest skills published before ``version`` that an image with ``caps`` can run."""
    now = ordering.stamp(version) or ""
    earlier = [
        str(v)
        for rel in store.recent_releases(RELEASES_READ)
        if rel.get("kind") == "skills" and (ordering.stamp(v := rel.get("skills_version")) or now) < now
    ]
    for found in sorted(earlier, reverse=True):
        manifest = r2.get_json(skills_manifest_key(ids.skills_version(found)))
        if manifest is not None and not unmet_needs(manifest, caps):
            return found
    return "<the version before; fleet releases lists them>"
