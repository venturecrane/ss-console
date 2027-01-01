"""The seat volume's layout epoch, recorded per image release (migration 0150).

``operator/fleet/volume-epoch`` holds one integer: the layout of /opt/data the
image's boot expects. A boot on epoch N moves an epoch N-1 volume forward; an
image of a LOWER epoch does not know the newer layout and boots on it as if it
were empty (ADR 0103: an epoch-1 image on an epoch-2 volume makes a fresh
/opt/data/medchron and runs every kind of work on it). So a seat must never be deployed,
forward or as a rollback, onto an image whose epoch is lower than the one it
runs.

``fleet build`` records the epoch of the tree it built in
``fleet_releases.volume_epoch``. A row without it (built before 0150), a missing
file, and an image no release row names all count as epoch 1, the layout before
the first epoch file existed. Counting the unknown as the LOWEST epoch is what
makes the rule fail closed: an unknown rollback target of an epoch-2 release is
refused, never trusted.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import ids
from .runner import Refusal, ToolingError

EPOCH_FILE = "operator/fleet/volume-epoch"
BASE_EPOCH = 1


def read(repo: Path) -> int:
    """The epoch of the tree at ``repo``; no file is epoch 1. A file that is not
    one positive integer refuses the build: guessing a layout is the defect."""
    path = repo / EPOCH_FILE
    if not path.is_file():
        return BASE_EPOCH
    text = path.read_text(encoding="utf-8").strip()
    if not text.isdigit() or int(text) < BASE_EPOCH:
        raise ToolingError(f"{EPOCH_FILE} must hold one positive integer, found {text[:40]!r}")
    return int(text)


def of(release: dict[str, Any] | None) -> int:
    """A release row's epoch; no row, or a row without one, is epoch 1."""
    raw = (release or {}).get("volume_epoch")
    try:
        value = int(raw) if raw is not None else BASE_EPOCH
    except (TypeError, ValueError):
        return BASE_EPOCH
    return max(value, BASE_EPOCH)


def cmd_build_epoch(ctx: Any, a: Any) -> int:
    """Refuse a ``provision-customer.sh --build`` that would put a seat on an older volume layout.

    ``--build`` deploys this checkout straight onto the seat, outside ``fleet
    release`` and its epoch rule (rollout.py ``_epoch_refusal``). A checkout
    made before an epoch bump, built onto a seat whose image already moved the
    volume, boots an image that does not know the layout (ADR 0103; Hermes
    v1.0's one-way state.db migration is epoch 3). The running image's epoch is
    its release row's; an image no row names counts as epoch 1
    (:func:`of`). No Machine yet is a first provision: nothing to protect.

    A checkout can also be too new for the seat: one whose image no longer moves the
    older stored names is refused on a seat still in them (stored_names.py).
    """
    from . import stored_names  # it reads skills.py, which reads rollout.py, which reads this file

    seat = ids.slug(a.slug)
    app = ids.app_name(seat)
    built = read(Path(ctx.repo))
    if not ctx.fly.app_exists(app) or not ctx.fly.machines(app):
        ctx.log(f"{seat}: no Machine yet; this checkout (volume epoch {built}) may be built onto it")
        return 0
    image = ctx.fly.machine_image(app)
    running = of(ctx.store.release_for_image(image))
    if built < running:
        raise Refusal(
            f"{seat} runs {image}, volume epoch {running}; this checkout ({EPOCH_FILE}) is "
            f"epoch {built}, an older volume layout. Update this checkout to origin/main and build again"
        )
    reads_from = stored_names.checkout_reads_from(Path(ctx.repo))
    if why := stored_names.skips_a_step(ctx.store, ctx.r2, image, reads_from, "this checkout"):
        raise Refusal(f"{seat}: nothing was built: {why}")
    ctx.log(f"{seat}: this checkout is volume epoch {built}; the seat runs epoch {running}; build allowed")
    return 0
