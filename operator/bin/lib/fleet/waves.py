"""Rings, holds, the leases and the halt: shared by image and skills releases.

* LEASES. Two scopes in one table (fleet_lease, TTL 2 h, an expired holder is
  taken over). The FLEET lease is held by a full rollout while it walks the
  rings, so two full rollouts never race; a second one is refused, naming the
  holder. A SEAT lease (``seat:<slug>``) is held for the length of one seat's
  deploy, by a rollout and by reprovision.sh alike, so two deploys never land
  on the same seat at once. ``--only`` takes only its seat's lease: fixing one
  seat never waits for a rollout elsewhere in the fleet (2026-10-21, when a
  captain-mark restart queued behind a six-seat release for most of an hour).
  A full rollout that reaches a seat whose lease another holder has records it
  waiting_idle (no halt) and moves on; an ``--only`` against a held seat is
  refused. A killed holder frees its leases: cli.install_signal_exits turns
  SIGTERM into an unwinding exit, and release-tick.yml's run_fleet forwards the
  runner's cancel signal to fleet (2026-10-30). A lease is held from the
  moment its row is written: take_lease deletes that row if a signal or an
  error lands before __enter__ returns. The holder names its Actions
  run (``run-<id>``) so a stale lease can be traced to a finished run.
* RINGS. operator/fleet/rings.yaml order; a ring finishes before the next
  starts. ``--parallel N`` applies within a ring; the last ring is always 1.
* HOLDS. A seat in fleet_holds is skipped and recorded skipped_held. Holds are
  re-read from D1 before EVERY seat, so a hold set while a release is walking
  stops the next seat it covers, not only the next run.
* RESUME. A full run skips a seat whose latest rollout of THIS release is
  ``done`` (reported, not recorded again), so re-running a release after a halt
  continues from where it stopped. ``--only`` still redeploys on request.
* TWIN GATE (ADR 0107). A client seat whose release twin (rings.yaml
  ``twins:``) is not done on this release is not deployed: under ``--only``
  that is a refusal naming the twin, in a full run the seat ends
  ``waiting_twin`` (recorded nowhere, halts nothing, keeps the release
  incomplete). The done set is re-read for each such seat, so a twin that
  finished earlier in the same run counts. A hotfix for a client seat goes to
  its twin first: ``--only <twin>``, then ``--only <client>``.
* HALT. A seat that ends rolled_back / failed stops the rollout: seats already
  started finish, nothing new starts, and every seat not reached is recorded
  halted. A tooling_error (Fly or the self-test decided nothing about the
  release) stalls only its own seat, like waiting_idle, and the rollout goes on
  (rollout.STALLED, 2026-10-30).
* COMPLETION. Read from the records, not from one run: after any real run,
  a release whose latest rollout on EVERY ringed seat is ``done`` gets
  fleet_releases.completed_last_ring_at. So a release repaired seat by seat
  (``--only``) completes when its last seat is done, and a seat left
  waiting_idle, held or halted keeps it incomplete. provision-customer.sh
  deploys the newest completed image only to a NEW seat; an existing seat is
  redeployed on the image it already runs.
"""

from __future__ import annotations

import getpass
import os
import socket
import threading
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Any, Callable

from . import ids, landed, signals
from .d1 import LEASE_NAME, FleetStore, seat_lease_name
from .rings import Ring, parallel_for
from .rollout import SeatOutcome
from .runner import Refusal


def holder_id() -> str:
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001 - a username is decoration, never a reason to stop
        user = "unknown"
    # A lease outlives a killed holder for its TTL, so name the Actions run that
    # took it: the person reading "being deployed by" can then see that run is over.
    run = os.environ.get("GITHUB_RUN_ID", "")
    where = f"run-{run}:" if run.isdigit() else ""
    return f"{user}@{socket.gethostname().split('.')[0]}:{os.getpid()}:{where}{ids.new_id('l')}"


@dataclass
class WaveResult:
    outcomes: list[SeatOutcome] = field(default_factory=list)
    halted: bool = False
    completed: bool = False


def take_lease(
    store: FleetStore, holder: str, release_id: str, name: str, refusal: Callable[[dict[str, Any]], Refusal]
) -> None:
    """Take a lease, raising ``refusal(row)`` when another holder has it.

    The row is ours from the moment D1 writes it, not from the moment
    ``__enter__`` returns, and ``__exit__`` runs only after that return. A
    SIGTERM (raised as signals.Terminated) or a failed read-back landing inside the
    take would otherwise leave the row held for its 2 h TTL, blocking every
    release to that seat (CI run 49183272573 showed the window on the test
    holder; the real leases had the same one). So any interruption between the
    write and the return deletes our row before it propagates. The delete is by
    holder, so it never frees a lease someone else holds, and a failure of the
    delete itself is swallowed so the interruption is what gets reported. The
    caller's ``__enter__`` must do nothing after this returns but return.
    """
    try:
        row = store.acquire_lease(holder, release_id, name)
        theirs = row or {}
        if theirs.get("holder") == holder:
            return
    except BaseException:
        try:
            store.release_lease(holder, name)
        except Exception:  # noqa: BLE001 - the interruption is the error to report; the TTL is the backstop
            pass
        raise
    raise refusal(theirs)


class Lease:
    """The fleet lease: one full rollout walking the rings at a time."""

    def __init__(self, store: FleetStore, holder: str, release_id: str) -> None:
        self.store, self.holder, self.release_id = store, holder, release_id

    @staticmethod
    def _refusal(row: dict[str, Any]) -> Refusal:
        return Refusal(
            f"another rollout holds the fleet lease: {row.get('holder', 'unknown')} (release {row.get('release_id')}, "
            f"expires {row.get('expires_at')}). One full rollout at a time; "
            "--only <seat> does not need it."
        )

    def __enter__(self) -> "Lease":
        take_lease(self.store, self.holder, self.release_id, LEASE_NAME, self._refusal)
        return self

    def renew(self) -> None:
        if not self.store.renew_lease(self.holder):
            raise Refusal("lost the fleet lease mid-rollout (expired and taken by another holder); stopping")

    def __exit__(self, *exc: object) -> None:
        self.store.release_lease(self.holder)


class SeatHeld(Refusal):
    """Another holder is deploying this seat right now."""


class SeatLease:
    """One seat's lease, held for the length of one deploy of that seat."""

    def __init__(self, store: FleetStore, holder: str, seat: str, release_id: str) -> None:
        self.store, self.holder, self.release_id = store, holder, release_id
        self.seat, self.name = seat, seat_lease_name(seat)

    def _refusal(self, row: dict[str, Any]) -> Refusal:
        return SeatHeld(
            f"{self.seat} is being deployed by {row.get('holder', 'unknown')} "
            f"(for {row.get('release_id')}, lease expires {row.get('expires_at')})"
        )

    def __enter__(self) -> "SeatLease":
        take_lease(self.store, self.holder, self.release_id, self.name, self._refusal)
        return self

    def __exit__(self, *exc: object) -> None:
        self.store.release_lease(self.holder, self.name)


# After a cancel, how long a parallel ring's workers get to stop at their next
# wait or step before the main thread deletes the seat leases they still hold.
# Well under the runner's ~10 s between its cancel and its kill.
CANCEL_GRACE_S = 3.0


class Waves:
    def __init__(self, store: FleetStore, log: Callable[[str], None]) -> None:
        self.store = store
        self.log = log
        self.only: str | None = None
        # Seat leases a worker may hold, registered before the take: the main
        # thread frees whatever is left here when a cancel outlasts the grace.
        self._seat_leases: set[tuple[str, str]] = set()
        self._seat_leases_lock = threading.Lock()

    def run(
        self,
        rings: list[Ring],
        do_seat: Callable[[str, int], SeatOutcome],
        *,
        release: dict[str, Any],
        only: str | None,
        parallel: int,
        dry_run: bool,
        lease: Lease | None,
        holder: str | None = None,
    ) -> WaveResult:
        """Walk the rings. ``holder`` (None only in a dry run) takes each seat's lease."""
        self.only = only
        done = set() if only else self.store.release_done_seats(release["release_id"])
        result = WaveResult()
        halt = threading.Event()
        for ring in rings:
            seats = [s for s in ring.seats if only is None or s == only]
            if not seats:
                continue
            self.log(f"ring {ring.number}: {', '.join(seats)}")
            if halt.is_set():
                result.outcomes += [self._mark_halted(release, s, ring.number, dry_run) for s in seats]
                continue
            seat_run = self._leased(do_seat, release, holder, refuse_held=only is not None, dry_run=dry_run)
            result.outcomes += self._ring(ring, seats, done, seat_run, release, parallel, dry_run, lease, halt)
        result.halted = halt.is_set()
        if only and not any(o.seat == only for o in result.outcomes):
            raise Refusal(f"{only} is in no ring (operator/fleet/rings.yaml) or is not a live seat")
        if not dry_run:
            every = {s for ring in rings for s in ring.seats}
            result.completed = every <= self.store.release_done_seats(release["release_id"])
        return result

    def _leased(self, do_seat: Callable[[str, int], SeatOutcome], release: dict[str, Any], holder: str | None,
                *, refuse_held: bool, dry_run: bool) -> Callable[[str, int], SeatOutcome]:  # fmt: skip
        """Wrap one seat's deploy in that seat's lease.

        A seat another holder is deploying is never touched. Under --only that is
        a refusal (the one seat asked for cannot be done); in a full rollout the
        seat is recorded waiting_idle, which does not halt and keeps the release
        incomplete until that seat is done.
        """
        if dry_run or holder is None:
            return do_seat

        def run(seat: str, ring: int) -> SeatOutcome:
            key = (holder, seat_lease_name(seat))
            with self._seat_leases_lock:
                self._seat_leases.add(key)
            try:
                with SeatLease(self.store, holder, seat, release["release_id"]):
                    signals.check()  # never start a seat's deploy after a cancel
                    return do_seat(seat, ring)
            except SeatHeld as exc:
                if refuse_held:
                    raise
                return self._record(release, seat, ring, "waiting_idle", str(exc), dry_run)
            finally:
                with self._seat_leases_lock:
                    self._seat_leases.discard(key)

        return run

    def _ring(self, ring: Ring, seats: list[str], done: set[str], do_seat: Callable[[str, int], SeatOutcome],
              release: dict[str, Any], parallel: int, dry_run: bool, lease: Lease | None, halt: threading.Event) -> list[SeatOutcome]:  # fmt: skip
        def one(seat: str) -> SeatOutcome:
            signals.check()  # a seat not begun before a cancel is never begun
            if halt.is_set():
                return self._mark_halted(release, seat, ring.number, dry_run)
            if seat in done:
                self.log(f"{seat}: already done on {release['release_id']}; not redeployed")
                return SeatOutcome(seat, "done", "already done on this release; not redeployed")
            # Read now, not at the start of the run: a hold set a minute ago counts.
            hold = self.store.holds().get(seat)
            if hold is not None:
                return self._mark_held(release, seat, ring.number, hold, dry_run)
            waiting = self._twin_waiting(ring, seat, release)
            if waiting is not None:
                return waiting
            out = do_seat(seat, ring.number)
            if not dry_run:
                landed.note(seat, out.state)
            if out.halts:
                halt.set()
            if lease is not None:
                lease.renew()
            return out

        width = parallel_for(ring, parallel)
        if width == 1:
            return [one(s) for s in seats]
        pool = ThreadPoolExecutor(max_workers=width)
        futures = [pool.submit(one, s) for s in seats]
        try:
            outcomes = [f.result() for f in futures]
        except BaseException:
            if signals.CANCELLED.is_set():
                self._stop_workers(pool, futures)
            else:
                pool.shutdown(wait=True)
            raise
        pool.shutdown(wait=True)
        return outcomes

    def _stop_workers(self, pool: ThreadPoolExecutor, futures: list[Future[SeatOutcome]]) -> None:
        """A cancel reached the main thread: stop the ring's workers and free their seat leases.

        Signals are raised only in the main thread, so the workers learn of the
        cancel from signals.CANCELLED: no queued seat starts, and a worker in a
        wait (pause) or at a step boundary (check) unwinds through its SeatLease.
        One inside a long step (a deploy command) cannot be stopped here; after
        CANCEL_GRACE_S its lease is deleted from this thread, so no seat is left
        held for the TTL whatever the worker is doing when the runner kills it.
        """
        pool.shutdown(wait=False, cancel_futures=True)
        wait(futures, timeout=CANCEL_GRACE_S)
        with self._seat_leases_lock:
            left = sorted(self._seat_leases)
        for holder, name in left:
            try:
                self.store.release_lease(holder, name)
                self.log(f"cancelled: freed {name} for a worker still inside a step")
            except Exception as exc:  # noqa: BLE001 - one failed delete must not keep the others held
                self.log(f"cancelled: could not free {name}: {exc}; it expires with its TTL")

    def _twin_waiting(self, ring: Ring, seat: str, release: dict[str, Any]) -> SeatOutcome | None:
        """The twin gate: an outcome when ``seat``'s release twin is not done on ``release``, else None."""
        twin = ring.twins.get(seat)
        if twin is None or twin in self.store.release_done_seats(release["release_id"]):
            return None
        why = (
            f"its release twin {twin} is not done on {release['release_id']}; "
            f"a client seat takes only a release its twin has proved (ADR 0107). Run --only {twin} first"
        )
        if self.only:
            raise Refusal(f"{seat}: {why}")
        self.log(f"{seat}: WAITING_TWIN {why}")
        return SeatOutcome(seat, "waiting_twin", why)

    def _record(
        self, release: dict[str, Any], seat: str, ring: int, state: str, detail: str, dry_run: bool
    ) -> SeatOutcome:
        self.log(f"{seat}: {state.upper()} {detail}")
        if not dry_run:
            rid = ids.new_id("ro")
            self.store.start_rollout({"rollout_id": rid, "release_id": release["release_id"], "customer_slug": seat, "ring": ring,
                                      "to_image": release.get("image_ref"), "to_skills_version": release.get("skills_version")})  # fmt: skip
            self.store.update_rollout(rid, state, detail=detail)
        return SeatOutcome(seat, state, detail)

    def _mark_held(
        self, release: dict[str, Any], seat: str, ring: int, hold: dict[str, Any], dry_run: bool
    ) -> SeatOutcome:
        return self._record(
            release, seat, ring, "skipped_held", f"held by {hold.get('held_by')}: {hold.get('reason')}", dry_run
        )

    def _mark_halted(self, release: dict[str, Any], seat: str, ring: int, dry_run: bool) -> SeatOutcome:
        return self._record(
            release, seat, ring, "halted", "not reached: the rollout halted at an earlier seat", dry_run
        )
