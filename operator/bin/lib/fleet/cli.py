"""`operator/bin/fleet` entry point. See the package docstring for the contract.

  fleet build [--notes TEXT] [--declare-secret NAME ...] [--not-volume-forward-compatible]
  fleet release <release-id> [--only SLUG] [--parallel N] [--force-mid-job]
                [--dry-run] [--accept-lane-inputs] [--max-idle-wait SECONDS]
                [--verify bash|selftest] [--no-ssh-fallback] [--no-bundle-align]
                                                      run by hand: reads the jobs bundle switch the
                                                      tick reads and logs on or OFF before any deploy;
                                                      refuses when it cannot be read (align_switch.py)
  fleet release <release-id>|latest --tick [--max-idle-wait SECONDS] [--dry-run]
                                                      one scheduler step (release-tick.yml, ADR 0096):
                                                      at most one ring, after the bake; self-test decides.
                                                      `latest` then steps the skills releases the same
                                                      way, each seat only once its image has the
                                                      skills' commit, then the jobs bundle releases,
                                                      only to seats that author a job lane
  fleet bundle-base --sha SHA                         print the image a bundle built at SHA is built in
  fleet bundle-record --version V --sha SHA --image-ref REF
                                                      record a published jobs bundle (CI)
  fleet selftest --plant CHECK_ID SLUG [--window SECONDS]
                                                      release twin only: plant one real violation, prove
                                                      the self-test alert opens and resolves
  fleet release --skills <version> [--only SLUG] [--parallel N] [--dry-run]
  fleet release --bundle <version>|latest --only SLUG [--max-idle-wait SECONDS] [--dry-run]
                                                      urgent: one jobs bundle to one seat that
                                                      authors a lane (release-tick.yml ARTIFACT=bundle);
                                                      runs whatever BUNDLE_RELEASE_ENABLED says
  fleet status [--json]
  fleet releases [--json] [--limit N]
  fleet hold SLUG --reason TEXT --until TEXT          records the session that set it (owner.py)
  fleet unhold SLUG
  fleet busy SLUG [--wait] [--max-wait SECONDS]     exit 0 idle, 1 busy, 3 could not tell
  fleet unquiesce SLUG                                remove a quiesce marker a fleet run left
  fleet latest-image                                  print the newest completed release image
  fleet seat-image SLUG                               print the image SLUG's Machine runs now;
                                                      exit 1 = no Machine yet (a new seat)
  fleet build-epoch SLUG                              may THIS checkout be built onto SLUG
                                                      (provision-customer.sh --build)? exit 0 yes
                                                      or no Machine yet, 4 its volume epoch is lower
                                                      than the image SLUG runs, 3 could not tell
  fleet with-seat-lease SLUG -- CMD ...               run CMD holding SLUG's seat lease
                                                      (exit = CMD's; 4 if another holder deploys SLUG)

Exit codes: 0 success; 1 a seat failed / was refused / rollout halted, or the
--only seat did not end done (still busy after the idle wait, or held); 2 usage;
3 tooling error (nothing decided); 4 refused before anything ran (lease held,
unknown release, source guard, a jobs bundle switch that could not be read). A tick adds 5 (waiting: bake running, lease
held by another rollout, nothing to do) and 6 (an earlier halt stands; a person
must act); its 1 means THIS tick halted the release.

Leases: a full release holds the fleet lease; every seat deploy (a release's,
an --only, a reprovision through with-seat-lease) holds that seat's lease. So
fixing one seat never queues behind a rollout of the others.
"""

from __future__ import annotations

import argparse
import json
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import align_switch, ids, owner, status
from .artifact_tick import (  # noqa: F401 - re-exported: callers and tests use cli.<name>
    IN_FLIGHT_MAX,
    MAIN_REF,
    _at_or_after,
    _built_from_main,
    latest_tick,
    refreshed,
    _bundles_defer,
    _bundles_in_flight,
    _bundles_tick,
    bundle_align_for,
    bundle_release_named,
    bundle_rings,
    bundle_seat_runner,
    _known_commit,
    _Reads,
    _skills_defer,
    _skills_in_flight,
    _skills_tick,
    cmd_bundle_base,
    cmd_bundle_floor,
    cmd_bundle_record,
    cmd_commit_seq,
)
from .build import BuildOptions, Builder, ImageExtractor
from .busy import BusyGate
from .d1 import D1, FleetStore
from .fly import Fly, FlyTokens
from .ledger import VerifyLedger
from .preflight import PreflightChecker
from .r2 import R2, image_key
from .rings import load_rings
from .rollout import ImagePlan, ImageRollout
from .runner import CommandRunner, Refusal, Runner, ToolingError
from .selftest_plant import SelftestPlant
from .skills import SkillsRollout
from .smoke import FleetSideChecks, SmokeRunner
from .tick import TICK_WAITING, Ticker
from .volume_epoch import cmd_build_epoch
from .waves import Lease, SeatLease, Waves, holder_id

REPO = Path(__file__).resolve().parents[4]


def log(msg: str) -> None:
    print(f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}] [fleet] {msg}", flush=True)


@dataclass
class Ctx:
    repo: Path
    runner: Runner
    store: FleetStore
    r2: R2
    fly: Fly
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.time
    log: Callable[[str], None] = log
    ledger: VerifyLedger | None = None

    @classmethod
    def default(cls, repo: Path = REPO) -> "Ctx":
        runner = CommandRunner()
        fly = Fly(runner, str(repo), FlyTokens.from_environ())
        return cls(repo, runner, FleetStore(D1(runner, str(repo))), R2(runner), fly, ledger=VerifyLedger.from_environ())

    def extractor(self) -> ImageExtractor:
        return ImageExtractor(self.runner, self.sleep, self.log, getattr(self.fly, "tokens", None))

    def rings(self) -> list[Any]:
        return load_rings(self.repo / "operator/fleet/rings.yaml", self.repo / "operator/customers")

    def render(self, seat: str) -> str:
        out = self.repo / "operator/.rendered" / ids.slug(seat) / "fly.toml"
        res = self.runner.run(
            ["bash", str(self.repo / "operator/bin/lib/render-fly-toml.sh"), seat, str(out)], timeout=120
        )
        if not res.ok:
            raise ToolingError(f"rendering fly.toml for {seat} failed: {res.text.strip()[-300:]}")
        return out.read_text(encoding="utf-8")


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="fleet", description="Build one Operator image and roll releases out in rings.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    _add_build_parsers(sub)
    _add_release_parser(sub)
    _add_seat_parsers(sub)
    _add_ci_parsers(sub)
    return ap


def _add_build_parsers(sub: Any) -> None:
    b = sub.add_parser("build", help="build and push one image for every seat; record the release")
    b.add_argument("--notes", default="")
    b.add_argument(
        "--declare-secret", action="append", default=[], metavar="NAME", help="a staged secret this release may apply"
    )
    b.add_argument(
        "--not-volume-forward-compatible", action="store_true", help="a failing seat is halted, never auto-rolled back"
    )
    art = sub.add_parser("artifacts", help="re-read an image release's manifest/capabilities into R2")
    art.add_argument("release_id")


def _add_release_parser(sub: Any) -> None:
    r = sub.add_parser("release", help="roll a release out through the rings")
    r.add_argument("release_id", nargs="?")
    r.add_argument("--skills", metavar="VERSION")
    r.add_argument("--bundle", metavar="VERSION", help="a jobs bundle version, or latest (needs --only)")
    r.add_argument("--only", metavar="SLUG")
    r.add_argument("--parallel", type=int, default=1)
    r.add_argument("--force-mid-job", action="store_true")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--accept-lane-inputs", action="store_true")
    r.add_argument("--max-idle-wait", type=float, default=1800.0)
    r.add_argument(
        "--verify",
        choices=("bash", "selftest"),
        # selftest since 2026-10-26: the cross-check release (img-202610232220-4118de5f)
        # agreed on every seat but one, where the self-test was right (the pilot's
        # missing demand inputs), and both paths now judge lanes alike (#3448).
        default="selftest",
        help="who decides a seat: the boot smoke over ssh (the self-test's verdict is recorded beside it), "
        "or the seat's heartbeat self-test (the boot smoke decides when no verdict arrives)",
    )
    r.add_argument(
        "--no-ssh-fallback",
        action="store_true",
        help="with --verify selftest: a self-test that gives no verdict halts as a tooling error instead of "
        "running the ssh boot smoke, and a rollback is re-verified by the self-test",
    )
    align_switch.add_argument(r)
    r.add_argument(
        "--tick",
        action="store_true",
        help="one resumable scheduler step (release-tick.yml): advance at most one ring, after the bake; "
        "release id 'latest' means the newest image release. Exit 0 progress, 1 halt, 5 waiting, 6 standing halt",
    )


def _add_seat_parsers(sub: Any) -> None:
    st = sub.add_parser(
        "selftest", help="release twin only: re-prove the self-test alert path with a planted violation"
    )
    st.add_argument("--plant", required=True, metavar="CHECK_ID")
    st.add_argument("slug")
    st.add_argument("--window", type=float, default=15 * 60.0)
    s = sub.add_parser("status")
    s.add_argument("--json", action="store_true")
    rl = sub.add_parser("releases")
    rl.add_argument("--json", action="store_true")
    rl.add_argument("--limit", type=int, default=20)
    h = sub.add_parser("hold")
    h.add_argument("slug")
    h.add_argument("--reason", required=True)
    h.add_argument("--until", required=True, help="the condition that ends the hold, in words (recorded with it)")
    bz = sub.add_parser("busy")
    bz.add_argument("slug")
    bz.add_argument("--wait", action="store_true")
    bz.add_argument("--max-wait", type=float, default=1800.0)
    sub.add_parser("latest-image")
    for name, what in (("unhold", None), ("unquiesce", None), ("seat-image", "the image a seat's Machine runs now"),
                       ("build-epoch", "refuse a --build of a lower volume epoch than the seat runs")):  # fmt: skip
        sub.add_parser(name, help=what).add_argument("slug")


def _add_ci_parsers(sub: Any) -> None:
    bb = sub.add_parser("bundle-base", help="the image a bundle built at SHA is built inside (CI)")
    bb.add_argument("--sha", required=True)
    for name, what in (("bundle-floor", "the jobs bundle floor of SHA and its commit number (image build)"),
                       ("commit-seq", "SHA's commit number (CI, a bundle manifest)")):  # fmt: skip
        sub.add_parser(name, help=what).add_argument("--sha", required=True)
    br = sub.add_parser("bundle-record", help="record a published jobs bundle in fleet_releases (CI)")
    br.add_argument("--version", required=True)
    br.add_argument("--sha", required=True)
    br.add_argument("--image-ref", required=True)
    br.add_argument("--notes", default="published by CI")
    wl = sub.add_parser("with-seat-lease", help="run a command holding one seat's lease")
    wl.add_argument("slug")
    wl.add_argument("command", nargs=argparse.REMAINDER)


def cmd_build(ctx: Ctx, a: argparse.Namespace) -> int:
    opts = BuildOptions(a.notes, tuple(a.declare_secret), not a.not_volume_forward_compatible)
    builder = Builder(ctx.repo, ctx.runner, ctx.fly, ctx.store, ctx.r2, ctx.extractor(), ctx.log, sleep=ctx.sleep)
    rel = builder.build(opts)
    print(rel["release_id"])
    return 0


def cmd_artifacts(ctx: Ctx, a: argparse.Namespace) -> int:
    """Re-read an image release's artifacts out of the registry and re-upload them to R2."""
    release = ctx.store.release(ids.release_id(a.release_id))
    if not release or release.get("kind") != "image":
        raise Refusal(f"no image release {a.release_id} in fleet_releases (fleet releases lists them)")
    meta = ctx.r2.get_json(image_key(release["image_digest"], "release.json")) or {}
    builder = Builder(ctx.repo, ctx.runner, ctx.fly, ctx.store, ctx.r2, ctx.extractor(), ctx.log)
    builder.upload_artifacts(release, {"hermes_sha": meta.get("hermes_sha") or ""})
    return 0


def _summary(
    ctx: Ctx, outcomes: list[Any], halted: bool, completed: bool, dry_run: bool, only: str | None = None
) -> int:
    """Log the outcomes and return the exit code.

    Under ``--only`` the one seat asked for is the whole question, so the exit is
    0 only when that seat ended ``done``. A seat still busy after the idle wait
    (``waiting_idle``) or held (``skipped_held``) halts nothing, and before
    2026-10-27 that exited 0, which release-tick.yml reports as "is on the
    release and passed its self-test" about a seat that was never deployed.
    """
    for o in outcomes:
        ctx.log(f"  {o.seat:<18} {o.state:<14} {o.detail}")
    # A dry run reads no completion (it records nothing), so it must not claim
    # anything about the release: on 2026-10-21 it said "not yet done on every
    # seat" of a release that was done on every seat.
    if dry_run:
        ctx.log("dry run: nothing deployed, nothing recorded")
        return 1 if halted else 0
    if halted:
        ctx.log("HALTED")
        return 1
    stuck = [o.seat for o in outcomes if o.state == "tooling_error"]
    if stuck:
        # No longer a halt (the rollout went on past them), but a person who ran
        # this must not read 0 as "it worked" on those seats.
        ctx.log(f"NOT on the release, nothing decided (tooling_error): {', '.join(stuck)}; see the detail above")
        return 1
    if only is not None:
        mine = [o for o in outcomes if o.seat == only]
        state = mine[-1].state if mine else "not reached"
        if state != "done":
            ctx.log(f"{only} is NOT on the release: it ended {state} (fleet status)")
            return 1
        ctx.log(f"{only} is done on the release")
    ctx.log(
        "release done on every seat" if completed else "finished; release not yet done on every seat (fleet status)"
    )
    return 0


def _image_release(ctx: Ctx, release_id: str) -> dict[str, Any]:
    if release_id == "latest":
        # The newest image built from main. A hotfix-lane image (built on purpose
        # from a divergent tree for one seat) is never "latest": the controller
        # would otherwise roll it to every ring.
        for rel in ctx.store.recent_releases(20):
            if rel.get("kind") == "image" and _built_from_main(ctx, rel.get("ss_console_sha")):
                return rel
        raise Refusal("no image release built from main is recorded in fleet_releases")
    release = ctx.store.release(ids.release_id(release_id))
    if not release or release.get("kind") != "image":
        raise Refusal(f"no image release {release_id} in fleet_releases (fleet releases lists them)")
    return release


def _image_rollout(ctx: Ctx, holder: str, align_on: bool | None = None) -> ImageRollout:
    """``align_on`` None (the tick) reads the bundle switch from the environment; a hand run passes its decision."""
    return ImageRollout(
        ctx.store, ctx.fly, BusyGate(ctx.fly, holder, ctx.sleep, ctx.clock), PreflightChecker.for_ctx(ctx),
        SmokeRunner(ctx.runner, str(ctx.repo)), ctx.render, ctx.log, ctx.sleep, ctx.clock,
        FleetSideChecks(ctx.fly, str(ctx.repo), ctx.sleep, ctx.clock), ctx.ledger, bundle_align_for(ctx, align_on),
        holder,
    )  # fmt: skip


def cmd_release_image(ctx: Ctx, a: argparse.Namespace) -> int:
    if a.tick:
        return cmd_release_tick(ctx, a)
    release = _image_release(ctx, a.release_id)
    # Before anything is deployed: the jobs bundle switch, read as the tick reads it (2026-11-17).
    aligned = align_switch.decide(ctx, release["release_id"], a.only, a.no_bundle_align)
    meta = ctx.r2.get_json(image_key(release["image_digest"], "release.json")) or {}
    holder = holder_id()
    roll = _image_rollout(ctx, holder, aligned.on)
    capable = _image_has_selftest(ctx, release)
    if a.verify == "selftest" and not capable:
        ctx.log(f"{release['release_id']}: the image carries no self-test; every seat is verified by the boot smoke")
    if a.no_ssh_fallback and not (a.verify == "selftest" and capable):
        raise Refusal("--no-ssh-fallback needs --verify selftest on an image that carries the self-test")
    plan = ImagePlan(
        release, meta.get("hermes_sha"), a.force_mid_job, a.accept_lane_inputs, a.max_idle_wait, a.dry_run,
        verify=a.verify, selftest_capable=capable, ssh_fallback=not a.no_ssh_fallback, **aligned.plan_kw(),
    )  # fmt: skip
    return _run_waves(ctx, a, release, lambda seat, ring: roll.run(seat, ring, plan), holder)


def cmd_release_tick(ctx: Ctx, a: argparse.Namespace) -> int:
    """One scheduler step (tick.py). Never forces a busy seat, never accepts lane inputs.

    ``latest`` steps the image, the skills and the jobs bundle, client rings
    before SMD's own last ring (artifact_tick.latest_tick has the order and why).
    """
    if a.only or a.force_mid_job or a.accept_lane_inputs or a.parallel != 1 or a.no_bundle_align:
        raise ValueError(
            "--tick takes none of --only, --force-mid-job, --accept-lane-inputs, --parallel, --no-bundle-align"
        )
    if a.release_id != "latest":
        return _image_tick(ctx, a)
    return latest_tick(ctx, a, lambda hold_ring: _image_tick(ctx, a, hold_ring))


def _image_tick(ctx: Ctx, a: argparse.Namespace, hold_ring: int | None = None) -> int:
    release = _image_release(ctx, a.release_id)
    if release.get("completed_last_ring_at"):
        ctx.log(f"{release['release_id']}: already completed on every seat; nothing to do")
        return TICK_WAITING
    if not _image_has_selftest(ctx, release):
        raise Refusal(f"{release['release_id']}: the image carries no self-test, and a tick never runs the ssh smoke")
    meta = ctx.r2.get_json(image_key(release["image_digest"], "release.json")) or {}
    if a.verify != "selftest":
        ctx.log("tick: the seat's self-test decides every seat (no ssh boot smoke in a tick)")
    holder = holder_id()
    roll = _image_rollout(ctx, holder)
    seats = [seat for ring in ctx.rings() for seat in ring.seats]
    align = roll.align
    off = align_switch.Decision(True, frozenset()) if align else align_switch.tick_off(ctx, seats)

    def do_seat_for(rel: dict[str, Any]) -> Callable[[str, int], Any]:
        rel_meta = meta if rel["release_id"] == release["release_id"] else (
            ctx.r2.get_json(image_key(rel["image_digest"], "release.json")) or {}
        )  # fmt: skip
        plan = ImagePlan(rel, rel_meta.get("hermes_sha"), max_idle_wait=a.max_idle_wait, dry_run=a.dry_run,
                         verify="selftest", selftest_capable=True, ssh_fallback=False, **off.plan_kw())  # fmt: skip
        return lambda seat, ring: roll.run(seat, ring, plan)

    ticker = Ticker(
        ctx.store,
        ctx.log,
        ctx.clock,
        # A halt that was only a lane-input refusal clears once main declares the lanes (tick.py step 3).
        retriable=lambda rel, seat, row: roll.preflight.refusal_now_declared(
            seat, rel, row.get("detail"), roll.current_sha(seat)
        ),
        # A lane seat waits while the jobs bundle its new image needs is still being published (bundle_align.py).
        defer=(lambda rel: align.deferrals(rel, seats)) if align else None,
    )
    if a.release_id == "latest":
        return ticker.run_promoting(
            ctx.rings(),
            _in_flight(ctx, release),
            do_seat_for,
            holder,
            dry_run=a.dry_run,
            # After each ring: has a newer image landed? Then this run ends and the next takes it.
            refresh=lambda: refreshed(ctx, lambda: _in_flight(ctx, _image_release(ctx, "latest"))),
            hold_ring=hold_ring,
        )
    return ticker.run(ctx.rings(), release, do_seat_for(release), holder, dry_run=a.dry_run)


def _in_flight(ctx: Ctx, newest: dict[str, Any]) -> list[dict[str, Any]]:
    """The image releases a `latest` tick may move, newest first: built from main,
    not yet completed, carrying the self-test, back to the newest completed one."""
    out = [newest]
    # Skills releases share the table, so read well past the cap of images.
    for rel in ctx.store.recent_releases(IN_FLIGHT_MAX * 3):
        if rel.get("kind") != "image" or rel["release_id"] == newest["release_id"]:
            continue
        if (rel.get("created_at") or "") > (newest.get("created_at") or ""):
            continue
        if rel.get("completed_last_ring_at"):
            break
        if _built_from_main(ctx, rel.get("ss_console_sha")) and _image_has_selftest(ctx, rel):
            out.append(rel)
        if len(out) >= IN_FLIGHT_MAX:
            break
    return out


def _image_has_selftest(ctx: Ctx, release: dict[str, Any]) -> bool:
    """Whether the release image carries the in-image self-test (its baked
    capabilities say so). Unreadable reads as no: the boot smoke decides."""
    digest = release.get("image_digest")
    if not digest:
        return False
    try:
        caps = ctx.r2.get_json(image_key(digest, "image-capabilities.json")) or {}
    except ToolingError as exc:
        ctx.log(f"could not read image-capabilities.json ({exc}); verifying with the boot smoke")
        return False
    return bool(caps.get("selftest"))


def cmd_selftest(ctx: Ctx, a: argparse.Namespace) -> int:
    """Plant one real violation on staging and prove the alert opens and resolves."""

    def alert_status(seat: str) -> str | None:
        rows = ctx.store.d1.query(
            "SELECT status FROM fleet_alert_state WHERE customer_slug = "  # noqa: S608 - values are ids.sql_str hex literals, ids-validated identifiers or constants
            f"{ids.sql_str(ids.slug(seat))} AND condition = 'selftest_failing'"
        )
        return rows[0].get("status") if rows else None

    report = SelftestPlant(ctx.fly, ctx.store.seat_status, alert_status, ctx.sleep, ctx.clock).run(
        a.slug, a.plant, a.window
    )
    for line in report.steps:
        ctx.log(f"selftest --plant {a.plant} {a.slug}: {line}")
    return 0 if report.ok else 1


def cmd_release_skills(ctx: Ctx, a: argparse.Namespace) -> int:
    version = ids.skills_version(a.skills)
    roll = SkillsRollout(ctx.store, ctx.r2, ctx.log, ctx.sleep, ctx.clock)
    manifest, key, sha = roll.load_manifest(version)
    release = ctx.store.skills_release(version)
    if release is None:
        release = {
            "release_id": f"skl-{version}",
            "kind": "skills",
            "skills_version": version,
            "ss_console_sha": manifest.get("source_sha"),
            "notes": "recorded by fleet release (CI did not)",
        }
        if not a.dry_run:
            ctx.store.insert_release(release)
    return _run_waves(
        ctx, a, release, lambda seat, ring: roll.run(seat, ring, release, manifest, key, sha, a.dry_run), holder_id()
    )


def cmd_release_bundle(ctx: Ctx, a: argparse.Namespace) -> int:
    """One jobs bundle to ONE seat, now: the urgent path (release-tick.yml ARTIFACT=bundle).

    The same seat lease, busy gate, pointer write, restart, read-back and
    rollback as the tick's bundle step, with no ring order and no bake, and
    regardless of BUNDLE_RELEASE_ENABLED (it is how the first bundle is walked
    seat by seat). Only a seat that authors a job lane may take one.
    """
    if not a.only:
        raise Refusal("--bundle goes to one seat: give --only SLUG (the tick rolls bundles ring by ring)")
    if a.parallel != 1 or a.force_mid_job or a.accept_lane_inputs:
        raise ValueError("--bundle takes none of --parallel, --force-mid-job, --accept-lane-inputs")
    seat = ids.slug(a.only)
    rings = bundle_rings(ctx)
    if not any(seat in ring.seats for ring in rings):
        raise Refusal(f"{seat} authors no job lane (or is in no ring), so it takes no jobs bundle")
    release = bundle_release_named(ctx, a.bundle)
    holder = holder_id()
    do_seat = bundle_seat_runner(ctx, holder, a.max_idle_wait, a.dry_run)(release)
    return _run_waves(ctx, a, release, do_seat, holder, rings)


def _run_waves(
    ctx: Ctx,
    a: argparse.Namespace,
    release: dict[str, Any],
    do_seat: Callable[[str, int], Any],
    holder: str,
    rings: list[Any] | None = None,
) -> int:
    """Walk the rings (``rings``, default ctx.rings()). Only a full real run takes the fleet lease."""
    waves = Waves(ctx.store, ctx.log)
    seat_holder = None if a.dry_run else holder
    walked = rings if rings is not None else ctx.rings()

    def walk(lease: Lease | None) -> Any:
        return waves.run(walked, do_seat, release=release, only=a.only, parallel=a.parallel,
                         dry_run=a.dry_run, lease=lease, holder=seat_holder)  # fmt: skip

    if a.dry_run or a.only:
        result = walk(None)
    else:
        with Lease(ctx.store, holder, release["release_id"]) as lease:
            result = walk(lease)
    # Stamp once. Re-stamping an already-completed release would move it to the
    # front of latest_completed and hand a NEW seat an older image.
    if result.completed and not release.get("completed_last_ring_at"):
        ctx.store.mark_completed(release["release_id"])
        ctx.log(f"{release['release_id']}: every seat is done; release marked completed")
    return _summary(ctx, result.outcomes, result.halted, result.completed, a.dry_run, a.only)


def cmd_busy(ctx: Ctx, a: argparse.Namespace) -> int:
    seat = ids.slug(a.slug)
    if not ctx.fly.app_exists(ids.app_name(seat)):
        ctx.log(f"{seat}: no app yet; nothing can be running")
        return 0
    gate = BusyGate(ctx.fly, holder_id(), ctx.sleep, ctx.clock)
    verdict = gate.wait_idle(seat, a.max_wait, ctx.log) if a.wait else gate.probe(seat)
    print(json.dumps({"seat": seat, "busy": verdict.busy, "reasons": verdict.reasons}))
    return 1 if verdict.busy else 0


def cmd_seat_image(ctx: Ctx, a: argparse.Namespace) -> int:
    """The image a seat's Machine runs now, read from Fly (the rollback target's source).

    Exit 1 means there is no Machine yet: a new seat, which provision-customer.sh
    deploys on the newest completed release instead. Anything Fly cannot answer
    is a ToolingError (exit 3): "could not tell" must never read as "new seat".
    """
    app = ids.app_name(ids.slug(a.slug))
    if not ctx.fly.app_exists(app) or not ctx.fly.machines(app):
        print(f"{a.slug}: no Machine yet", file=sys.stderr)
        return 1
    print(ctx.fly.machine_image(app))
    return 0


def cmd_with_seat_lease(ctx: Ctx, a: argparse.Namespace) -> int:
    """Run a command (a reprovision) holding one seat's lease; its exit code is ours."""
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not command:
        raise ValueError("with-seat-lease needs a command after --")
    seat = ids.slug(a.slug)
    with SeatLease(ctx.store, holder_id(), seat, "reprovision"):
        ctx.log(f"{seat}: seat lease held; running {command[0]}")
        return subprocess.call(command)  # noqa: S603 - the Captain's own command line, run as given


def cmd_latest_image(ctx: Ctx, _a: argparse.Namespace) -> int:
    rel = ctx.store.latest_completed("image")
    if not rel:
        print("no image release has completed its last ring", file=sys.stderr)
        return 1
    print(rel["image_ref"])
    return 0


def cmd_status(ctx: Ctx, a: argparse.Namespace) -> int:
    rings = ctx.rings()
    seats = [seat for ring in rings for seat in ring.seats]
    rows = status.seat_rows(ctx.store, rings, status.lever_flags(ctx.fly, seats))
    if a.json:
        print(json.dumps(rows, indent=1, default=str))
        return 0
    print(status.render_table(rows))
    print(status.render_holds(ctx.store.holds()))
    return 0


def cmd_release(ctx: Ctx, a: argparse.Namespace) -> int:
    if sum(bool(x) for x in (a.release_id, a.skills, a.bundle)) != 1:
        raise Refusal("give exactly one of <release-id>, --skills <version> or --bundle <version>")
    if a.tick and (a.skills or a.bundle):
        raise ValueError("--tick takes no --skills/--bundle: `fleet release latest --tick` steps them too")
    if a.bundle:
        return cmd_release_bundle(ctx, a)
    return cmd_release_skills(ctx, a) if a.skills else cmd_release_image(ctx, a)


def cmd_releases(ctx: Ctx, a: argparse.Namespace) -> int:
    print(status.render_releases(ctx.store.recent_releases(a.limit), a.json))
    return 0


def cmd_hold(ctx: Ctx, a: argparse.Namespace) -> int:
    # The reason carries when to lift it, so whoever finds the hold can tell
    # whether it is still needed without finding the session that set it.
    reason = f"{a.reason.rstrip('. ')}. Lift when: {a.until}"
    by = owner.held_by()
    ctx.store.hold(ids.slug(a.slug), reason, by)
    ctx.log(f"{a.slug}: held by {by} ({reason})")
    return 0


def cmd_unhold(ctx: Ctx, a: argparse.Namespace) -> int:
    ctx.store.unhold(ids.slug(a.slug))
    ctx.log(f"{a.slug}: hold removed")
    return 0


def cmd_unquiesce(ctx: Ctx, a: argparse.Namespace) -> int:
    ctx.log(f"{a.slug}: {BusyGate(ctx.fly, holder_id()).clear_any_fleet(ids.slug(a.slug))}")
    return 0


COMMANDS: dict[str, Callable[[Ctx, argparse.Namespace], int]] = {
    "build": cmd_build,
    "artifacts": cmd_artifacts,
    "release": cmd_release,
    "status": cmd_status,
    "releases": cmd_releases,
    "hold": cmd_hold,
    "unhold": cmd_unhold,
    "busy": cmd_busy,
    "selftest": cmd_selftest,
    "unquiesce": cmd_unquiesce,
    "seat-image": cmd_seat_image,
    "build-epoch": cmd_build_epoch,
    "with-seat-lease": cmd_with_seat_lease,
    "bundle-base": cmd_bundle_base,
    "bundle-record": cmd_bundle_record,
    "bundle-floor": cmd_bundle_floor,
    "commit-seq": cmd_commit_seq,
    "latest-image": cmd_latest_image,
}


def dispatch(ctx: Ctx, a: argparse.Namespace) -> int:
    return COMMANDS[a.cmd](ctx, a)


class Terminated(SystemExit):
    """A termination signal, raised where the main thread is so leases unwind."""


_EXIT_SIGNALS = (signal.SIGTERM, signal.SIGHUP)


def _exit_on_signal(signum: int, _frame: object) -> None:
    # Once: a second signal (the runner sends INT then TERM, and run_fleet
    # forwards both) would raise inside the __exit__ that is deleting the lease
    # row, and the row would stay for its TTL.
    for sig in _EXIT_SIGNALS:
        signal.signal(sig, signal.SIG_IGN)
    raise Terminated(128 + signum)


def install_signal_exits() -> None:
    """Turn SIGTERM/SIGHUP into an exception so every ``with`` lease is released.

    Python's default SIGTERM kills the process where it stands: no ``__exit__``
    runs, and a seat or fleet lease stays in D1 for its full 2 h TTL. On
    2026-10-30 a cancelled release-tick run died that way holding A&P's seat
    lease, and every tick for the next two hours recorded A&P waiting_idle and
    shipped nothing to any seat behind it. SIGINT already raises
    KeyboardInterrupt, which unwinds the same way.
    """
    if threading.current_thread() is not threading.main_thread():
        return
    for sig in _EXIT_SIGNALS:
        signal.signal(sig, _exit_on_signal)


def main(argv: list[str] | None = None, ctx: Ctx | None = None) -> int:
    a = _parser().parse_args(argv)
    install_signal_exits()
    try:
        return dispatch(ctx or Ctx.default(), a)
    except Refusal as exc:
        log(f"REFUSED: {exc}")
        return 4
    except ValueError as exc:
        log(f"REFUSED: {exc}")
        return 2
    except ToolingError as exc:
        log(f"TOOLING ERROR (nothing decided): {exc}")
        return 3
    except subprocess.SubprocessError as exc:
        log(f"TOOLING ERROR (nothing decided): {exc}")
        return 3
