"""Software that cannot read a seat's customer.yaml is never put on that seat (settings_names.py).

A customer.yaml in the new settings names on an image or a tasks bundle built
before they existed reads every renamed setting as unset. Each path that moves
software onto a seat is driven here on fakes, against a file in the new names
and the same file in the old: the image release, its rollback, the bundle that
goes with it, a bundle release and its rollback, a provision run directly or
not, and a resume. FALSIFIER for each: drop that path's check and
the deploy, the pointer write or the child command appears.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from bin.lib import seat_config
from bin.lib.fleet import cli
from bin.lib.fleet.r2 import bundle_manifest_key, bundle_pointer_key, image_key
from bin.lib.fleet.rollout import ImagePlan
from bin.lib.fleet.runner import Result, ToolingError
from bin.lib.fleet.stored_names import NEWEST, SETTLES
from bin.lib.fleet.settings_names import SettingsNames, declares
from bin.lib.fleet.smoke import Check
from bin.tests import test_fleet_bundle_align as image_tests
from bin.tests import test_fleet_bundles as bundle_tests
from bin.tests.fleet_fakes import DIGEST, OLD_DIGEST, FakeFly, FakeR2, FakeStore, release
from bin.tests.test_fleet_parts import ScriptRunner

READS = {"settings_names": seat_config.SETTINGS_NAMES}
NEW = b"machine:\n  work_memory_mb: 1024\n"
OLD = b"machine:\n  lane_memory_mb: 1024\n"
SEAT = image_tests.SEAT
FIRST = "The old customer.yaml must go back first"


def _file(r2: FakeR2, seat: str, raw: bytes) -> None:
    r2.objects[f"vaults/{seat}/customer.yaml"] = raw


def _caps(r2: FakeR2, digest: str, **extra: Any) -> None:
    r2.objects[image_key(digest, "image-capabilities.json")] = json.dumps({"schema_version": 1, **extra}).encode()


@pytest.mark.parametrize("doc", [None, [], "2", {}, {"settings_names": "2"}, {"settings_names": True},
                                 {"settings_names": 1}, {"settings_names": 2.0}])  # fmt: skip
def test_only_a_whole_number_at_least_the_tables_version_declares(doc: Any) -> None:
    assert not declares(doc)


def test_this_version_and_a_later_one_declare() -> None:
    assert declares(READS) and declares({"settings_names": seat_config.SETTINGS_NAMES + 1})


# -- the image release -----------------------------------------------------------------
class ImageWorld:
    """One task seat; the release image, the from-image and both bundles read the new names unless told not to."""

    def __init__(self, *checks: Check, raw: bytes = NEW, image: bool = True, from_image: bool = True,
                 bundle: bool = True, old_bundle: bool = True) -> None:  # fmt: skip
        self.w, self.ev, self.r2 = image_tests._world(*checks)
        _file(self.r2, SEAT, raw)
        _caps(self.r2, DIGEST, **(READS if image else {}))
        _caps(self.r2, OLD_DIGEST, **(READS if from_image else {}))
        back = f"registry.fly.io/hermes-{SEAT}:deployment-OLD"
        was = {"release_id": "img-old", "image_digest": OLD_DIGEST, "created_at": "2026-10-18T00:00:00Z"}
        self.w.store.insert_release(release(image_ref=back, **was))
        for sha, reads in ((image_tests.FLOOR, bundle), (image_tests.OLD, old_bundle)):
            version = image_tests.VERSIONS[sha]
            key = bundle_manifest_key("jobs", version)
            self.r2.objects[key] = json.dumps(
                {"name": "jobs", "version": version, "sha256": "0" * 64, **(READS if reads else {})}
            ).encode()
        old = image_tests.VERSIONS[image_tests.OLD]
        self.r2.objects[bundle_pointer_key(SEAT, "jobs")] = json.dumps(
            {"version": old, "manifest_key": bundle_manifest_key("jobs", old)}
        ).encode()
        self.w.roll.names = SettingsNames(self.w.store, self.r2)  # type: ignore[arg-type]

    def run(self, **plan: Any) -> Any:
        return self.w.roll.run(SEAT, 0, ImagePlan(self.w.rel, "3" * 40, **plan))

    @property
    def deploys(self) -> list[str]:
        return [e for e in self.ev.log if e.startswith("deploy")]


@pytest.mark.parametrize("lacks", ["image", "bundle"])
@pytest.mark.parametrize("dry_run", [False, True])
def test_a_release_that_cannot_read_the_seats_file_is_refused_before_the_deploy(lacks: str, dry_run: bool) -> None:
    w = ImageWorld(**{lacks: False})  # type: ignore[arg-type]
    out = w.run(dry_run=dry_run)
    assert out.state == "failed" and FIRST in out.detail, out.detail
    assert w.ev.log == []


def test_an_image_whose_capabilities_are_missing_is_refused_not_assumed() -> None:
    w = ImageWorld()
    del w.r2.objects[image_key(DIGEST, "image-capabilities.json")]
    out = w.run()
    assert out.state == "failed" and "cannot be told" in out.detail and w.ev.log == []


def test_a_file_published_during_the_idle_wait_still_stops_the_deploy() -> None:
    w = ImageWorld(raw=OLD, image=False)
    wait = w.w.gate.wait_idle

    def publish_then_idle(seat: str, *a: Any) -> Any:
        _file(w.r2, SEAT, NEW)
        return wait(seat, *a)

    w.w.gate.wait_idle = publish_then_idle  # type: ignore[method-assign]
    out = w.run()
    assert out.state == "failed" and w.ev.log == []


def test_a_release_both_can_read_and_an_old_name_file_go_through() -> None:
    assert ImageWorld().run().state == "done"
    out = ImageWorld(raw=OLD, image=False, from_image=False, bundle=False, old_bundle=False)
    assert out.run().state == "done" and len(out.deploys) == 1


BAD = (Check("fail", "FAILED: x"), Check("pass", "re-smoke green"))


# -- the seat's stored names (stored_names.py) -------------------------------------------
@pytest.mark.parametrize(
    "release, before, back", [(True, True, True), (True, False, False), (False, False, True), (True, None, False)]
)
def test_a_failed_release_goes_back_only_to_an_image_that_undoes_what_it_did(
    release: bool, before: bool | None, back: bool
) -> None:
    """FALSIFIER: leave stored_names out of the rollback, and the seat is put back on an image that finds none of
    its tasks. ``None``: an image whose build recorded no list, which is refused and never assumed."""
    w = ImageWorld(*BAD, raw=OLD)
    for digest, settles in ((DIGEST, release), (OLD_DIGEST, before)):
        _caps(w.r2, digest, paths=[SETTLES] if settles else [])
    if before is None:
        del w.r2.objects[image_key(OLD_DIGEST, "image-capabilities.json")]
    out = w.run()
    assert (out.state == "rolled_back", len(w.deploys)) == (back, 2 if back else 1), out.detail
    assert back or "stored names" in out.detail


@pytest.mark.parametrize("settles", [True, False])
def test_a_release_that_cannot_undo_what_the_seat_ran_is_refused_before_the_deploy(settles: bool) -> None:
    w = ImageWorld(raw=OLD)
    _caps(w.r2, OLD_DIGEST, paths=[SETTLES])
    _caps(w.r2, DIGEST, paths=[SETTLES] if settles else [])
    out = w.run()
    assert (out.state == "done") is settles, out.detail
    assert settles or ("stored names" in out.detail and w.ev.log == [])


BEFORE = {"writes": 1, "undoes": 2}  # hears and undoes the new names, and writes the known ones
AFTER = {"writes": 2, "undoes": 2}


@pytest.mark.parametrize("target, goes", [(BEFORE, True), (AFTER, True), (None, False), ({"undoes": "2"}, False)])
@pytest.mark.parametrize("runs", ["the one that wrote them", "the one before, gone back to"])
def test_a_seat_that_ever_stored_the_new_names_takes_only_an_image_that_can_move_them_back(
    target: dict[str, Any] | None, goes: bool, runs: str
) -> None:
    """FALSIFIER: ask only the image the seat runs now, and one that went back once goes back again to an image that
    cannot read what it stored."""
    w = ImageWorld(raw=OLD)
    now = AFTER if runs == "the one that wrote them" else BEFORE
    _caps(w.r2, OLD_DIGEST, paths=[SETTLES], stored_names=now)
    _caps(w.r2, DIGEST, paths=[SETTLES], **({"stored_names": target} if target else {}))
    if now is BEFORE:
        wrote = "sha256:" + "e" * 64
        _caps(w.r2, wrote, paths=[SETTLES], stored_names=AFTER)
        put = {"customer_slug": SEAT, "from_image": "x", "to_image": f"registry.fly.io/hermes-{SEAT}@{wrote}"}
        w.w.store.rollouts["ro-before"] = put
    out = w.run()
    assert (out.state == "done") is goes, out.detail
    assert goes or ("stored names" in out.detail and w.ev.log == [])


def _image(w: ImageWorld, n: int, built: str | None, caps: dict[str, Any] | None) -> str:
    """Image ``n``: its release recorded at ``built`` (None: never recorded), its build's list ``caps`` (None: none)."""
    digest = "sha256:" + f"{n:064x}"
    ref = f"registry.fly.io/hermes-{SEAT}:rel-{n}@{digest}"
    if built:
        rel = release(release_id=f"img-{n}", image_ref=ref.split("@")[0], image_digest=digest, created_at=built)
        w.w.store.insert_release(rel)
    if caps is not None:
        _caps(w.r2, digest, **caps)
    return ref


def _was_on(w: ImageWorld, *images: tuple[str, str]) -> None:
    """The seat's rollouts, oldest first: each image, and when it was put on."""
    for n, (image, at) in enumerate(images):
        w.w.store.rollouts[f"ro-{n}"] = {
            "customer_slug": SEAT, "from_image": images[max(n - 1, 0)][0],
            "to_image": image, "started_at": at,
        }  # fmt: skip


TODAY = {"paths": [SETTLES]}  # the image the seats run before the release that hears both spellings


def test_the_newest_set_is_the_one_an_image_built_here_undoes() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "connectors/_contract"))
    from records_contract import both_names

    assert NEWEST == both_names.IMAGE["undoes"]


def test_the_first_release_that_hears_both_can_be_put_back_on_todays_image() -> None:
    """The seat ran an image long ago whose build recorded no list. It is older than the image to go back to, which
    so knows every name it can have written. MUTATION: count every unreadable image as the newest, and the rollback is
    refused."""
    w = ImageWorld(raw=OLD)
    old = _image(w, 1, "2026-01-01T00:00:00Z", None)
    today = _image(w, 2, "2026-02-01T00:00:00Z", TODAY)
    hears = _image(w, 3, "2026-03-01T00:00:00Z", {**TODAY, "stored_names": BEFORE})
    _was_on(w, (old, "2026-04-01"), (today, "2026-04-02"), (hears, "2026-04-03"))
    assert w.w.roll.names.stored_refusal(SEAT, hears, today) == ""


@pytest.mark.parametrize("built", [None, "2026-02-01T00:00:00Z", "2026-02-02T00:00:00Z"])
def test_an_unreadable_image_not_known_to_be_older_counts_as_the_newest(built: str | None) -> None:
    """Never recorded as a release, recorded in the same second, or later. MUTATION: count it as nothing, as before."""
    w = ImageWorld(raw=OLD)
    today = _image(w, 2, "2026-02-01T00:00:00Z", TODAY)
    unread = _image(w, 1, built, None)
    _was_on(w, (unread, "2026-04-01"), (today, "2026-04-02"))
    why = w.w.roll.names.stored_refusal(SEAT, today, today)
    assert "stored names" in why and unread in why


def test_an_image_seen_on_the_seat_before_the_target_was_built_is_older_than_it() -> None:
    """One a provision put there, never recorded as a release: the first rollout to find it says how old it is."""
    w = ImageWorld(raw=OLD)
    today = _image(w, 2, "2026-02-01T00:00:00Z", TODAY)
    _was_on(w, (_image(w, 1, None, None), "2026-01-15T00:00:00Z"), (today, "2026-04-02"))
    assert w.w.roll.names.stored_refusal(SEAT, today, today) == ""


def test_an_image_put_on_more_than_ten_rollouts_ago_still_counts() -> None:
    w = ImageWorld(raw=OLD)
    today = _image(w, 1, "2026-02-01T00:00:00Z", TODAY)
    after = _image(w, 2, "2026-02-02T00:00:00Z", {**TODAY, "stored_names": AFTER})
    hears = [_image(w, 10 + n, "2026-02-03T00:00:00Z", {**TODAY, "stored_names": BEFORE}) for n in range(12)]
    _was_on(w, (after, "2026-03-01"), *((one, f"2026-04-{n + 1:02}") for n, one in enumerate(hears)))
    assert after in w.w.roll.names.stored_refusal(SEAT, hears[-1], today)


def test_an_image_that_undoes_the_newest_names_is_taken_with_no_history_read() -> None:
    """So a history that cannot be read never holds back the release that puts a seat right."""
    w = ImageWorld(raw=OLD)
    hears = _image(w, 1, None, {"stored_names": BEFORE})
    assert w.w.roll.names.stored_refusal(SEAT, "unread", hears) == "" and w.w.store.histories_read == 0
    today = _image(w, 2, "2026-02-01T00:00:00Z", TODAY)
    assert w.w.roll.names.stored_refusal(SEAT, "unread", today) != "" and w.w.store.histories_read == 1


# -- an image too new for what the seat holds (stored_names.py ``reads_from``) -------------
STEP = "img-202701010126-62713583"
MOVED = {"stored_names": {**AFTER, "reads_from": 2}}  # it no longer carries the moves


@pytest.mark.parametrize(
    "runs, goes",
    [({"paths": []}, False), (TODAY, False), ({**TODAY, "stored_names": BEFORE}, False), (None, False),
     ({**TODAY, "stored_names": AFTER}, True), (MOVED, True)],
)  # fmt: skip
def test_a_seat_still_in_the_older_names_is_sent_to_the_step_image_first(
    runs: dict[str, Any] | None, goes: bool
) -> None:
    """A stopped Operator's old image, the two sets since, and one whose build recorded no list. FALSIFIER: ask after
    the question of going back, which an image that undoes the newest names passes at once."""
    w = ImageWorld(raw=OLD)
    _caps(w.r2, DIGEST, **MOVED)
    _caps(w.r2, OLD_DIGEST, **(runs or {}))
    if runs is None:
        del w.r2.objects[image_key(OLD_DIGEST, "image-capabilities.json")]
    out = w.run()
    assert (out.state == "done") is goes, out.detail
    assert goes or (STEP in out.detail and w.ev.log == [])


@pytest.mark.parametrize("runs", [{"paths": []}, TODAY, None])
def test_the_step_image_is_taken_from_any_older_one(runs: dict[str, Any] | None) -> None:
    w = ImageWorld(raw=OLD)
    old = _image(w, 1, "2026-01-01T00:00:00Z", runs)
    step = _image(w, 2, "2026-02-01T00:00:00Z", {**TODAY, "stored_names": AFTER})
    after = _image(w, 3, "2026-03-01T00:00:00Z", MOVED)
    ask = w.w.roll.names.stored_refusal
    assert (ask(SEAT, old, step), ask(SEAT, step, after), ask(SEAT, after, step)) == ("", "", "")
    assert STEP in ask(SEAT, old, after)


def test_an_image_whose_list_is_missing_may_be_one_that_no_longer_moves_them() -> None:
    w = ImageWorld(raw=OLD)
    old = _image(w, 1, "2026-01-01T00:00:00Z", {"paths": []})
    assert "no image-capabilities.json" in w.w.roll.names.stored_refusal(SEAT, old, _image(w, 2, "2026-02-01", None))


@pytest.mark.parametrize("said, holds", [(1, "the second set"), (3, "nothing"), ("2", "nothing"), (True, "nothing")])
def test_what_it_asks_for_is_read_from_the_image_not_from_the_two_sets_there_are(said: Any, holds: str) -> None:
    """A variation: another number, or none that can be read, and a step nobody has named yet."""
    w = ImageWorld(raw=OLD)
    runs = _image(w, 1, "2026-01-01T00:00:00Z", TODAY)
    then = _image(w, 2, "2026-02-01T00:00:00Z", {"stored_names": {**AFTER, "reads_from": said}})
    why = w.w.roll.names.stored_refusal(SEAT, runs, then)
    assert (why == "") is (holds != "nothing")
    assert said != 3 or ("the last image that moves them" in why and STEP not in why)


@pytest.mark.parametrize("lacks", ["from_image", "old_bundle"])
def test_a_rollback_onto_software_that_cannot_read_the_file_is_not_made(lacks: str) -> None:
    w = ImageWorld(*BAD, **{lacks: False})  # type: ignore[arg-type]
    out = w.run()
    assert out.state == "failed" and "NOT rolled back" in out.detail and FIRST in out.detail
    assert len(w.deploys) == 1  # the release's own; the seat is left on it
    assert w.r2.get_json(bundle_pointer_key(SEAT, "jobs"))["version"] == image_tests.VERSIONS[image_tests.FLOOR]


def test_a_rollback_the_seat_can_run_is_made_as_before() -> None:
    for w in (ImageWorld(*BAD), ImageWorld(*BAD, raw=OLD, from_image=False, old_bundle=False)):
        assert w.run().state == "rolled_back" and len(w.deploys) == 2


def _publish_when(w: ImageWorld, owner: Any, name: str) -> None:
    """The new-name file lands while ``owner.name`` waits."""
    real = getattr(owner, name)

    def wait(*a: Any, **k: Any) -> Any:
        _file(w.r2, SEAT, NEW)
        return real(*a, **k)

    setattr(owner, name, wait)


def _pointed(w: ImageWorld) -> str:
    return str(w.r2.get_json(bundle_pointer_key(SEAT, "jobs"))["version"])


@pytest.mark.parametrize("lacks", ["from_image", "old_bundle"])
def test_a_file_published_during_the_rollbacks_wait_stops_the_rollback(lacks: str) -> None:
    w = ImageWorld(*BAD, raw=OLD, **{lacks: False})  # type: ignore[arg-type]
    _publish_when(w, w.w.gate, "wait_rollback")
    out = w.run()
    assert out.state == "failed" and out.halts and "NOT rolled back" in out.detail and FIRST in out.detail
    assert len(w.deploys) == 1 and _pointed(w) == image_tests.VERSIONS[image_tests.FLOOR]


def _fly_says_nothing(w: ImageWorld, *attempts: int) -> None:
    """Those ``fly deploy`` attempts (1 is the first) give no answer."""
    real, asked = w.w.fly.deploy, iter(range(1, 9))

    def deploy(*a: Any) -> Any:
        res = real(*a)
        return Result(1, "", "Error: connection reset") if next(asked) in attempts else res

    w.w.fly.deploy = deploy  # type: ignore[method-assign]


def test_a_file_published_before_a_deploys_second_try_stops_that_try() -> None:
    w = ImageWorld(raw=OLD, image=False)
    _fly_says_nothing(w, 1)
    _publish_when(w, w.w.roll, "sleep")
    out = w.run()
    assert out.state == "tooling_error" and FIRST in out.detail and len(w.deploys) == 1


def test_a_file_published_before_the_rollbacks_second_try_leaves_the_release_and_its_bundle() -> None:
    w = ImageWorld(*BAD, raw=OLD, from_image=False, old_bundle=False)
    _fly_says_nothing(w, 2)
    _publish_when(w, w.w.roll, "sleep")
    out = w.run()
    assert out.state == "failed" and "NOT rolled back" in out.detail and FIRST in out.detail
    assert len(w.deploys) == 2 and _pointed(w) == image_tests.VERSIONS[image_tests.FLOOR]


@pytest.mark.parametrize("reads", [False, True])
def test_a_deploy_that_decided_nothing_puts_back_only_a_bundle_that_reads_the_file(reads: bool) -> None:
    w = ImageWorld(old_bundle=reads)
    _fly_says_nothing(w, 1, 2)
    out = w.run()
    assert out.state == "tooling_error" and (FIRST in out.detail) is not reads
    assert _pointed(w) == image_tests.VERSIONS[image_tests.OLD if reads else image_tests.FLOOR]


def test_the_release_command_and_the_tick_both_build_the_rollout_with_the_check() -> None:
    """Both go through cli._image_rollout. FALSIFIER: drop the argument there and names is None."""
    ctx = cli.Ctx(cli.REPO, ScriptRunner(), FakeStore(), FakeR2(), FakeFly(), log=lambda m: None)  # type: ignore[arg-type]
    assert isinstance(cli._image_rollout(ctx, "h", False).names, SettingsNames)


# -- the bundle release ------------------------------------------------------------------
class BundleWorld:
    def __init__(self, raw: bytes, reads: dict[str, bool]) -> None:
        self.w = bundle_tests.World([SEAT])
        self.reads = reads
        _file(self.w.r2, SEAT, raw)
        _caps(self.w.r2, DIGEST, **(READS if reads.get("image", True) else {}))
        for version in (bundle_tests.V1, bundle_tests.V2):
            self.w.publish(version)
            key = bundle_manifest_key("jobs", version)
            doc = json.loads(self.w.r2.objects[key]) | (READS if reads.get(version, True) else {})
            self.w.r2.objects[key] = json.dumps(doc).encode()

    def point(self, version: str) -> None:
        key = bundle_manifest_key("jobs", version)
        self.w.r2.objects[bundle_pointer_key(SEAT, "jobs")] = json.dumps(
            {"version": version, "manifest_key": key}
        ).encode()


V1, V2 = bundle_tests.V1, bundle_tests.V2


def test_a_bundle_that_cannot_read_the_file_is_never_pointed_at() -> None:
    b = BundleWorld(NEW, {V2: False})
    b.point(V1)
    out = b.w.run(SEAT, V2)
    assert out.state == "failed" and FIRST in out.detail
    assert b.w.pointer(SEAT) == V1 and b.w.fly.restarts == []


def test_nor_when_the_file_was_published_during_the_idle_wait() -> None:
    b = BundleWorld(OLD, {V2: False})
    b.point(V1)
    wait = b.w.gate.wait_idle

    def publish_then_idle(*a: Any) -> Any:
        _file(b.w.r2, SEAT, NEW)
        return wait(*a)

    b.w.gate.wait_idle = publish_then_idle  # type: ignore[method-assign]
    out = b.w.run(SEAT, V2)
    assert out.state == "failed" and FIRST in out.detail
    assert b.w.pointer(SEAT) == V1 and b.w.fly.restarts == []


def test_nor_when_the_seat_already_runs_it_and_only_the_pointer_would_move() -> None:
    b = BundleWorld(NEW, {V2: False})
    b.w.store.status[SEAT]["bundles_json"] = json.dumps({"jobs": V2})
    assert b.w.run(SEAT, V2).state == "failed" and b.w.pointer(SEAT) is None


def test_a_bundle_rollback_onto_one_that_cannot_read_the_file_is_not_made() -> None:
    b = BundleWorld(NEW, {V1: False})
    b.point(V1)
    b.w.selftest_failed.add(SEAT)
    b.w.r2.objects[image_key(DIGEST, "image-capabilities.json")] = json.dumps({**READS, "selftest": True}).encode()
    out = b.w.run(SEAT, V2)
    assert out.halts and "pointer NOT restored" in out.detail and FIRST in out.detail
    assert b.w.pointer(SEAT) == V2 and len(b.w.fly.restarts) == 1


def test_with_no_bundle_before_the_images_own_copy_is_what_is_asked() -> None:
    for image_reads, state in ((False, V2), (True, None)):
        b = BundleWorld(NEW, {"image": image_reads})
        b.w.refuses.add(SEAT)
        assert b.w.run(SEAT, V2).halts
        assert b.w.pointer(SEAT) == state


def test_a_bundle_release_under_an_old_name_file_is_as_before() -> None:
    b = BundleWorld(OLD, {V1: False, V2: False, "image": False})
    assert b.w.run(SEAT, V2).state == "done"
    b.w.refuses.add(SEAT)
    out = b.w.run(SEAT, V1)
    assert out.state == "rolled_back" and b.w.pointer(SEAT) == V2


# -- a file that cannot be read ------------------------------------------------------------
#: An open bracket, bytes that are no text, a date that does not exist, and nesting past the parser's depth.
BROKEN = [b"machine: [", b"\xff\xfe\x00", b"x: 2026-02-30\n", b"[" * 20_000]
BROKEN_IDS = ["bracket", "bytes", "date", "nesting"]


@pytest.mark.parametrize("raw", BROKEN, ids=BROKEN_IDS)
def test_a_file_that_cannot_be_parsed_decides_nothing_and_moves_nothing(raw: bytes) -> None:
    w = ImageWorld(raw=raw)
    out = w.run()
    assert out.state == "tooling_error" and w.ev.log == []
    b = BundleWorld(raw, {})
    assert b.w.run(SEAT, V2).state == "tooling_error" and b.w.pointer(SEAT) is None


@pytest.mark.parametrize("raw", BROKEN, ids=BROKEN_IDS)
def test_a_way_back_answers_in_words_whatever_the_file_holds(raw: bytes) -> None:
    r2 = FakeR2()
    _file(r2, SEAT, raw)
    names = SettingsNames(FakeStore(), r2)  # type: ignore[arg-type]
    assert "could not be told" in names.rollback_refusal(SEAT, "registry.fly.io/x:y", False, None)
    assert "could not be told" in names.restore_refusal(SEAT, {"version": V1})
    # The release read an old-word file before it deployed: the seat still goes back.
    _file(r2, SEAT, OLD)
    assert names.new_words(SEAT) is False
    _file(r2, SEAT, raw)
    assert names.rollback_refusal(SEAT, "registry.fly.io/x:y", False, None) == ""


def test_a_seat_with_no_published_file_is_not_held() -> None:
    names = SettingsNames(FakeStore(), FakeR2())  # type: ignore[arg-type]
    assert names.image_refusal(SEAT, "registry.fly.io/x:y", None) == ""


def test_an_unreadable_store_is_a_tooling_error_never_a_pass() -> None:
    r2 = FakeR2()
    r2.fail_reads = True
    names = SettingsNames(FakeStore(), r2)  # type: ignore[arg-type]
    with pytest.raises(ToolingError):
        names.image_refusal(SEAT, "registry.fly.io/x:y", None)
    assert "could not be told" in names.restore_refusal(SEAT, {"version": V1})


@pytest.mark.parametrize(("raw", "refused"), [(OLD, False), (NEW, True)])
def test_a_store_that_fails_only_at_the_rollback_does_not_strand_an_old_name_seat(raw: bytes, refused: bool) -> None:
    """The release read the file before it deployed. FALSIFIER: refuse on any failed read and a seat on a
    bad image stays there for a failure its file has nothing to do with."""
    r2 = FakeR2()
    _file(r2, SEAT, raw)
    names = SettingsNames(FakeStore(), r2)  # type: ignore[arg-type]
    assert names.new_words(SEAT) is refused
    r2.fail_reads = True
    assert bool(names.rollback_refusal(SEAT, "registry.fly.io/x:y", False, None)) is refused
    assert bool(names.restore_refusal(SEAT, {"version": V1})) is refused


# -- a provision, and a paused seat brought back -------------------------------------------
def _seat(tmp_path: Path, args: list[str], *, checkout: bytes | None = OLD, published: bytes = OLD, image: bool,
          bundle: bool | None = None, paused: bool = False, new_seat: bool = False, fails: bool = False,
          log: Any = lambda m: None) -> int:  # fmt: skip
    """The exit code of ``fleet settings-names seat-a <args>``."""
    store, r2, fly = FakeStore(), FakeR2(), FakeFly()
    ref = release()["image_ref"] if new_seat else "registry.fly.io/hermes-seat-a:deployment-OLD"
    store.insert_release(release(image_ref=ref, completed_last_ring_at="2026-10-19T00:00:00Z"))
    _caps(r2, DIGEST, **(READS if image else {}))
    _file(r2, "seat-a", published)
    if new_seat:
        fly.no_machine.add("hermes-seat-a")
    if paused:
        fly.machine_state = "stopped"
    if bundle is not None:
        key = bundle_manifest_key("jobs", V1)
        r2.put_json(key, READS if bundle else {})
        r2.put_json(bundle_pointer_key("seat-a", "jobs"), {"version": V1, "manifest_key": key})
    r2.fail_reads = fails
    seat_dir = tmp_path / "operator" / "customers" / "seat-a"
    seat_dir.mkdir(parents=True, exist_ok=True)
    if checkout is not None:
        (seat_dir / "customer.yaml").write_bytes(checkout)
    ctx = cli.Ctx(tmp_path, ScriptRunner(), store, r2, fly, log=log)  # type: ignore[arg-type]
    return cli.main(["settings-names", "seat-a", *args], ctx=ctx)


@pytest.mark.parametrize("state", [{}, {"paused": True}, {"new_seat": True}])
def test_a_provision_is_refused_when_the_image_cannot_read_this_checkouts_file(tmp_path: Path, state: Any) -> None:
    assert _seat(tmp_path, [], checkout=NEW, image=False, **state) == 4
    assert _seat(tmp_path, [], checkout=NEW, image=True, **state) == 0
    # The file being replaced is not the question, and an old-word file asks nothing of R2 or Fly.
    assert _seat(tmp_path, [], checkout=OLD, published=NEW, image=False, fails=True, **state) == 0


def test_a_provision_asks_the_bundle_too_and_a_build_only_the_bundle(tmp_path: Path) -> None:
    assert _seat(tmp_path, [], checkout=NEW, image=True, bundle=False) == 4
    assert _seat(tmp_path, [], checkout=NEW, image=True, bundle=True) == 0
    # --build deploys this checkout, which reads them; the image the seat runs now is replaced.
    assert _seat(tmp_path, ["--build"], checkout=NEW, image=False) == 0
    assert _seat(tmp_path, ["--build"], checkout=NEW, image=False, bundle=False) == 4


def test_a_resume_is_judged_by_the_published_file_and_the_machine_it_was_paused_on(tmp_path: Path) -> None:
    ask = ["--published"]
    assert _seat(tmp_path, ask, published=NEW, image=False, paused=True) == 4
    assert _seat(tmp_path, ask, published=NEW, image=True, bundle=False, paused=True) == 4
    assert _seat(tmp_path, ask, published=NEW, image=True, bundle=True, paused=True) == 0
    assert _seat(tmp_path, ask, published=OLD, checkout=NEW, image=False, bundle=False, paused=True) == 0


def test_a_resume_that_cannot_read_the_published_file_is_judged_by_this_checkouts(tmp_path: Path) -> None:
    ask, said = ["--published"], []
    assert _seat(tmp_path, ask, checkout=OLD, published=NEW, image=False, fails=True, log=said.append) == 0
    assert "could not be read" in " ".join(said) and "checkout" in " ".join(said)
    # New words there, and with R2 down nothing can say the image reads them.
    assert _seat(tmp_path, ask, checkout=NEW, image=True, bundle=True, fails=True) == 3
    # A published file that was read, and is broken, is not an unreachable one.
    assert _seat(tmp_path, ask, checkout=OLD, published=b"machine: [", image=True) == 3
    (tmp_path / "operator/customers/seat-a/customer.yaml").unlink()
    assert _seat(tmp_path, ask, checkout=None, image=True, fails=True) == 3


# -- the two scripts, run as written against stand-ins ---------------------------------------
BIN = Path(__file__).resolve().parents[1]
STUB = """#!/bin/bash
echo "$(basename "$0") $*" >> "$CALLS"
case "$(basename "$0") $1" in
  "fleet settings-names") cat >/dev/null; exit "$NAMES_RC" ;;
  "infisical run") [ -z "${NO_INFISICAL:-}" ] || exit 1; while [ "$1" != -- ]; do shift; done; shift; R2_ACCESS_KEY_ID=k exec "$@" ;;
esac
exit 0
"""


def _tree(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """This repo's shape, its scripts linked in and every outside command a stand-in."""
    tmp_path.mkdir(exist_ok=True)
    root, fakes = tmp_path / "repo", tmp_path / "fakes"
    (root / "operator/bin").mkdir(parents=True)
    fakes.mkdir()
    (root / "operator/bin/lib").symlink_to(BIN / "lib")
    (root / "scripts").symlink_to(BIN.parents[1] / "scripts")
    for script in ("provision-customer.sh", "pause-customer.sh"):
        shutil.copy(BIN / script, root / "operator/bin")
    for stub in (
        root / "operator/bin/fleet",
        *(fakes / n for n in ("infisical", "fly", "aws", "npx", "uv", "pbpaste")),
    ):
        stub.write_text(STUB)
        stub.chmod(0o755)
    seat = root / "operator/customers/seat-a"
    seat.mkdir(parents=True)
    (seat / "customer.yaml").write_text("customer_id: seat-a\n")
    keep = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "R2_", "BASH_ENV"))}
    return root, {**keep, "PATH": f"{fakes}:{os.environ['PATH']}", "CALLS": str(tmp_path / "calls")}


def _run(tmp_path: Path, script: str, *args: str, rc: int, **env: str) -> tuple[int, str, list[str]]:
    root, base = _tree(tmp_path)
    done = subprocess.run(  # noqa: S603 - the repo's own script on this test's stand-ins
        ["bash", str(root / "operator/bin" / script), "seat-a", *args],
        env={**base, "NAMES_RC": str(rc), **env}, input="s\ns\n", capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    return done.returncode, done.stdout + done.stderr, (tmp_path / "calls").read_text().splitlines()


CREDS = {"R2_ACCESS_KEY_ID": "k", "R2_SECRET_ACCESS_KEY": "s", "R2_ENDPOINT_URL": "http://fake"}


@pytest.mark.parametrize("rc", [3, 4, 127])
def test_provisioning_run_directly_stops_at_the_check_with_nothing_touched(tmp_path: Path, rc: int) -> None:
    """FALSIFIER: drop the call and the next command (the validator, npx) appears."""
    code, said, calls = _run(tmp_path, "provision-customer.sh", rc=rc, **CREDS)
    assert code != 0 and "nothing was provisioned" in said, said
    assert calls == ["fleet settings-names seat-a"]


def test_provisioning_passes_build_on_and_goes_ahead_when_the_check_does(tmp_path: Path) -> None:
    _code, said, calls = _run(tmp_path, "provision-customer.sh", "--build", rc=0, **CREDS)
    assert "fleet settings-names seat-a --build" in calls and "nothing was provisioned" not in said
    assert any(c.startswith("npx ") for c in calls), calls


@pytest.mark.parametrize("rc", [3, 4])
def test_a_resume_the_check_refuses_leaves_the_seat_paused(tmp_path: Path, rc: int) -> None:
    code, said, calls = _run(tmp_path, "pause-customer.sh", "--resume", rc=rc)
    assert code == 4 and "still paused" in said
    assert calls[-1] == "fleet settings-names seat-a --published" and not [c for c in calls if c.startswith("fly ")]


@pytest.mark.parametrize("creds", [{}, CREDS])
def test_a_resume_from_a_plain_shell_reads_under_infisical_and_goes_ahead(
    tmp_path: Path, creds: dict[str, str]
) -> None:
    code, _said, calls = _run(tmp_path, "pause-customer.sh", "--resume", rc=0, **creds)
    assert code == 0 and bool([c for c in calls if c.startswith("infisical ")]) is (not creds)
    assert [c.split()[1] for c in calls if c.startswith("fly ")] == ["ssh", "machine"]


def test_a_resume_asks_without_infisical_when_it_cannot_be_reached(tmp_path: Path) -> None:
    """FALSIFIER: run the check only under Infisical and an outage there keeps every seat paused."""
    code, _said, calls = _run(tmp_path, "pause-customer.sh", "--resume", rc=0, NO_INFISICAL="1")
    assert code == 0 and "fleet settings-names seat-a --published" in calls
    code, said, calls = _run(tmp_path / "held", "pause-customer.sh", "--resume", rc=3, NO_INFISICAL="1")
    assert code == 4 and "still paused" in said and not [c for c in calls if c.startswith("fly ")]


def test_a_pause_never_waits_on_the_check(tmp_path: Path) -> None:
    code, _said, calls = _run(tmp_path, "pause-customer.sh", "--reason", "incident", rc=4)
    assert code == 0 and not [c for c in calls if c.startswith(("fleet", "infisical"))]
