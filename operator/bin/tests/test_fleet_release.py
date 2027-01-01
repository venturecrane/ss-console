"""`fleet release`: the rollout's decisions, driven end to end against fakes.

Each test names the falsifier it carries: the behaviour the plan requires, and
the one change to the code that would turn the test red.

  stale heartbeat -> the busy gate refuses (seat skipped waiting_idle, never deployed)
  smoke tooling error -> NO rollback, rollout halts
  smoke fail -> rollback to the from-image with the from-toml, then halt
  lease held -> a second release refuses before touching anything
  held seat -> skipped_held, never deployed
  volume_forward_compatible=0 -> a failing seat halts WITHOUT rollback
  rollback image of a lower volume epoch -> a failing seat halts WITHOUT rollback
  release of a lower volume epoch than the seat runs -> refused, nothing deployed
  heartbeat reports another image -> fail -> rollback
"""

from __future__ import annotations

import pytest

from bin.lib.fleet import busy, ids
from bin.lib.fleet import smoke as smoke_mod
from bin.lib.fleet.busy import BusyGate
from bin.lib.fleet.preflight import PreflightChecker
from bin.lib.fleet.r2 import image_key
from bin.lib.fleet.rings import Ring
from bin.lib.fleet.rollout import ImagePlan, ImageRollout
from bin.lib.fleet.runner import Refusal, Result, ToolingError
from bin.lib.fleet.smoke import Check
from bin.lib.fleet.waves import Lease, Waves
from bin.lib.fleet.smoke import FleetSideChecks
from bin.tests.fleet_fakes import (
    DIGEST,
    OLD_DIGEST,
    TARGET_REF,
    FakeFly,
    FakeR2,
    FakeSmoke,
    FakeStore,
    fresh_status,
    release,
    selftest_json,
)

RENDERED = """app = "hermes-x"
kill_signal = "SIGTERM"
kill_timeout = 300
[env]
  R2_BUCKET_CONFIG = "smd-customer-config"
  R2_SKILL_BODIES_BUCKET = "ss-operator-x-skills"
  SMD_D1_AUDIT_BINDING = "/opt/data/audit/audit.db"
"""
REQUIRED = [
    "ANTHROPIC_API_KEY",
    "R2_ACCESS_KEY_ID",
    "R2_BUCKET_CONFIG",
    "R2_SECRET_ACCESS_KEY",
    "R2_SKILL_BODIES_BUCKET",
    "SMD_D1_AUDIT_BINDING",
]
RINGS = [
    Ring(0, ["ap-staging"]),
    Ring(1, ["pilot-smokeball"]),
    Ring(2, ["scott", "brokery"]),
    Ring(3, ["ashton-price"], 1),
]


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


class World:
    def __init__(self, *smoke_checks: Check, rel: dict | None = None) -> None:
        self.store = FakeStore()
        self.r2 = FakeR2()
        self.fly = FakeFly()
        self.smoke = FakeSmoke(*smoke_checks)
        self.clock = Clock()
        self.logs: list[str] = []
        self.rel = rel or release()
        self.store.insert_release(self.rel)
        self.r2.put_json(image_key(DIGEST, "required-env.json"), {"required": REQUIRED})
        for seat in ("ap-staging", "pilot-smokeball", "scott", "brokery", "ashton-price"):
            self.store.status[seat] = fresh_status()
        self.gate = BusyGate(self.fly, "tester", self.clock.sleep, self.clock)  # type: ignore[arg-type]
        self.roll = ImageRollout(
            self.store, self.fly, self.gate, PreflightChecker(self.fly, self.r2), self.smoke,  # type: ignore[arg-type]
            lambda seat: RENDERED, self.logs.append, self.clock.sleep, self.clock,
        )  # fmt: skip

    def release_all(self, only: str | None = None, parallel: int = 1, **plan_kw):
        plan = ImagePlan(self.rel, "3" * 40, **plan_kw)
        waves = Waves(self.store, self.logs.append)  # type: ignore[arg-type]
        lease = Lease(self.store, "tester", self.rel["release_id"])  # type: ignore[arg-type]
        with lease:
            return waves.run(
                RINGS,
                lambda s, r: self.roll.run(s, r, plan),
                release=self.rel,
                only=only,
                parallel=parallel,
                dry_run=False,
                lease=lease,
            )


def deployed_images(world: World) -> list[tuple[str, str]]:
    return [(app, image) for app, image, _ in world.fly.deploys]


def test_happy_path_every_ring_done_and_release_completes() -> None:
    w = World()
    result = w.release_all()
    assert set(w.store.states().values()) == {"done"}
    assert result.completed and not result.halted
    assert [a for a, _ in deployed_images(w)] == [
        "hermes-ap-staging", "hermes-pilot-smokeball", "hermes-scott", "hermes-brokery", "hermes-ashton-price",
    ]  # fmt: skip
    assert all(img == w.rel["image_ref"] for _, img in deployed_images(w))
    # Every seat snapshotted before its deploy, and the smoke got the release's Hermes pin.
    assert len(w.fly.snapshots) == 5
    assert all(sha == "3" * 40 for _, sha in w.smoke.calls)


def test_stale_heartbeat_gate_refuses_and_the_seat_is_never_deployed() -> None:
    w = World()
    stale = {
        "lanes": [{"file": "heartbeat.json", "age_s": 4000, "running": None, "wakes_pending": 0, "daemon_alive": True}],
        "children": [],
        "crons": [],
        "errors": [],
    }
    w.fly.probe_facts["ap-staging"] = [stale]
    result = w.release_all(only="ap-staging", max_idle_wait=120)
    assert w.store.states()["ap-staging"] == "waiting_idle"
    assert w.fly.deploys == []  # FALSIFIER: treat a stale heartbeat as idle and this deploys
    assert ("ap-staging", "set") in w.fly.quiesce_calls  # it quiesced while waiting
    assert ("ap-staging", "clear") in w.fly.quiesce_calls  # and removed its marker when it gave up
    assert not result.completed


def test_busy_then_idle_waits_then_deploys() -> None:
    w = World()
    busy = {"lanes": [], "children": [{"file": "child.pid", "pid": "77", "alive": True}], "crons": [], "errors": []}
    idle = {"lanes": [], "children": [], "crons": [], "errors": []}
    w.fly.probe_facts["ap-staging"] = [busy, busy, idle]
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "done"
    assert len(w.fly.deploys) == 1


def test_smoke_tooling_error_stalls_its_seat_without_rollback_and_the_rollout_goes_on() -> None:
    w = World(Check("tooling_error", "3 checks got no verdict over ssh"))
    result = w.release_all()
    states = w.store.states()
    assert states["ap-staging"] == "tooling_error"
    # FALSIFIER: roll back on a tooling error and a second deploy (to the from-image) appears.
    assert [d for d in deployed_images(w) if d[0] == "hermes-ap-staging"] == [("hermes-ap-staging", w.rel["image_ref"])]
    # FALSIFIER: put tooling_error back in HALTING and every later seat is "halted" (2026-10-29).
    assert not result.halted and not result.completed
    assert states["pilot-smokeball"] == "done" and states["ashton-price"] == "done"


def test_failing_smoke_rolls_back_to_from_image_and_halts() -> None:
    w = World(
        Check("pass", "green"),
        Check("fail", "FAILED: matter-mixing-fence — command failed"),
        Check("pass", "re-smoke green"),
    )
    result = w.release_all()
    states = w.store.states()
    assert states["ap-staging"] == "done"
    assert states["pilot-smokeball"] == "rolled_back"
    pilot = [d for d in w.fly.deploys if d[0] == "hermes-pilot-smokeball"]
    assert [img for _, img, _ in pilot] == [w.rel["image_ref"], "registry.fly.io/hermes-pilot-smokeball:deployment-OLD"]
    assert pilot[1][2] == 'app = "hermes-pilot-smokeball"\n# the deployed toml\n'  # rolled back with the from-toml
    assert result.halted
    assert states["scott"] == "halted" and states["ashton-price"] == "halted"
    assert w.store.completed == []


def test_not_volume_forward_compatible_halts_without_rollback() -> None:
    w = World(Check("fail", "FAILED: x — command failed"), rel=release(volume_forward_compatible=0))
    w.release_all()
    assert w.store.states()["ap-staging"] == "failed"
    assert len(w.fly.deploys) == 1  # no rollback deploy


STAGING_FROM = "registry.fly.io/hermes-ap-staging:deployment-OLD"  # FakeFly.machine_image for ap-staging
FAIL = Check("fail", "FAILED: x - command failed")


def _from_image_row(w: World, **over: object) -> None:
    """Record the seat's rollback image (what Fly says it runs) as a known image release."""
    row = release(release_id="img-202610010000-00000000", image_ref=STAGING_FROM, image_digest=OLD_DIGEST)
    row.pop("volume_epoch", None)
    row.update(over)
    w.store.insert_release(row)


def test_a_later_forward_compatible_release_failing_on_a_moved_seat_halts_without_rollback() -> None:
    """ADR 0103: the seat is on epoch 2 and the release (built after the move) is
    forward-compatible; its rollback image is epoch 1, whose boot would make a
    fresh empty /opt/data/medchron and run every kind of work on it.

    FALSIFIER: drop the epoch rule from _rollback_refusal (keep only the flag)
    and a second deploy, to the epoch-1 image, appears and the state is rolled_back.
    """
    w = World(FAIL, rel=release(volume_epoch=2, volume_forward_compatible=1))
    _from_image_row(w, volume_epoch=1)
    w.release_all(only="ap-staging")
    row = next(iter(w.store.rollouts.values()))
    assert row["state"] == "failed" and row["smoke_class"] == "fail"
    assert "volume epoch 1, older than this release's epoch 2" in row["detail"]
    assert "Page the Captain" in row["detail"] and "vs_abc" in row["detail"]
    assert deployed_images(w) == [("hermes-ap-staging", w.rel["image_ref"])]  # no rollback deploy


def test_a_failing_release_rolls_back_onto_an_image_of_the_same_epoch() -> None:
    """FALSIFIER: halt whenever the release's epoch is above 1 (or compare with
    <=) and this same-epoch rollback never happens."""
    w = World(FAIL, Check("pass", "re-smoke green"), rel=release(volume_epoch=2))
    _from_image_row(w, volume_epoch=2)
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "rolled_back"
    assert deployed_images(w) == [("hermes-ap-staging", w.rel["image_ref"]), ("hermes-ap-staging", STAGING_FROM)]


def test_a_rollback_image_whose_row_has_no_epoch_counts_as_epoch_1() -> None:
    """A row built before migration 0150 carries no epoch: it is the old layout.

    FALSIFIER: read a missing epoch as "unknown, allow" (or as the release's
    own epoch) and the seat is rolled back onto the pre-move image.
    """
    w = World(FAIL, rel=release(volume_epoch=2))
    _from_image_row(w)  # no volume_epoch key at all
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "failed"
    assert len(w.fly.deploys) == 1


def test_a_rollback_image_no_release_row_names_counts_as_epoch_1() -> None:
    """FALSIFIER: skip the rule when the from-image has no release row and an
    unknown, possibly pre-move, image is trusted."""
    w = World(FAIL, rel=release(volume_epoch=2))  # FakeFly's deployment-OLD is in no row
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "failed"
    assert len(w.fly.deploys) == 1


def test_a_release_and_rollback_image_both_without_an_epoch_still_roll_back() -> None:
    """Every release before 0150: epoch 1 on both sides, the rule never fires.

    FALSIFIER: count a missing epoch as anything but 1 on one side only and
    every pre-0150 failure halts instead of rolling back.
    """
    w = World(FAIL, Check("pass", "re-smoke green"))
    _from_image_row(w)
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "rolled_back"


def test_an_unreadable_rollback_epoch_halts_instead_of_guessing() -> None:
    """FALSIFIER: let the D1 error escape and the seat is a tooling_error, which
    the tick RETRIES (a second deploy of the failing release) instead of a halt."""
    w = World(FAIL, rel=release(volume_epoch=2))

    readable = w.store.release_for_image

    def unreadable_for_the_rollback_image(ref: str) -> dict | None:
        if ref == STAGING_FROM:
            raise ToolingError("wrangler d1 execute: network down")
        return readable(ref)

    w.store.release_for_image = unreadable_for_the_rollback_image  # type: ignore[method-assign]
    w.release_all(only="ap-staging")
    row = next(iter(w.store.rollouts.values()))
    assert row["state"] == "failed" and "could not be read" in row["detail"]
    assert len(w.fly.deploys) == 1


def test_a_release_of_a_lower_epoch_than_the_seat_runs_is_refused_before_anything_is_touched() -> None:
    """A forward deploy can land a moved seat on the old layout too (a hand
    ``--only`` of an older release).

    FALSIFIER: drop the _epoch_refusal call from _run and the epoch-1 image is
    deployed onto the epoch-2 seat.
    """
    w = World(rel=release(volume_epoch=1))
    moved = release(release_id="img-202611070000-22222222", image_ref=TARGET_REF + "-moved", image_digest=OLD_DIGEST,
                    volume_epoch=2)  # fmt: skip
    w.store.insert_release(moved)
    w.store.status["ap-staging"] = fresh_status(image=moved["image_ref"] + "@" + OLD_DIGEST)
    w.release_all(only="ap-staging")
    row = next(iter(w.store.rollouts.values()))
    assert row["state"] == "failed" and "runs volume epoch 2; this release is epoch 1" in row["detail"]
    assert w.fly.deploys == [] and w.fly.snapshots == []


def test_heartbeat_reporting_another_image_is_a_fail() -> None:
    w = World()
    w.store.status_script["ap-staging"] = [fresh_status(image="registry.fly.io/hermes-ap-staging:deployment-OLD")]
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "rolled_back"


def test_no_fresh_heartbeat_is_a_timeout_not_a_rollback() -> None:
    w = World()
    stale_row = dict(fresh_status(), last_heartbeat_ts="2000-01-01T00:00:00Z")
    w.store.status_script["ap-staging"] = [stale_row]
    w.release_all(only="ap-staging")
    row = next(iter(w.store.rollouts.values()))
    assert row["state"] == "tooling_error" and row["smoke_class"] == "timeout"
    assert len(w.fly.deploys) == 1


def test_held_seat_is_skipped_and_never_deployed() -> None:
    w = World()
    w.store.hold("pilot-smokeball", "demo for the firm today", "captain")
    w.release_all()
    states = w.store.states()
    assert states["pilot-smokeball"] == "skipped_held"
    assert "hermes-pilot-smokeball" not in [a for a, _ in deployed_images(w)]
    assert states["ashton-price"] == "done"


def test_lease_held_by_another_rollout_refuses() -> None:
    w = World()
    w.store.lease_row = {"lease_name": "rollout", "holder": "someone-else", "release_id": "img-x", "expires_at": "2099"}
    with pytest.raises(Refusal, match="someone-else"):
        w.release_all()
    assert w.fly.deploys == [] and w.store.rollouts == {}


def test_expired_lease_is_taken_over() -> None:
    w = World()
    w.store.lease_row = {"lease_name": "rollout", "holder": "dead-laptop", "release_id": "img-x", "expires_at": "2000"}
    w.store.lease_expired = True
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "done"
    assert w.store.lease_row is None  # released at the end


def test_preflight_missing_required_env_refuses_before_touching() -> None:
    w = World()
    w.fly.secrets["hermes-ap-staging"] = ({"R2_ACCESS_KEY_ID"}, set())
    result = w.release_all()
    assert w.store.states()["ap-staging"] == "failed"
    assert "ANTHROPIC_API_KEY" in next(iter(w.store.rollouts.values()))["detail"]
    assert w.fly.deploys == [] and w.fly.snapshots == []
    assert result.halted


def test_undeclared_staged_secret_refuses_declared_one_passes() -> None:
    w = World()
    w.fly.secrets["hermes-ap-staging"] = ({*REQUIRED}, {"NEW_KEY"})
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "failed"
    w2 = World(rel=release(declared_secrets='["NEW_KEY"]'))
    w2.fly.secrets["hermes-ap-staging"] = ({*REQUIRED}, {"NEW_KEY"})
    w2.release_all(only="ap-staging")
    assert w2.store.states()["ap-staging"] == "done"


def _work_kind_world() -> World:
    w = World()
    w.r2.put_json("vaults/ap-staging/medchron-firm.yaml", {})
    w.r2.put_json(image_key(DIGEST, "lane-inputs.json"), {"medchron": "new"})
    w.r2.put_json(image_key(OLD_DIGEST, "lane-inputs.json"), {"medchron": "old"})
    # The seat runs the OLD image until the deploy, then reports the target.
    w.store.status_script["ap-staging"] = [
        fresh_status(image=f"{ids.FLEET_REGISTRY}:old@{OLD_DIGEST}"),
        fresh_status(),
    ]
    return w


def test_work_kind_inputs_changed_refuses_unless_accepted() -> None:
    w = _work_kind_world()
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "failed"
    assert "lane medchron" in next(iter(w.store.rollouts.values()))["detail"]
    assert w.fly.deploys == []
    w2 = _work_kind_world()
    w2.release_all(only="ap-staging", accept_kind_inputs=True)
    assert w2.store.states()["ap-staging"] == "done"


def test_work_kind_inputs_unchanged_passes() -> None:
    w = _work_kind_world()
    w.r2.put_json(image_key(OLD_DIGEST, "lane-inputs.json"), {"medchron": "new"})
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "done"


def test_a_work_kind_new_on_this_release_passes_without_acceptance() -> None:
    w = _work_kind_world()
    w.r2.put_json("vaults/ap-staging/litigation/litigation-firm.yaml", {})
    w.r2.put_json(image_key(DIGEST, "lane-inputs.json"), {"medchron": "new", "litigation": "r1"})
    w.r2.put_json(image_key(OLD_DIGEST, "lane-inputs.json"), {"medchron": "new"})
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "done"


def test_a_current_image_with_no_work_kind_digests_still_refuses() -> None:
    w = _work_kind_world()
    w.r2.delete(image_key(OLD_DIGEST, "lane-inputs.json"))
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "failed"


def test_ssh_hang_during_the_gate_is_a_tooling_error_not_a_deploy() -> None:
    w = World()
    w.fly.ssh_raises.add("ap-staging")
    result = w.release_all()
    assert w.store.states()["ap-staging"] == "tooling_error"
    assert "hermes-ap-staging" not in [app for app, _ in deployed_images(w)] and not result.halted


def test_a_deploy_that_decides_nothing_once_is_tried_again_and_the_seat_is_done() -> None:
    w = World()
    w.fly.deploy_results = [Result(1, "", "Error: context deadline exceeded")]
    w.release_all(only="ap-staging")
    # FALSIFIER: drop the retry in _deploy_saying and this seat ends tooling_error.
    assert w.store.states()["ap-staging"] == "done"
    assert len(w.fly.deploys) == 2  # the same image twice, never a rollback
    assert any("trying once more" in line for line in w.logs)


def test_a_deploy_that_decides_nothing_twice_does_not_roll_back_and_says_what_fly_said() -> None:
    w = World()
    w.fly.deploy_results = [
        Result(1, "", "Error: context deadline exceeded"),
        Result(1, "", "using FLY_API_TOKEN abc\nError: failed to update machine: 503 Service Unavailable"),
    ]
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "tooling_error"
    assert len(w.fly.deploys) == 2
    detail = _details(w)["ap-staging"]
    # FALSIFIER: keep throwing Fly's output away and the record cannot say why (2026-10-29).
    assert "503 Service Unavailable" in detail
    assert "FLY_API_TOKEN" not in detail  # a line naming a credential never reaches the record


def test_force_mid_task_skips_the_gate_loudly() -> None:
    w = World()
    w.fly.probe_facts["ap-staging"] = [
        {"lanes": [], "children": [{"file": "child.pid", "pid": "9", "alive": True}], "crons": [], "errors": []}
    ]
    w.release_all(only="ap-staging", force_mid_task=True)
    assert w.store.states()["ap-staging"] == "done"
    assert any("--force-mid-task" in line for line in w.logs)


def test_only_unknown_seat_refuses() -> None:
    w = World()
    with pytest.raises(Refusal, match="no ring"):
        w.release_all(only="nobody")


def test_parallel_ring_still_halts_and_last_ring_stays_serial() -> None:
    w = World(
        Check("pass", "a"),
        Check("pass", "b"),
        Check("fail", "FAILED: y — command failed"),
        Check("pass", "c"),
        Check("pass", "re"),
    )
    result = w.release_all(parallel=4)
    assert result.halted
    assert w.store.states()["ashton-price"] == "halted"


def test_dry_run_touches_nothing() -> None:
    w = World()
    plan = ImagePlan(w.rel, None, dry_run=True)
    waves = Waves(w.store, w.logs.append)  # type: ignore[arg-type]
    result = waves.run(
        RINGS, lambda s, r: w.roll.run(s, r, plan), release=w.rel, only=None, parallel=1, dry_run=True, lease=None
    )
    assert w.fly.deploys == [] and w.store.rollouts == {} and w.fly.quiesce_calls == []
    assert not result.completed
    assert ids.RELEASE_ID_RE.match(w.rel["release_id"])


# -- seat leases and record-based completion (2026-10-21) -------------------------------
# Falsifiers: drop the SeatLease wrapper in Waves._leased and the held-seat tests
# deploy over another holder; restore `completed = not (halted or only)` and the
# --only-completes test goes red; count waiting_idle as done and the busy-seat
# test goes red.


def _run(w: World, *, only: str | None = None, holder: str = "tester", fleet_lease: bool = True, **plan_kw):
    plan = ImagePlan(w.rel, "3" * 40, **plan_kw)
    waves = Waves(w.store, w.logs.append)  # type: ignore[arg-type]

    def walk(lease):
        return waves.run(RINGS, lambda s, r: w.roll.run(s, r, plan), release=w.rel, only=only, parallel=1,
                         dry_run=False, lease=lease, holder=holder)  # fmt: skip

    if not fleet_lease:
        return walk(None)
    with Lease(w.store, holder, w.rel["release_id"]) as lease:  # type: ignore[arg-type]
        return walk(lease)


def test_each_seat_deploy_holds_its_seat_lease_and_releases_it() -> None:
    w = World()
    seen: list[str] = []
    real = w.roll.run

    def spy(seat, ring, plan):
        row = w.store.lease(f"seat:{seat}")
        seen.append(row["holder"] if row else "")
        return real(seat, ring, plan)

    w.roll.run = spy  # type: ignore[method-assign]
    _run(w)
    assert seen == ["tester"] * 5
    assert not any(k.startswith("seat:") for k in w.store.leases)


def test_full_rollout_skips_a_seat_another_holder_is_deploying() -> None:
    w = World()
    w.store.leases["seat:scott"] = {"lease_name": "seat:scott", "holder": "reprovision@laptop", "release_id": "x"}
    result = _run(w)
    states = w.store.states()
    assert states["scott"] == "waiting_idle"
    scott = next(r for r in w.store.rollouts.values() if r["customer_slug"] == "scott")
    assert "reprovision@laptop" in scott["detail"]
    assert "hermes-scott" not in [a for a, _ in deployed_images(w)]
    assert states["ashton-price"] == "done" and not result.halted
    assert not result.completed  # scott never got it
    assert w.store.leases["seat:scott"]["holder"] == "reprovision@laptop"  # never taken over


def test_only_refuses_a_seat_another_holder_is_deploying() -> None:
    w = World()
    w.store.leases["seat:scott"] = {"lease_name": "seat:scott", "holder": "someone", "release_id": "x"}
    with pytest.raises(Refusal, match="being deployed by someone"):
        _run(w, only="scott", fleet_lease=False)
    assert w.fly.deploys == []


def test_only_runs_while_a_full_rollout_holds_the_fleet_lease() -> None:
    w = World()
    w.store.lease_row = {"lease_name": "rollout", "holder": "full-rollout", "release_id": "img-x", "expires_at": "2099"}
    _run(w, only="scott", holder="fixer", fleet_lease=False)
    assert w.store.states()["scott"] == "done"
    assert w.store.lease_row["holder"] == "full-rollout"


def test_only_fix_of_the_failed_seats_completes_the_release() -> None:
    w = World()
    w.fly.secrets["hermes-brokery"] = ({*REQUIRED}, {"TELEGRAM_BOT_TOKEN"})  # the 2026-10-20 refusal
    first = _run(w)
    assert first.halted and not first.completed
    w.fly.secrets["hermes-brokery"] = ({*REQUIRED}, set())  # the staged secret was applied
    assert not _run(w, only="brokery", fleet_lease=False).completed  # ashton-price was halted, never deployed
    assert w.store.states()["brokery"] == "done"
    assert _run(w, only="ashton-price", fleet_lease=False).completed


def test_a_busy_seat_keeps_the_release_incomplete() -> None:
    w = World()
    w.fly.probe_facts["ashton-price"] = [
        {"lanes": [], "children": [{"file": "negotiation-child.pid", "pid": "4286", "alive": True}],
         "crons": [], "errors": []}
    ]  # fmt: skip
    result = _run(w, max_idle_wait=60)
    assert w.store.states()["ashton-price"] == "waiting_idle"
    assert not result.halted and not result.completed


# -- the exit code of `fleet release --only` (review FL-1, 2026-10-27) -------------------
# release-tick.yml reports rc 0 of an urgent one-seat release as "is on the release
# and passed its self-test". FALSIFIER: return `1 if halted else 0` from
# cli._summary (the code before 2026-10-27) and a seat that was still busy, or
# held, and never deployed exits 0.


class _CliCtx:
    def __init__(self, w: World) -> None:
        self.store, self.logs = w.store, w.logs

    def log(self, msg: str) -> None:
        self.logs.append(msg)

    def rings(self) -> list[Ring]:
        return RINGS


def _cli_only(w: World, seat: str, *, dry_run: bool = False, past_hold: bool = False, **plan_kw) -> int:
    import argparse

    from bin.lib.fleet import cli

    plan = ImagePlan(w.rel, "3" * 40, dry_run=dry_run, **plan_kw)
    a = argparse.Namespace(dry_run=dry_run, only=seat, parallel=1, past_hold=past_hold)
    return cli._run_waves(_CliCtx(w), a, w.rel, lambda s, r: w.roll.run(s, r, plan), "tester")  # type: ignore[arg-type]


def _busy(w: World, seat: str) -> None:
    w.fly.probe_facts[seat] = [
        {"lanes": [], "children": [{"file": "negotiation-child.pid", "pid": "4286", "alive": True}],
         "crons": [], "errors": []}
    ]  # fmt: skip


def test_only_a_seat_still_busy_after_the_idle_wait_exits_1() -> None:
    w = World()
    _busy(w, "ashton-price")
    assert _cli_only(w, "ashton-price", max_idle_wait=60) == 1
    assert w.store.states()["ashton-price"] == "waiting_idle"
    assert "hermes-ashton-price" not in [a for a, _ in deployed_images(w)]
    assert any("ashton-price is NOT on the release: it ended waiting_idle" in m for m in w.logs)


def test_only_a_held_seat_exits_1() -> None:
    w = World()
    w.store.hold("ashton-price", "client asked", "captain")
    assert _cli_only(w, "ashton-price") == 1
    assert w.store.states()["ashton-price"] == "skipped_held"
    assert any("NOT on the release: it ended skipped_held" in m for m in w.logs)


@pytest.mark.parametrize("seat", ["ashton-price", "ap-staging"])
def test_a_named_release_goes_past_a_hold_that_still_stops_every_other_run(seat: str) -> None:
    """2026-12-31: a hold lifted for one version let the scheduled run put a newer one on the client's seat."""
    w = World()
    w.store.hold(seat, "client at work", "captain")
    assert _cli_only(w, seat, past_hold=True) == 0
    assert w.store.states()[seat] == "done"
    assert seat in w.store.holds()
    newer = dict(w.rel, release_id="img-202612312359-aaaaaaaa")
    w.store.releases[newer["release_id"]] = newer
    before = len(deployed_images(w))
    w.rel = newer
    assert _cli_only(w, seat) == 1
    assert len(deployed_images(w)) == before


@pytest.mark.parametrize(
    "argv",
    [
        ["latest", "--only", "ashton-price"],
        ["--bundle", "latest", "--only", "ashton-price"],
        ["img-202612312359-aaaaaaaa"],
        ["latest", "--tick"],
    ],
)
def test_past_a_hold_needs_one_seat_and_an_exact_version(argv: list[str]) -> None:
    from bin.lib.fleet import cli

    a = cli._parser().parse_args(["release", *argv, "--past-hold"])
    with pytest.raises(Refusal, match="one exact version to one seat"):
        cli.cmd_release(None, a)  # type: ignore[arg-type]


def test_only_a_seat_that_ends_done_exits_0() -> None:
    w = World()
    assert _cli_only(w, "ashton-price") == 0
    assert w.store.states()["ashton-price"] == "done"
    assert any("ashton-price is done on the release" in m for m in w.logs)


def test_only_dry_run_of_a_busy_seat_keeps_exit_0() -> None:
    # A dry run decides nothing and records nothing; its exit is unchanged.
    w = World()
    _busy(w, "ashton-price")
    assert _cli_only(w, "ashton-price", dry_run=True, max_idle_wait=60) == 0


# -- --verify: who decides a seat, the boot smoke or the seat's own self-test --------


def _selftest_world(tmp_path, row_over: dict | None = None, *smoke_checks: Check) -> World:
    w = World(*smoke_checks)
    w.roll.fleet_side = FleetSideChecks(w.fly, str(tmp_path), w.clock.sleep, w.clock)  # type: ignore[arg-type]
    if row_over is not None:
        for seat in w.store.status:
            w.store.status[seat] = {**fresh_status(), "selftest_json": selftest_json(**row_over)}
    return w


def _details(w: World) -> dict[str, str]:
    return {r["customer_slug"]: r["detail"] for r in w.store.rollouts.values()}


def test_bash_verify_decides_and_records_the_selftest_verdict_beside_it(tmp_path) -> None:
    w = _selftest_world(tmp_path, {})
    w.release_all(only="ap-staging", selftest_capable=True)
    assert w.store.states()["ap-staging"] == "done"
    assert w.smoke.calls  # the boot smoke ran and decided
    assert "selftest: pass" in _details(w)["ap-staging"]


def test_bash_verify_says_not_yet_when_no_selftest_row_arrived(tmp_path) -> None:
    w = _selftest_world(tmp_path)
    w.release_all(only="ap-staging", selftest_capable=True)
    assert "selftest: not yet" in _details(w)["ap-staging"]


def test_an_image_without_the_selftest_is_verified_by_bash_even_when_selftest_is_asked(tmp_path) -> None:
    w = _selftest_world(tmp_path, {})
    w.release_all(only="ap-staging", verify="selftest", selftest_capable=False)
    assert w.smoke.calls and w.store.states()["ap-staging"] == "done"
    assert "the image does not carry it" in _details(w)["ap-staging"]


def test_selftest_verify_passes_from_the_heartbeat_without_the_boot_smoke(tmp_path) -> None:
    w = _selftest_world(tmp_path, {})
    w.release_all(only="ap-staging", verify="selftest", selftest_capable=True)
    assert w.store.states()["ap-staging"] == "done"
    assert w.smoke.calls == []


def test_selftest_verify_with_a_failing_row_rolls_back(tmp_path) -> None:
    w = _selftest_world(tmp_path, {"failed_count": 1, "failed": ["retired-skills-absent"]})
    w.release_all(only="ap-staging", verify="selftest", selftest_capable=True)
    assert w.store.states()["ap-staging"] == "rolled_back"
    assert "retired-skills-absent" in _details(w)["ap-staging"]
    # The only boot smoke is the rollback re-smoke, which always uses bash.
    assert w.smoke.calls == [("ap-staging", None)]


def test_selftest_verify_with_no_row_falls_back_to_bash_which_decides(tmp_path) -> None:
    # FALSIFIER: remove the fallback and a seat whose self-test never reports
    # times out (tooling_error) instead of being judged.
    w = _selftest_world(tmp_path, None, Check("fail", "curator-disabled: command failed"))
    w.release_all(only="ap-staging", verify="selftest", selftest_capable=True)
    assert w.smoke.calls[0] == ("ap-staging", "3" * 40)
    assert w.store.states()["ap-staging"] == "rolled_back"
    assert "boot smoke fallback" in _details(w)["ap-staging"]


def test_selftest_verify_holds_a_row_from_another_code_version(tmp_path) -> None:
    w = _selftest_world(tmp_path, {"version": "9" * 40})
    w.release_all(only="ap-staging", verify="selftest", selftest_capable=True)
    # The mismatched row never passed; the fallback ran and decided.
    assert w.smoke.calls and "boot smoke fallback" in _details(w)["ap-staging"]


# -- resumable release (ADR 0096) -------------------------------------------------------


def test_a_seat_already_done_on_this_release_is_not_redeployed() -> None:
    w = World()
    first = _run(w, only="ap-staging", fleet_lease=False)
    assert w.store.states()["ap-staging"] == "done" and not first.halted
    before = len(w.fly.deploys)
    _run(w)
    # FALSIFIER: drop the done-seat skip in Waves._ring and staging deploys a second time.
    assert [d for d in w.fly.deploys[before:] if d[0] == "hermes-ap-staging"] == []
    assert len([r for r in w.store.rollouts.values() if r["customer_slug"] == "ap-staging"]) == 1
    assert w.store.states()["ashton-price"] == "done"


def test_only_still_redeploys_a_done_seat_on_request() -> None:
    w = World()
    _run(w, only="ap-staging", fleet_lease=False)
    _run(w, only="ap-staging", fleet_lease=False)
    assert [a for a, _ in deployed_images(w)] == ["hermes-ap-staging", "hermes-ap-staging"]


def test_a_hold_set_between_two_seats_stops_the_second() -> None:
    w = World()
    real = w.roll.run

    def deploy_then_someone_holds_scott(seat, ring, plan):
        out = real(seat, ring, plan)
        if seat == "pilot-smokeball":
            w.store.hold("scott", "client demo in ten minutes", "another-session")
        return out

    w.roll.run = deploy_then_someone_holds_scott  # type: ignore[method-assign]
    _run(w)
    states = w.store.states()
    # FALSIFIER: read holds once at the start of the run and scott is deployed.
    assert states["scott"] == "skipped_held"
    assert "hermes-scott" not in [a for a, _ in deployed_images(w)]
    assert states["brokery"] == "done"


def test_selftest_timeout_without_ssh_fallback_is_a_tooling_error_and_runs_no_smoke(tmp_path) -> None:
    w = _selftest_world(tmp_path, None)
    result = w.release_all(verify="selftest", selftest_capable=True, ssh_fallback=False)
    states = w.store.states()
    assert states["ap-staging"] == "tooling_error"
    assert "no ssh fallback" in _details(w)["ap-staging"]
    # FALSIFIER: keep the bash fallback in this mode and the boot smoke runs (and decides).
    assert w.smoke.calls == []
    staging = [d for d in deployed_images(w) if d[0] == "hermes-ap-staging"]
    assert len(staging) == 1  # no rollback on a missing verdict
    assert not result.halted and not result.completed


def test_rollback_without_ssh_fallback_is_reverified_by_the_selftest(tmp_path) -> None:
    w = _selftest_world(tmp_path, {"failed_count": 1, "failed": ["retired-skills-absent"]})
    w.release_all(only="ap-staging", verify="selftest", selftest_capable=True, ssh_fallback=False)
    assert w.store.states()["ap-staging"] == "rolled_back"
    # FALSIFIER: re-smoke with bash in this mode and FakeSmoke records a call.
    assert w.smoke.calls == []
    assert "self-test on the rollback image" in _details(w)["ap-staging"]


def test_the_release_verifier_defaults_to_the_seat_self_test() -> None:
    """Since 2026-10-26 a release is judged by the seat's own self-test unless
    `--verify bash` is passed: the cross-check release agreed on every seat but
    one, where the self-test was right. FALSIFIER: the old default "bash" fails."""
    from bin.lib.fleet import cli

    args = cli._parser().parse_args(["release", "img-202610260720-67b2d972"])
    assert args.verify == "selftest"
    assert cli._parser().parse_args(["release", "img-202610260720-67b2d972", "--verify", "bash"]).verify == "bash"


# -- the seats a run changed, for the spec republish (2026-11-04) -------------------------


def test_every_seat_a_run_decided_is_named_for_the_spec_republish(tmp_path, monkeypatch) -> None:
    """A release that lands an image changes what the seat's signed spec must be
    compiled against; until 2026-11-16 nothing republished it until the next push,
    and the seat reported "spec unverified" for hours. The run names every seat it
    decided in FLEET_LANDED_FILE so release-tick.yml can start the republish.
    FALSIFIER: drop landed.note from Waves._ring and the file is never written."""
    sink = tmp_path / "landed.txt"
    monkeypatch.setenv("FLEET_LANDED_FILE", str(sink))
    w = World()
    stale = {
        "lanes": [{"file": "heartbeat.json", "age_s": 4000, "running": None, "wakes_pending": 0, "daemon_alive": True}],
        "children": [],
        "crons": [],
        "errors": [],
    }
    w.fly.probe_facts["ap-staging"] = [stale]
    w.release_all(only="ap-staging", max_idle_wait=120)
    assert not sink.exists(), "a seat left waiting_idle changed nothing and is not named"
    w.fly.probe_facts.pop("ap-staging")
    w.release_all()
    assert sorted(sink.read_text(encoding="utf-8").split()) == sorted(
        ["ap-staging", "pilot-smokeball", "scott", "brokery", "ashton-price"]
    )
    sink.unlink()
    w.release_all()
    assert not sink.exists(), "a seat already done on the release was not redeployed and is not named"


# -- a release or its rollback never restarts a seat unmarked (2026-11-19, 11-22) ----------
#
# On record twice: the marker was cleared in a `finally` before the rollback, and
# the rollback deploy (and the deploy retry) restarted the seat with no gate, so a
# task that started in the gap was killed by the rollback.

_IDLE = {"lanes": [], "children": [], "crons": [], "errors": []}
_RUNNING = {"lanes": [], "children": [{"file": "child.pid", "pid": "77", "alive": True}], "crons": [], "errors": []}


def _ordered(w: World) -> list[str]:
    """Record every marker write, marker clear, busy probe and deploy on w.fly, in order."""
    events: list[str] = []
    run_python, deploy = w.fly.run_python, w.fly.deploy

    def recording_run_python(app: str, source: str, timeout: float = 90) -> Result:
        if "SMD_QUIESCE" in source and "ARGS = json.loads" in source:
            events.append("set" if '\\"action\\": \\"set\\"' in source else "clear")
        elif "SMD_BUSY_PROBE" in source:
            events.append("probe")
        return run_python(app, source, timeout)

    def recording_deploy(app: str, image: str, config_path: str) -> Result:
        events.append("deploy-old" if image.endswith("deployment-OLD") else "deploy")
        return deploy(app, image, config_path)

    w.fly.run_python = recording_run_python  # type: ignore[method-assign]
    w.fly.deploy = recording_deploy  # type: ignore[method-assign]
    return events


def _gated_before(events: list[str], deploy: str) -> bool:
    """The deploy is preceded by a marker write and then a probe, with no clear in between."""
    at = events.index(deploy)
    return events[at - 2 : at] == ["set", "probe"]


def test_a_rollback_keeps_the_marker_and_passes_the_gate_before_its_deploy() -> None:
    # FALSIFIER: put gate.clear back in _deploy_and_verify's finally and a "clear"
    # lands between the forward deploy and the rollback deploy; drop the
    # wait_idle before _deploy(from_image) and the rollback deploy follows the
    # re-smoke's work unprobed.
    w = World(Check("fail", "FAILED: x - command failed"), Check("pass", "re-smoke green"))
    events = _ordered(w)
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "rolled_back"
    assert events.count("deploy") == 1 and events.count("deploy-old") == 1
    between = events[events.index("deploy") : events.index("deploy-old")]
    assert "clear" not in between, events
    assert _gated_before(events, "deploy") and _gated_before(events, "deploy-old"), events
    # Cleared once, at the release's end: after the rollback and its re-smoke.
    assert events[-1] == "clear" and events.count("clear") == 1, events


def test_a_seat_busy_at_the_rollback_is_not_rolled_back() -> None:
    w = World(Check("fail", "FAILED: x - command failed"), Check("pass", "never reached"))
    w.fly.probe_facts["ap-staging"] = [_IDLE, _RUNNING]
    events = _ordered(w)
    result = w.release_all(only="ap-staging", max_idle_wait=120)
    assert w.store.states()["ap-staging"] == "failed" and result.halted
    assert events.count("deploy") == 1 and "deploy-old" not in events
    assert _details(w)["ap-staging"].startswith("rollback deferred, seat busy")
    assert events[-1] == "clear"


def test_a_deploy_retry_passes_the_gate_again() -> None:
    w = World()
    w.fly.deploy_results = [Result(1, "", "Error: context deadline exceeded")]
    events = _ordered(w)
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "done"
    first = events.index("deploy")
    second = events.index("deploy", first + 1)
    # FALSIFIER: drop the wait_idle before the retry and nothing is probed between the deploys.
    assert events[first + 1 : second] == ["set", "probe"], events


def test_a_seat_busy_at_the_deploy_retry_is_not_deployed_again() -> None:
    w = World()
    w.fly.deploy_results = [Result(1, "", "Error: context deadline exceeded")]
    w.fly.probe_facts["ap-staging"] = [_IDLE, _RUNNING]
    events = _ordered(w)
    w.release_all(only="ap-staging", max_idle_wait=120)
    assert w.store.states()["ap-staging"] == "tooling_error"
    assert events.count("deploy") == 1 and "deploy-old" not in events
    assert "retry deferred, seat busy" in _details(w)["ap-staging"]
    assert events[-1] == "clear"


# -- review of the branch (bug review, 2026-11-22) -------------------------------------


def _exec_breaks_after_the_first_deploy(w: World) -> None:
    """From the first deploy on, every `fly machine exec` to the seat raises (a broken image)."""
    deploy = w.fly.deploy

    def breaking_deploy(app: str, image: str, config_path: str) -> Result:
        res = deploy(app, image, config_path)
        w.fly.ssh_raises.add(app.removeprefix("hermes-"))
        return res

    w.fly.deploy = breaking_deploy  # type: ignore[method-assign]


def test_a_seat_whose_exec_is_broken_after_the_deploy_is_still_rolled_back() -> None:
    # FALSIFIER (fails on ff4e5898c): the rollback gate's exec raised, the
    # rollback deploy was skipped, and the seat was left on the broken image as
    # tooling_error.
    w = World(Check("fail", "FAILED: x - command failed"), Check("pass", "re-smoke green"))
    _exec_breaks_after_the_first_deploy(w)
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "rolled_back", _details(w)["ap-staging"]
    assert [img for _, img in deployed_images(w)][-1].endswith("deployment-OLD")


def test_a_machine_that_is_not_started_is_rolled_back_without_the_gate() -> None:
    w = World(Check("fail", "FAILED: x - command failed"), Check("pass", "re-smoke green"))
    events = _ordered(w)
    deploy = w.fly.deploy

    def stopping_deploy(app: str, image: str, config_path: str) -> Result:
        res = deploy(app, image, config_path)
        w.fly.machine_state = "stopped"
        return res

    w.fly.deploy = stopping_deploy  # type: ignore[method-assign]
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "rolled_back"
    at = events.index("deploy-old")
    assert "probe" not in events[events.index("deploy") : at], events
    assert any("rolling back ungated" in line for line in w.logs)


def test_a_broken_releases_own_symptoms_never_defer_its_rollback() -> None:
    # FALSIFIER (fails on ff4e5898c): a crash-looping gateway reads "still
    # starting", a dead daemon's beat reads stale, a store reads unreadable; the
    # full busy judgement deferred the rollback and left the seat broken.
    w = World(Check("fail", "FAILED: x - command failed"), Check("pass", "re-smoke green"))
    broken = {
        "lanes": [{"file": "heartbeat.json", "age_s": 4000, "running": None, "wakes_pending": 0, "daemon_alive": True}],
        "children": [],
        "crons": [{"name": "slot", "next_in_s": 60}],
        "gateways": [],
        "gateway_processes": [{"pid": 912, "age_s": 30}],
        "errors": ["state.db unreadable"],
    }
    w.fly.probe_facts["ap-staging"] = [_IDLE, broken]
    w.release_all(only="ap-staging", max_idle_wait=120)
    assert w.store.states()["ap-staging"] == "rolled_back", _details(w)["ap-staging"]
    assert busy.decide(broken).busy and not busy.decide_rollback(broken).busy


def test_the_marker_and_the_lease_are_renewed_before_the_verify_and_the_re_smoke() -> None:
    # FALSIFIER (fails on ff4e5898c): the marker was written once, at the gate,
    # with a 30 minute expiry, and the verify and re-smoke windows can pass it.
    w = World(Check("fail", "FAILED: x - command failed"), Check("pass", "re-smoke green"))
    w.roll.holder = "tester"
    renewed: list[str] = []
    renew = w.store.renew_lease

    def recording_renew(holder: str, name: str = "rollout") -> bool:
        renewed.append(name)
        return renew(holder, name)

    w.store.renew_lease = recording_renew  # type: ignore[method-assign]
    events = _ordered(w)
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "rolled_back"
    forward, back = events.index("deploy"), events.index("deploy-old")
    assert events[forward + 1] == "set", events  # before the verify
    assert "set" in events[back + 1 : -1], events  # before the re-smoke
    assert renewed.count("seat:ap-staging") >= 2, renewed


def test_a_deploy_retry_whose_gate_cannot_read_the_seat_still_restores_the_pointer() -> None:
    # FALSIFIER (fails on ff4e5898c): the gate's ToolingError escaped
    # _deploy_saying, skipping the branch that restores the bundle pointer.
    w = World()
    w.fly.deploy_results = [Result(1, "", "Error: context deadline exceeded")]
    _exec_breaks_after_the_first_deploy(w)
    w.release_all(only="ap-staging")
    detail = _details(w)["ap-staging"]
    assert w.store.states()["ap-staging"] == "tooling_error"
    assert "retry not made, the busy gate could not read the seat" in detail
    assert "bundle pointer untouched" in detail  # the branch that calls _unpoint ran
    assert len(w.fly.deploys) == 1


def _marker_expiries_at_each_smoke(w: World) -> list[float]:
    """At each boot smoke call: how long the newest marker written before it still had to live."""
    import json as _json

    newest: list[float] = []
    at_smoke: list[float] = []
    run_python, smoke_run = w.fly.run_python, w.smoke.run

    def recording_run_python(app: str, source: str, timeout: float = 90) -> Result:
        if "SMD_QUIESCE" in source and '\\"action\\": \\"set\\"' in source:
            args = _json.loads(_json.loads(source.split("json.loads(", 1)[1].split(")\n", 1)[0]))
            newest.append(float(args["until"]))
        return run_python(app, source, timeout)

    def recording_smoke(seat: str, expected: str | None) -> Check:
        at_smoke.append(newest[-1] - w.clock())
        return smoke_run(seat, expected)

    w.fly.run_python = recording_run_python  # type: ignore[method-assign]
    w.smoke.run = recording_smoke  # type: ignore[method-assign]
    return at_smoke


def test_the_marker_outlives_the_ssh_smoke_after_a_selftest_window(tmp_path) -> None:
    # Re-review 2026-11-22: the 20 minute self-test window, then the ssh smoke
    # (up to 45 minutes, one call) ran on a marker written for 30 minutes.
    # FALSIFIER (fails on 1bfdc755b): the marker had less left than the smoke's budget.
    w = _selftest_world(tmp_path, None, Check("fail", "x: command failed"), Check("pass", "re-smoke green"))
    left = _marker_expiries_at_each_smoke(w)
    w.release_all(only="ap-staging", verify="selftest", selftest_capable=True)
    assert "boot smoke fallback" in _details(w)["ap-staging"]
    assert len(left) == 2, left  # the fallback smoke, then the re-smoke
    assert all(s >= smoke_mod.SMOKE_TIMEOUT_S + smoke_mod.READBACK_WINDOW_S for s in left), left


def test_the_marker_outlives_the_bash_verify_smoke() -> None:
    w = World()
    left = _marker_expiries_at_each_smoke(w)
    w.release_all(only="ap-staging")
    assert w.store.states()["ap-staging"] == "done"
    assert left and left[0] >= smoke_mod.SMOKE_TIMEOUT_S + smoke_mod.READBACK_WINDOW_S, left
