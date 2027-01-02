"""Never put software that cannot read a seat's customer.yaml on that seat.

A client's settings may be written in the Product Definition's words or in the
older ones (operator/contracts/client-settings-names.yaml). An image and a tasks
bundle built since both were read each declare it: ``settings_names`` in the
image's image-capabilities.json and in the bundle's manifest, at least the
version of the table in this checkout. Older software would read every renamed
setting as unset and say nothing.

The config publisher (scripts/lib/seat-spec-compile.ts) keeps a new-word file
from a seat whose software cannot read it. This is the other direction: a
release, a rollback, a bundle or a reprovision that would put such software
under a new-word file is refused, and the way back is the old file first, then
the older release. A file in the old words is never held here.

"Could not tell" is a ToolingError, never a pass: the seat's file is read from
R2, the object its next boot fetches, at the moment of asking.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import yaml

from .. import seat_config
from . import ids, pointed_skills, stored_names
from .d1 import FleetStore
from .r2 import R2, bundle_pointer_key
from .runner import Refusal, ToolingError
from .skills import capabilities_of

TASKS = "jobs"
SEATS_FILE = "the seat's customer.yaml"
#: What a refusal says after naming what cannot read the file.
WAY_BACK = "The old customer.yaml must go back first: publish the file in the old words, then do this again"


def declares(doc: Any) -> bool:
    """Whether an image's capabilities or a bundle's manifest says it reads the new words."""
    version = doc.get("settings_names") if isinstance(doc, dict) else None
    return isinstance(version, int) and not isinstance(version, bool) and version >= seat_config.SETTINGS_NAMES


def in_new_words(raw: bytes, where: str) -> bool:
    try:
        return seat_config.uses_new_names(raw)
    except (yaml.YAMLError, ValueError, RecursionError) as exc:  # a date that does not exist, nesting too deep
        raise ToolingError(f"{where} could not be parsed, so its settings names are not known") from exc


def published_key(seat: str) -> str:
    return f"vaults/{ids.slug(seat)}/customer.yaml"


def checkout_file(ctx: Any, seat: str) -> Path:
    return Path(ctx.repo) / "operator" / "customers" / seat / "customer.yaml"


class SettingsNames:
    """``at_or_after(older, newer)``: whether commit ``newer`` carries ``older``. Without one, no image is taken to.
    ``left_main(sha)``: whether main's history does not hold ``sha``. Without one, none is taken to have left it."""

    def __init__(
        self,
        store: FleetStore,
        r2: R2,
        at_or_after: Callable[[str, str], bool] = lambda older, newer: older == newer,
        left_main: Callable[[str], bool] = lambda _sha: False,
    ) -> None:
        self.store, self.r2, self.at_or_after, self.left_main = store, r2, at_or_after, left_main
        self._read: dict[str, bool] = {}

    def new_words(self, seat: str) -> bool:
        """Whether the file the seat's next boot fetches is in the new words."""
        key = published_key(seat)
        raw = self.r2.get_bytes(key)
        self._read[seat] = raw is not None and in_new_words(raw, key)
        return self._read[seat]

    def _on_the_way_back(self, seat: str) -> bool:
        """:meth:`new_words` for a rollback: a store that fails now does not undo what this release
        read before it deployed, so a seat on an old-word file is still put back."""
        try:
            return self.new_words(seat)
        except ToolingError:
            if self._read.get(seat) is False:
                return False
            raise

    def pointer(self, seat: str) -> Any | None:
        """The tasks bundle the seat's next boot mounts, or None when it has none."""
        return self.r2.get_json(bundle_pointer_key(seat, TASKS))

    def image_refusal(self, seat: str, image: str, target: Any) -> str:
        """Why ``seat`` must not be deployed on ``image`` with the bundle ``target`` names, or the one
        it is pointed at when ``target`` is None ("" when it may): its skills (pointed_skills.py), then its settings."""
        why = pointed_skills.refusal(self.store, self.r2, self.at_or_after, self.left_main, seat, image)
        if why:
            return why
        if not self.new_words(seat):
            return ""
        return self.unread(SEATS_FILE, image=image, pointer=target or self.pointer(seat))

    def bundle_refusal(self, seat: str, manifest: dict[str, Any]) -> str:
        """Why ``seat`` must not be pointed at the bundle ``manifest`` describes ("" when it may)."""
        return self.unread(SEATS_FILE, manifest=manifest) if self.new_words(seat) else ""

    def rollback_refusal(self, seat: str, image: str, bundle_moved: bool, previous: Any) -> str:
        """Why ``seat`` must not go back to ``image`` and the bundle it ran ("" when it may); never raises."""
        try:
            if not self._on_the_way_back(seat):
                return ""
            return self.unread(SEATS_FILE, image=image, pointer=previous if bundle_moved else self.pointer(seat))
        except ToolingError as exc:
            return f"it could not be told whether the from-image reads {SEATS_FILE} ({exc})"

    def restore_refusal(self, seat: str, previous: Any) -> str:
        """Why the seat's bundle pointer must not go back to ``previous`` ("" when it may); never raises.

        With no previous bundle the seat would run the image's own copy, so the image is asked.
        """
        try:
            if not self._on_the_way_back(seat):
                return ""
            ref = None if previous else (self.store.seat_status(seat) or {}).get("image_ref")
            return self.unread(SEATS_FILE, image=ref, pointer=previous or None)
        except ToolingError as exc:
            return f"it could not be told whether what it ran before reads {SEATS_FILE} ({exc})"

    def unread(self, file: str, *, image: str | None = None, pointer: Any = None, manifest: Any = None) -> str:
        """Why software cannot read ``file``, which is in the new words ("" when all of it can)."""
        lacks = [
            self._image_lacks(image) if image else "",
            self._bundle_lacks(pointer) if pointer is not None else "",
            "" if manifest is None or declares(manifest) else _undeclared(f"tasks bundle {manifest.get('version')}"),
        ]
        found = [why for why in lacks if why]
        return f"{file} uses the new settings names, and {'; '.join(found)}. {WAY_BACK}" if found else ""

    def stored_refusal(self, seat: str, running: str, image: str) -> str:
        """Why ``seat``, which has booted ``running``, must not be put on ``image``: its stored names
        (stored_names.py)."""
        return stored_names.refusal(self.store, self.r2, seat, running, image)

    def _image_lacks(self, image: str) -> str:
        caps, where = capabilities_of(self.store, self.r2, image)
        if caps is None:
            return f"it cannot be told whether image {image} reads them ({where})"
        return "" if declares(caps) else _undeclared(f"image {image}")

    def _bundle_lacks(self, pointer: Any) -> str:
        key = pointer.get("manifest_key") if isinstance(pointer, dict) else None
        doc = self.r2.get_json(key) if isinstance(key, str) else None
        if doc is None:
            return "it cannot be told whether the seat's tasks bundle reads them (its pointer names no manifest)"
        return "" if declares(doc) else _undeclared(f"tasks bundle {pointer.get('version')}")


def _undeclared(what: str) -> str:
    return f"{what} does not declare that it reads them"


def refuse_provision(ctx: Any, seat: str, build: bool) -> None:
    """Refuse a provision whose customer.yaml the seat's software cannot read; nothing has been touched yet.

    A provision publishes THIS checkout's file and deploys the image the seat
    runs now (a new seat: the newest completed release), so a seat brought back
    after a pause is judged by the image it was paused on. ``build`` deploys
    this checkout, which reads the words this module does, so only the bundle
    is asked.
    """
    path = checkout_file(ctx, seat)
    if not path.is_file() or not in_new_words(path.read_bytes(), str(path)):
        return
    image = None if build else _provision_image(ctx, seat)
    names = SettingsNames(ctx.store, ctx.r2)
    why = names.unread("this checkout's customer.yaml", image=image, pointer=names.pointer(seat))
    if why:
        raise Refusal(f"{seat}: nothing was provisioned: {why}")


def refuse_boot(ctx: Any, seat: str) -> None:
    """Refuse to start a seat again when what its Machine holds cannot read the file that boot would fetch.

    The config publisher judges a file by the image the seat LAST REPORTED, and a
    paused seat reports nothing, so the Machine itself is asked here. When the
    published file cannot be reached, this checkout's is judged in its place, so
    an outage never keeps a seat on an old-word file paused.
    """
    names = SettingsNames(ctx.store, ctx.r2)
    file, where = SEATS_FILE, published_key(seat)
    try:
        raw = ctx.r2.get_bytes(where)
    except ToolingError as exc:
        file, path = "this checkout's customer.yaml", checkout_file(ctx, seat)
        ctx.log(f"{seat}: the published customer.yaml could not be read ({exc}); judging {file} instead")
        if not path.is_file():
            raise ToolingError(f"{seat}: there is no {path} to judge either") from exc
        raw, where = path.read_bytes(), str(path)
    if raw is None or not in_new_words(raw, where):
        return
    why = names.unread(file, image=ctx.fly.machine_image(ids.app_name(seat)), pointer=names.pointer(seat))
    if why:
        raise Refusal(f"{seat}: not started: {why}")


def _provision_image(ctx: Any, seat: str) -> str | None:
    """The image lib/select-release-image.sh will deploy; None when it has none and refuses by itself."""
    app = ids.app_name(seat)
    if ctx.fly.app_exists(app) and ctx.fly.machines(app):
        return str(ctx.fly.machine_image(app))
    newest = ctx.store.latest_completed("image")
    return str(newest["image_ref"]) if newest else None


def add_parser(sub: Any) -> None:
    p = sub.add_parser("settings-names", help="refuse a customer.yaml the seat's software cannot read")
    p.add_argument("slug")
    which = p.add_mutually_exclusive_group()
    which.add_argument("--build", action="store_true", help="the provision builds this checkout")
    which.add_argument("--published", action="store_true", help="judge the published file (a resume)")


def command(ctx: Any, a: Any) -> int:
    """``fleet settings-names``: exit 4 when the seat's software cannot read its customer.yaml."""
    seat = ids.slug(a.slug)
    if a.published:
        refuse_boot(ctx, seat)
    else:
        refuse_provision(ctx, seat, a.build)
    return 0
