"""Releases go straight to the client's seat (ADR 0107, 2026-12-15 amendment).

Captain, 2026-12-15: "have releases go straight to the firm's Operator". The
client seat (ashton-price) is the first ring and takes every release kind with
no wait on its release twin (ap-staging), which still takes every release, in
a ring after the client. These tests pin that on every path a release can reach
the client: the controller's tick, a laptop full run, a laptop ``--only``, the
tasks-bundle rings, and the rings file the generator writes.

Each test names its falsifier.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from bin.lib.fleet import bundles
from bin.lib.fleet.rings import Ring, load_rings
from bin.lib.fleet.rollout import ImagePlan
from bin.lib.fleet.tick import TICK_HALTED_STANDING, TICK_PROGRESS, Ticker, plan_tick
from bin.lib.fleet.waves import Lease, Waves
from bin.tests.fleet_fakes import fresh_status, selftest_json
from bin.tests.test_fleet_release import World

OPERATOR = Path(__file__).resolve().parents[2]
CLIENT, TWIN = "ashton-price", "ap-staging"
NOW = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
DONE = {"state": "done", "finished_at": "2026-12-15T11:00:00Z"}


def _rings() -> list[Ring]:
    # The shape the generator writes today: the client first, the twin with SMD's seats.
    return [
        Ring(1, [CLIENT], 20, 0),
        Ring(2, ["pilot-smokeball", "brokery", TWIN], 1, 10),
    ]


def _world() -> World:
    w = World()
    for seat in w.store.status:
        w.store.status[seat] = {**fresh_status(), "selftest_json": selftest_json()}
    return w


def _waves(w: World, only: str | None = None) -> Any:
    plan = ImagePlan(w.rel, "3" * 40, verify="selftest", selftest_capable=True, ssh_fallback=False)
    waves = Waves(w.store, w.logs.append)  # type: ignore[arg-type]
    with Lease(w.store, "tester", w.rel["release_id"]) as lease:  # type: ignore[arg-type]
        return waves.run(_rings(), lambda s, r: w.roll.run(s, r, plan), release=w.rel, only=only,
                         parallel=1, dry_run=False, lease=None if only else lease)  # fmt: skip


def _deployed(w: World) -> list[str]:
    return [app for app, _, _ in w.fly.deploys]


# -- the controller (tick) ---------------------------------------------------------------


def test_a_release_with_no_twin_row_goes_to_the_client_first() -> None:
    # FALSIFIER: put the twin back in a ring before the client, or a twin wait
    # back in plan_tick, and the tick's first step is the twin, not the client.
    plan = plan_tick(_rings(), {}, {}, lambda seats: [], NOW)
    assert plan.code == TICK_PROGRESS and plan.seats == [CLIENT], plan.reason


def test_a_held_twin_does_not_hold_the_client() -> None:
    # FALSIFIER: make the client wait on its twin's row and a held twin keeps it waiting.
    plan = plan_tick(_rings(), {}, {TWIN: {"reason": "maintenance"}}, lambda seats: [], NOW)
    assert plan.code == TICK_PROGRESS and plan.seats == [CLIENT], plan.reason


def test_a_twin_that_failed_on_a_release_does_not_hold_the_client_on_the_next() -> None:
    # The twin rolled back release A (after the client took it). Release B is
    # published: the controller takes B to the client. FALSIFIER: put the twin
    # first again, or let a halt on an older release stop the newest one, and
    # the client never sees B.
    w = _world()
    older = w.rel
    newer = {**older, "release_id": "img-202612151100-22222222"}
    w.store.insert_release(newer)
    for seat, state in ((CLIENT, "done"), (TWIN, "rolled_back")):
        rid = f"ro-{seat}"
        w.store.start_rollout({"rollout_id": rid, "release_id": older["release_id"], "customer_slug": seat, "ring": 1})
        w.store.update_rollout(rid, state)
    assert plan_tick(_rings(), w.store.release_latest(older["release_id"]), {}, lambda s: [], NOW).code == (
        TICK_HALTED_STANDING
    )

    def do_seat_for(rel: dict) -> Any:
        plan = ImagePlan(rel, "3" * 40, verify="selftest", selftest_capable=True, ssh_fallback=False)
        return lambda s, r: w.roll.run(s, r, plan)

    ticker = Ticker(w.store, w.logs.append, w.clock)  # type: ignore[arg-type]
    ticker.run_promoting(_rings(), [newer, older], do_seat_for, "h")
    assert _deployed(w)[:1] == ["hermes-ashton-price"], w.logs
    assert CLIENT in w.store.release_done_seats(newer["release_id"])


def test_the_twin_follows_the_client_on_the_same_release() -> None:
    # FALSIFIER: drop the twin from every ring and it never takes the release.
    plan = plan_tick(_rings(), {CLIENT: DONE}, {}, lambda seats: [], NOW)
    assert plan.code == TICK_PROGRESS and TWIN in (plan.seats or []), plan.reason
    assert plan.ring is not None and plan.ring.number == 2


# -- a laptop run (Waves) ------------------------------------------------------------------


def test_only_the_client_deploys_with_no_twin_row() -> None:
    # The urgent one-seat path. FALSIFIER: a twin wait in Waves refuses it.
    w = _world()
    _waves(w, only=CLIENT)
    assert _deployed(w) == ["hermes-ashton-price"]


def test_a_full_run_reaches_the_client_first_and_the_twin_after() -> None:
    w = _world()
    result = _waves(w)
    deployed = _deployed(w)
    assert deployed[0] == "hermes-ashton-price"
    assert deployed.index("hermes-ap-staging") > 0
    assert {o.seat: o.state for o in result.outcomes}[CLIENT] == "done"


def test_a_full_run_with_the_twin_held_still_reaches_the_client() -> None:
    w = _world()
    w.store.hold(TWIN, "maintenance", "captain")
    result = _waves(w)
    states = {o.seat: o.state for o in result.outcomes}
    assert states[CLIENT] == "done" and states[TWIN] == "skipped_held"
    assert not result.halted


# -- the rings the tools read --------------------------------------------------------------


def test_the_generated_rings_put_every_client_before_its_twin_and_no_twin_first() -> None:
    rings = load_rings(OPERATOR / "fleet" / "rings.yaml", OPERATOR / "customers")
    seats = yaml.safe_load((OPERATOR / "fleet" / "seats.yaml").read_text())["seats"]
    twins = {s: e["twin_of"] for s, e in seats.items() if e["purpose"] == "release-twin"}
    assert twins, "no release twin is declared in any seat.yaml"
    ring_of = {s: r.number for r in rings for s in r.seats}
    # FALSIFIER: author the twin ring 0 again and it is first.
    assert not set(rings[0].seats) & set(twins)
    for twin, client in twins.items():
        assert ring_of[twin] > ring_of[client], (twin, client)


def test_the_tasks_bundle_rings_keep_the_client_first() -> None:
    narrowed = [r for r in bundles.authoring_rings(_rings(), {TWIN, CLIENT}) if r.seats]
    assert narrowed[0].seats == [CLIENT] and TWIN in narrowed[-1].seats
