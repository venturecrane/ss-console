"""The busy gate: never restart a seat in the middle of a task.

Read LIVE, by `fly machine exec` (HTTPS, no tunnel), at the moment of decision, by the shipped
remote_busy_probe.py (works on images that predate any fleet tooling). D1's
heartbeat columns are a dashboard, not a gate: a heartbeat is minutes old by
construction, and on images before the kind of work beat threads a running chronology's
heartbeat goes stale for the whole run.

BUSY means any of:
  * a kind's task child pid is alive, or a kind heartbeat names a running task;
  * a kind of work has wakes pending (a finished task's notice not yet sent);
  * a DELIVER turn started in the last TURN_BUSY_S and its reply is not yet
    seen (the wake is consumed, so the kind of work reads idle while the turn sends);
  * a live gateway reports turns in flight: an answer to an inbound email is
    no kind of work and no cron. Asked live first (the gateway's ``active-work`` control
    verb, what Hermes' own restart guard asks); the ``active_agents`` snapshot in
    gateway_state.json is read only from a gateway that does not answer it;
  * a gateway process is still STARTING: no gateway_state.json names its pid
    as running or degraded. Hermes' startup runs state.db maintenance under a
    progress lease held in its own memory (``state_db_auto_sweep`` and its
    siblings); a restart then starts it over (captain-mark 2026-11-09: 16
    minutes, and a release replaced the Machine mid-startup). One starting for
    longer than GATEWAY_STARTING_MAX_S is wedged, not working, and is not busy:
    a release is then the remedy, not the harm;
  * a kind daemon is alive but its heartbeat is STALE: it cannot be shown idle,
    so it is treated as busy (a stale heartbeat never reads as idle), unless
    the live daemon started after that beat was written: then it is a kind of work the
    daemon does not run, left on the volume, and says nothing about now;
  * a managed cron (``op-managed:``) fires within the window, or fired within
    the last few minutes (its turn may still be running in the gateway);
  * a client workspace's seat call is in flight (2026-12-14: a scheduled slot failed three times in one day,
    at 09:20, 10:21 and 12:04 MST, and a revision task was mid-read at the 12:04 restart). The workspace is
    another app this run holds no token for (ADR 0054), so its calls show themselves on the seat: each runs
    under the release guard's shell, whose argument names the most the call can run (seat/wire/seat_bound.py).
    The marker says ``"workspace": true`` only while nothing else holds the release (BusyGate
    ``_hold_workspace``), and only then does the guard refuse a new call, so a release waiting on the seat's
    own work never holds the workspace back, and the idle verdict always comes from a probe taken after the
    workspace was held. Only calls already running hold the release, and each for at most its own bound: one older than that (plus WORKSPACE_CALL_SLACK_S), or than
    WORKSPACE_CALL_MAX_S whatever it claims, is not waited on. It is said as a note, and the seat's outcome
    names it (take_pause_note), so a call the seat's ``timeout`` failed to stop never holds releases;
  * a store the probe needed could not be read (cannot evaluate is not idle).

IDLE without a probe: the app has no Machine yet (a successful listing with zero
Machines). A FAILED listing is a tooling error, never idle.

QUEUED work is not busy: the queues live on the volume (/run/smd-tasks is a
bind mount of it) and survive the restart.

The quiesce marker (no new claims; expires on its own) is written BEFORE the
first probe, every time, and the gate answers idle only from a probe taken after
the marker stood. A first probe that read idle used to return with no marker
(2026-11-19 and 11-22): queued and between-retry tasks read idle by design, so a
kind of work could claim one between the check and the restart, and the restart killed
it. Busy -> keep the marker ahead of its expiry and poll until idle, up to a
cap. The cap ends in WAITING_IDLE: the seat is skipped with the reason, never
deployed mid-task. The caller clears the marker once its release has decided
(after any rollback); ``--force-mid-task`` skips the gate, loudly.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import drain, ids, signals
from .fly import Fly
from .runner import ToolingError, looks_like_transport_failure

HERE = Path(__file__).resolve().parent
PROBE_MARK = "SMD_BUSY_PROBE "
STALE_AFTER_S = 300.0
# The cron windows must leave a gap inside the tightest managed schedule. Couples
# seats run slot crons every 15 minutes; 600 + 300 left no gap at all, so the
# gate could never pass there (captain-mark, 2026-10-19). Ahead covers one
# restart (deploy + boot, ~5 min observed on smd-staging); behind covers a
# slot's own turn. 360 + 120 leaves 7 minutes in every quarter hour, and the
# 30 s poll lands in it.
CRON_AHEAD_S = 360.0
CRON_BEHIND_S = 120.0
# A consumed wake is a gateway turn still sending (2026-11-02, A&P: a restart
# 10 s after seven offer-email turns started lost four). Busy until its reply is
# seen in Sent Items, at most this long: a reply that never shows is the reply
# watch's page, not a reason to hold every release.
TURN_BUSY_S = 600.0
# A gateway turn count is believed unless the gateway has written no
# conversation message for this long. A live turn writes as it goes (its
# prompt, each tool call, the reply); a count with half an hour of silence
# behind it is one the gateway never released (captain-mark 2026-11-02: an
# interrupted reply left 2 "turns" on an idle seat and the gate held a fix for
# 30 minutes). Unknown silence (no reading) still counts as busy.
GATEWAY_QUIET_S = 1800.0
# A gateway still starting after this long is wedged (Hermes' own watchdog
# exits a startup that holds no progress lease well before it, and a phase that
# is working renews its lease): the gate stops waiting on it.
GATEWAY_STARTING_MAX_S = 1800.0
QUIESCE_TTL_S = 1800.0
# A workspace call is waited on for its own bound (the seat's ``timeout`` and kill grace, which it names) and
# this much more; never past WORKSPACE_CALL_MAX_S, the longest bound any workspace call takes (an hour, the
# litigation store's stream) and its slack, whatever a call claims.
WORKSPACE_CALL_SLACK_S = 60.0
WORKSPACE_CALL_MAX_S = 3600.0 + WORKSPACE_CALL_SLACK_S
POLL_S = 30.0
# A wait can run for an hour of ssh calls; one of them losing its connection to
# Fly's API says nothing about the seat (captain-mark, 2026-10-26: one
# `api.machines.dev ... EOF` mid-wait halted ring 2). A transport failure is
# retried this many times in a row, a poll apart, before it halts the release.
# Anything else (the probe ran and answered nonsense, the marker was refused)
# halts at once, and a failure that persists still halts.
TRANSPORT_ATTEMPTS = 3


# A seat whose app exists but has no Machine yet (a first provision, before its
# first deploy) cannot be running anything: idle, not a tooling error (smd-guide,
# 2026-11-10, needed FLEET_FORCE_MID_TASK=1 for its first provision). Only a
# listing that SUCCEEDED with zero Machines reads this way: a listing that failed
# (API, auth, timeout) raises from Fly.machines and stays a tooling error.
NO_MACHINE_REASON = "no Machine yet; nothing can be running"


class TransportFailure(ToolingError):
    """The call never reached the seat: Fly's API, agent or ssh layer dropped it."""


@dataclass
class Verdict:
    busy: bool
    reasons: list[str] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    # What the probe saw that is NOT work (a stale task-child pidfile): said, never busy.
    notes: list[str] = field(default_factory=list)
    # A workspace call past its own bound: also in notes, and named in the seat's outcome (take_pause_note).
    overdue: list[str] = field(default_factory=list)
    # The reasons that are client workspace calls in flight (also in reasons).
    workspace: list[str] = field(default_factory=list)


def _work_kind_reasons(work_kind: dict[str, Any], stale_after: float) -> list[str]:
    name = work_kind.get("file", "?")
    out = []
    if work_kind.get("running"):
        out.append(f"{name}: running task {work_kind['running']}")
    if int(work_kind.get("wakes_pending") or 0) > 0:
        out.append(f"{name}: {work_kind['wakes_pending']} wake(s) pending")
    age = work_kind.get("age_s")
    # A file the live daemon never wrote is a kind of work it does not run (ADR 0100: a
    # seat that stopped authoring a kind of work keeps the old beat on the volume). A
    # running task still shows as its child pid above.
    leftover = work_kind.get("written_before_daemon") is True
    if work_kind.get("daemon_alive") and not leftover and (age is None or float(age) > stale_after):
        out.append(f"{name}: heartbeat stale ({age}s) with its daemon alive; cannot show it idle")
    return out


def _cron_reasons(cron: dict[str, Any], ahead: float, behind: float) -> list[str]:
    nxt, last = cron.get("next_in_s"), cron.get("last_ago_s")
    if nxt is not None and -behind <= float(nxt) <= ahead:
        return [f"cron {cron['name']} fires in {float(nxt):.0f}s"]
    if last is not None and 0 <= float(last) <= behind:
        return [f"cron {cron['name']} fired {float(last):.0f}s ago; its turn may still be running"]
    return []


def _starting_reasons(facts: dict[str, Any]) -> list[str]:
    """A gateway process that no live record names as serving is still starting."""
    serving: set[int] = set()
    for gw in facts.get("gateways") or []:
        if gw.get("alive") and gw.get("state") in ("running", "degraded"):
            try:
                serving.add(int(gw.get("pid")))
            except (TypeError, ValueError):
                continue
    procs = list(facts.get("gateway_processes") or [])
    seen = {p.get("pid") for p in procs}
    # A live record that says "starting" counts even when the process scan did not
    # find its process (a launch shape the scan does not recognise).
    for gw in facts.get("gateways") or []:
        if gw.get("alive") and gw.get("state") == "starting" and gw.get("pid") not in seen:
            procs.append({"pid": gw.get("pid"), "age_s": gw.get("age_s")})
    out = []
    for proc in procs:
        age = proc.get("age_s")
        if proc.get("pid") in serving or (isinstance(age, (int, float)) and float(age) > GATEWAY_STARTING_MAX_S):
            continue
        when = f" for {float(age):.0f}s" if isinstance(age, (int, float)) else ""
        out.append(f"gateway pid {proc.get('pid')} is still starting{when}; a restart now would start it over")
    return out


def _child_reasons(facts: dict[str, Any]) -> list[str]:
    return [
        f"{child.get('file')}: task child pid {child.get('pid')} alive"
        for child in facts.get("children") or []
        if child.get("alive")
    ]


def _stale_notes(facts: dict[str, Any]) -> list[str]:
    """A task-child pidfile the probe did not believe (its pid dead, or the file
    older than this boot): a daemon killed mid-task left it. Not work: a restart
    cuts nothing off, so it never holds a release or defers a rollback."""
    out = []
    for child in facts.get("children") or []:
        if child.get("stale"):
            why = "written before this boot" if child.get("before_boot") else "its pid is not running"
            out.append(f"{child.get('file')}: stale pidfile (pid {child.get('pid')}, {why}); not counted as work")
    return out


def _gateway_reasons(facts: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    for gw in facts.get("gateways") or []:
        live = gw.get("live")
        if gw.get("alive") and isinstance(live, dict):
            # The gateway answered its own active-work verb: that is the count, in
            # both directions (a stale file count is not work; a live unit is work
            # even when the file says 0). Older gateways fall through to the file.
            kinds = [str(k) for k in live.get("active_work") or []]
            try:
                count = max(int(live.get("active_agents") or 0), len(kinds))
            except (TypeError, ValueError):
                count = max(1, len(kinds))  # an unreadable count is never idle
            if count > 0:
                what = ", ".join(kinds) if kinds else "unnamed"
                reasons.append(f"{gw.get('file')}: the gateway is running {count} turn(s) (live: {what})")
            continue
        try:
            active = int(gw.get("active_agents") or 0)
        except (TypeError, ValueError):
            active = 0
        quiet = gw.get("quiet_s")
        leaked = isinstance(quiet, (int, float)) and float(quiet) > GATEWAY_QUIET_S
        if gw.get("alive") and active > 0 and not leaked:
            reasons.append(f"{gw.get('file')}: the gateway is running {active} turn(s)")
    return reasons


def _workspace_calls(facts: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(busy reasons, notes) for the client workspace's seat calls in flight: each within its own bound holds
    the release; one past it, or with no age or bound read, is named and not waited on."""
    reasons, notes = [], []
    for call in facts.get("workspace_calls") or []:
        age, most = call.get("age_s"), call.get("most_s")
        what = f"client workspace seat call (pid {call.get('pid')})"
        if not isinstance(age, (int, float)):
            reasons.append(f"{what} in flight, its age unread")  # cannot evaluate is not idle
            continue
        cap = WORKSPACE_CALL_MAX_S
        if isinstance(most, (int, float)) and most > 0:
            cap = min(cap, float(most) + WORKSPACE_CALL_SLACK_S)
        if float(age) <= cap:
            reasons.append(f"{what} in flight for {float(age):.0f}s; the release waits for it to end")
        else:
            notes.append(
                f"{what} has run {float(age):.0f}s, past its {cap:.0f}s bound; the release goes ahead without it "
                "(the seat's timeout did not stop it)"
            )
    return reasons, notes


def _turn_reasons(facts: dict[str, Any]) -> list[str]:
    reasons = []
    for turn in facts.get("turns") or []:
        ago = turn.get("sent_ago_s")
        if turn.get("reply_open") and ago is not None and 0 <= float(ago) <= TURN_BUSY_S:
            reasons.append(f"{turn.get('file')}: DELIVER turn started {float(ago):.0f}s ago, its reply not yet seen")
    return reasons


def _mail_reasons(facts: dict[str, Any]) -> list[str]:
    """An email on its way into the gateway: a turn about to start, not yet counted as one."""
    left = float(facts.get("forwarding_s") or 0)
    return [f"an email is being handed to the gateway (clears within {left:.0f}s)"] if left > 0 else []


def decide(
    facts: dict[str, Any],
    stale_after: float = STALE_AFTER_S,
    ahead: float = CRON_AHEAD_S,
    behind: float = CRON_BEHIND_S,
    target: dict[str, str] | None = None,
) -> Verdict:
    """Busy for a forward release. ``target``: the release's kind fingerprints, which
    decide whether a task paused for a release may count as idle (drain.paused_reasons)."""
    reasons = _child_reasons(facts)
    for work_kind in facts.get("lanes") or []:
        reasons.extend(_work_kind_reasons(work_kind, stale_after))
    for cron in facts.get("crons") or []:
        reasons.extend(_cron_reasons(cron, ahead, behind))
    reasons += _gateway_reasons(facts) + _starting_reasons(facts) + _turn_reasons(facts) + _mail_reasons(facts)
    reasons += drain.paused_reasons(facts, target)
    calls, overdue = _workspace_calls(facts)
    reasons += calls
    for err in facts.get("errors") or []:
        reasons.append(f"cannot evaluate: {err}")
    return Verdict(bool(reasons), reasons, facts, _stale_notes(facts) + overdue, overdue, calls)


def decide_rollback(facts: dict[str, Any]) -> Verdict:
    """Busy for a ROLLBACK: only work a restart would really cut off.

    A live task child, a gateway turn in flight, a DELIVER turn still sending, a client workspace's seat call
    in flight (within its bound).
    Everything else ``decide`` counts (a gateway still starting, a stale kind of work
    heartbeat, a store it could not read, a cron window, an email being tried
    against the gateway) is what a broken
    release looks like from outside: a crash-looping gateway is "starting" with
    a new pid every time. Waiting on those would leave the seat on the broken
    image for the whole idle wait and then not roll it back at all.
    """
    calls, overdue = _workspace_calls(facts)
    reasons = _child_reasons(facts) + _gateway_reasons(facts) + _turn_reasons(facts) + calls
    return Verdict(bool(reasons), reasons, facts, _stale_notes(facts) + overdue, overdue, calls)


def parse_probe(stdout: str) -> dict[str, Any]:
    for line in stdout.splitlines():
        if line.startswith(PROBE_MARK):
            return json.loads(line[len(PROBE_MARK) :])
    raise ToolingError("busy probe returned no verdict line (ssh failed or the probe did not run)")


MARKER_PREFIX = "fleet:"


def quiesce_source(
    action: str,
    by: str,
    until: float = 0.0,
    reason: str = "",
    prefix: str | None = None,
    drain_work_kinds: dict[str, str] | None = None,
    workspace: bool = False,
    restarted: bool = False,
) -> str:
    """The seat-side marker writer with its ARGS. ``drain_lanes`` non-empty adds the marker's
    ``drain`` key, ``{"<kind>": "<target fingerprint>"}`` (drain.py); ``workspace`` its
    ``"workspace": true``, which holds the client workspace's new seat calls back (seat/wire/seat_bound.py) and, until
    ``restarted`` is said too, new mail (the overlay's shared/release_hold.py)."""
    args: dict[str, Any] = {"action": action, "by": by, "until": until, "reason": reason, "prefix": prefix}
    if drain_work_kinds:
        args["drain"] = dict(drain_work_kinds)
    if workspace:
        args["workspace"] = True
    if restarted:
        args["restarted"] = True
    body = (HERE / "remote_quiesce.py").read_text(encoding="utf-8")
    # A JSON string literal is also a valid Python string literal.
    return "import json\nARGS = json.loads(" + json.dumps(json.dumps(args)) + ")\n" + body


class BusyGate:
    """Probe, quiesce, wait. One instance per rollout."""

    def __init__(
        self,
        fly: Fly,
        holder: str,
        sleep: Callable[[float], None] = signals.pause,
        clock: Callable[[], float] = time.time,
        drain_work_kinds: frozenset[str] | None = None,
    ) -> None:
        self.fly = fly
        self.holder = MARKER_PREFIX + holder
        self.sleep = sleep
        self.clock = clock
        self.probe_source = (HERE / "remote_busy_probe.py").read_text(encoding="utf-8")
        # The kinds a release may pause (operator/fleet/drain-work-kinds.yaml), read when first needed.
        self._drain_work_kinds = drain_work_kinds
        # Per seat, until clear(): the release's kind fingerprints, and the drain the marker carries.
        self._target: dict[str, dict[str, str]] = {}
        self._drain: dict[str, dict[str, str]] = {}
        self._drain_at: dict[str, float] = {}
        # Per seat, until taken: the line saying a task paused for this release (take_pause_note).
        self._pause_note: dict[str, str] = {}
        # Per seat, until taken: the workspace calls past their bound the release did not wait on.
        self._overdue: dict[str, str] = {}
        # The seats whose marker holds the client workspace's new seat calls back (_hold_workspace).
        self._ws: set[str] = set()
        # The seats this release has restarted: their mail goes through again (restarted).
        self._up: set[str] = set()

    def take_pause_note(self, seat: str) -> str:
        """ "" or one line naming each task that paused for this release: its kind, its task id
        and the seconds from the pause request to the idle read, and each client workspace seat
        call the release went ahead without (past its own bound). The release puts it in the
        seat's outcome, so the tick summary and `fleet status` show every pause and resume."""
        return "; ".join(x for x in (self._pause_note.pop(seat, ""), self._overdue.pop(seat, "")) if x)

    def _note_overdue(self, seat: str, verdict: Verdict, log: Callable[[str], None]) -> None:
        if verdict.overdue:
            self._overdue[seat] = "; ".join(verdict.overdue)
            log(f"{seat}: WARNING {self._overdue[seat]}")

    def _note_pause(self, seat: str, verdict: Verdict, log: Callable[[str], None]) -> None:
        asked = self._drain.get(seat)
        if not asked or seat not in self._drain_at:
            return
        took = self.clock() - self._drain_at[seat]
        tasks = [j for j in drain.paused_tasks(verdict.facts)[0] if j["work_kind"] in asked]
        if not tasks:
            return  # the task ended on its own after the ask: nothing paused, nothing to say
        named = ", ".join(f"{j['work_kind']} job {j['task_id']}" for j in tasks)
        self._pause_note[seat] = f"paused for this release: {named}, idle {took:.0f}s after the pause was asked"
        log(f"{seat}: {self._pause_note[seat]}")

    def set_target(self, seat: str, fingerprints: dict[str, str]) -> None:
        """The kind fingerprints of the bundle this release leaves the seat on (drain.work_kind_fingerprints)."""
        self._target[seat] = dict(fingerprints)

    def _judge(self, seat: str) -> Callable[[dict[str, Any]], Verdict]:
        target = self._target.get(seat)
        return lambda facts: decide(facts, target=target)

    def probe(self, seat: str, judge: Callable[[dict[str, Any]], Verdict] | None = None) -> Verdict:
        judge = judge or self._judge(seat)
        if not self.fly.machines(ids.app_name(seat)):
            return Verdict(False, [NO_MACHINE_REASON], {"machines": 0})
        with signals.reading():  # the probe only reads: cut short, it leaves the seat as it was
            res = self.fly.run_python(ids.app_name(seat), self.probe_source)
        if not res.ok and PROBE_MARK not in res.stdout:
            if looks_like_transport_failure(res):
                raise TransportFailure(f"busy probe on {seat} failed (transport): {res.text.strip()[-300:]}")
            raise ToolingError(f"busy probe on {seat} failed (rc={res.rc}): {res.text.strip()[-300:]}")
        return judge(parse_probe(res.stdout))

    def quiesce(self, seat: str, reason: str, ttl: float = QUIESCE_TTL_S) -> None:
        src = quiesce_source(
            "set",
            self.holder,
            self.clock() + ttl,
            reason,
            drain_work_kinds=self._drain.get(seat),
            workspace=seat in self._ws,
            restarted=seat in self._up,
        )
        res = self.fly.run_python(ids.app_name(seat), src)
        if "SMD_QUIESCE set" not in res.stdout and "SMD_QUIESCE no-run-dir" not in res.stdout:
            if not res.ok and looks_like_transport_failure(res):
                raise TransportFailure(f"could not reach {seat} to write the quiesce marker: {res.text.strip()[-300:]}")
            raise ToolingError(f"could not write the quiesce marker on {seat}: {res.text.strip()[-300:]}")

    def clear(self, seat: str) -> None:
        """Best effort: a new boot ignores an expired marker anyway. Ends the seat's drain too:
        a task asked to pause carries on once the marker is gone."""
        self._target.pop(seat, None)
        self._ws.discard(seat)
        self._up.discard(seat)
        self._drain.pop(seat, None)
        self._drain_at.pop(seat, None)
        if not signals.wait_out_cut():
            return  # a deploy or restart may still be changing the seat (or a cancel cut the wait): the marker stands
        try:
            # Cleanup: it runs after a cancel (unwinding). Removing this run's own
            # marker needs no seat hold, since the seat side removes only a marker
            # this holder wrote, so it counts as a read for the lease (reading).
            with signals.unwinding(), signals.reading():
                self.fly.run_python(ids.app_name(seat), quiesce_source("clear", self.holder))
        except (ToolingError, signals.Cancelled):
            pass

    def clear_any_fleet(self, seat: str) -> str:
        """Remove a marker ANY fleet run left (reprovision clears after its deploy)."""
        if not self.fly.machines(ids.app_name(seat)):
            return "SMD_QUIESCE no Machine; no marker to clear"
        res = self.fly.run_python(ids.app_name(seat), quiesce_source("clear", self.holder, prefix=MARKER_PREFIX))
        return next((ln for ln in res.stdout.splitlines() if ln.startswith("SMD_QUIESCE")), "SMD_QUIESCE no answer")

    def _riding_transport(self, seat: str, what: str, call: Callable[[], Any], log: Callable[[str], None]) -> Any:
        """``call()``, retried through up to TRANSPORT_ATTEMPTS transport failures in a row."""
        for attempt in range(1, TRANSPORT_ATTEMPTS + 1):
            try:
                return call()
            except TransportFailure as exc:
                if attempt == TRANSPORT_ATTEMPTS:
                    raise TransportFailure(f"{exc} ({TRANSPORT_ATTEMPTS} attempts in a row)") from exc
                log(f"{seat}: {what} lost its connection; retrying in {POLL_S:.0f}s ({attempt}/{TRANSPORT_ATTEMPTS})")
                self.sleep(POLL_S)
        raise AssertionError("unreachable")

    def wait_idle(self, seat: str, max_wait: float, log: Callable[[str], None]) -> Verdict:
        """Idle verdict, or the last busy verdict once ``max_wait`` has passed.

        The marker is written first, so an idle verdict always comes from a
        probe taken while no kind of work could claim: nothing starts between this
        answer and the caller's restart, nor at the new boot (the supervisor
        keeps a live fleet marker across the stop). A seat with no Machine has
        nothing to mark and nothing running.
        """
        return self._wait(seat, max_wait, log, self._judge(seat), drains=True)

    def wait_rollback(self, seat: str, max_wait: float, log: Callable[[str], None]) -> Verdict:
        """The gate before a ROLLBACK restart: busy only per ``decide_rollback``.

        A seat that cannot be marked or probed (a Machine that never came up,
        an image whose exec is broken) is rolled back, not left down on the
        failing image: the release's marker has stood since before its deploy,
        so no kind of work can have claimed anything since.
        """
        try:
            return self._wait(seat, max_wait, log, decide_rollback)
        except ToolingError as exc:
            log(f"{seat}: the rollback gate could not read the seat ({exc}); rolling back")
            return Verdict(False, [f"seat unreadable at the rollback ({exc}); the release marker stood throughout"])

    def restarted(self, seat: str, log: Callable[[str], None]) -> None:
        """The release's restart is over: new mail goes through again, while kinds and the workspace's calls
        stay held for the checks that follow (up to half an hour, and a rollback's wait holds mail again)."""
        self._up.add(seat)
        self.renew(seat, log)

    def renew(self, seat: str, log: Callable[[str], None], ttl: float = QUIESCE_TTL_S) -> None:
        """Push the marker's expiry out again; best effort (a seat mid-boot may not answer)."""
        try:
            self.quiesce(seat, f"fleet release by {self.holder}", ttl)
        except ToolingError as exc:
            log(f"{seat}: could not renew the quiesce marker ({exc}); it stands until its expiry")

    def _redrain(self, seat: str, verdict: Verdict, log: Callable[[str], None], quiesce: Callable[[], None]) -> None:
        """After a busy forward probe: ask the seat to pause its running tasks, or stop asking.

        The marker carries ``drain`` only while the probe shows nothing but
        pausable tasks (drain.drain_for); any other reason withdraws it, so a task
        is never paused for a release that will wait anyway.
        """
        if self._drain_work_kinds is None:
            self._drain_work_kinds = drain.load_work_kinds()
        target = self._target.get(seat)
        want = drain.drain_for(verdict.facts, self._drain_work_kinds, target, lambda f: decide(f, target=target))
        if want == self._drain.get(seat, {}):
            return
        if want:
            self._drain[seat] = want
            self._drain_at.setdefault(seat, self.clock())
            log(f"{seat}: asking {', '.join(want)} to pause at its next safe point (its kind code is unchanged)")
        else:
            self._drain.pop(seat, None)
            self._drain_at.pop(seat, None)
            log(f"{seat}: no longer asking a task to pause: the seat is busy with other work too")
        quiesce()

    def _hold_workspace(
        self, seat: str, verdict: Verdict, log: Callable[[str], None], quiesce: Callable[[], None]
    ) -> bool:
        """Hold the client workspace's new seat calls back only while nothing but its calls in flight stands
        between this release and its restart; withdraw the hold the moment something else does. True when the
        hold was just written: the verdict in hand came before it, so the caller probes again, and an idle
        answer always comes from a probe taken after new calls were held back."""
        other = [r for r in verdict.reasons if r not in verdict.workspace]
        want = not other
        if want == (seat in self._ws):
            return False
        if want:
            self._ws.add(seat)
            log(f"{seat}: holding the client workspace's new seat calls back for the restart")
        else:
            self._ws.discard(seat)
            log(f"{seat}: the seat is busy with its own work; the client workspace's calls are not held back")
        quiesce()
        return want

    def _wait(self, seat: str, max_wait: float, log: Callable[[str], None],
              judge: Callable[[dict[str, Any]], Verdict], drains: bool = False) -> Verdict:  # fmt: skip
        """``_wait_marked``; a cancel during the wait clears the marker it wrote.

        Waiting changes nothing on the seat, so a cancelled wait leaves the seat
        free to take client work at once instead of for the marker's 30 minutes
        (clear() keeps it only when a seat-changing call ended unfinished).
        """
        try:
            return self._wait_marked(seat, max_wait, log, judge, drains)
        except Exception:
            raise
        except BaseException:
            self.clear(seat)
            raise

    def _wait_marked(
        self,
        seat: str,
        max_wait: float,
        log: Callable[[str], None],
        judge: Callable[[dict[str, Any]], Verdict],
        drains: bool = False,
    ) -> Verdict:
        def probe() -> Verdict:
            while True:
                verdict = self._riding_transport(seat, "busy probe", lambda: self.probe(seat, judge), log)
                if drains and verdict.busy:
                    self._redrain(seat, verdict, log, quiesce)
                if not self._hold_workspace(seat, verdict, log, quiesce):
                    return verdict

        def quiesce() -> None:
            reason = f"fleet release by {self.holder}"
            self._riding_transport(seat, "quiesce marker", lambda: self.quiesce(seat, reason), log)

        if not self.fly.machines(ids.app_name(seat)):
            return Verdict(False, [NO_MACHINE_REASON], {"machines": 0})
        # The first marker holds the workspace too, so a seat that is idle answers from one probe; the first
        # probe that shows other work withdraws the hold, seconds later (_hold_workspace).
        self._ws.add(seat)
        self._up.discard(seat)  # another restart may be coming: mail waits for it
        quiesce()
        verdict = probe()
        for note in verdict.notes:
            log(f"{seat}: note: {note}")
        if not verdict.busy:
            self._note_overdue(seat, verdict, log)
            return verdict
        log(f"{seat}: busy ({'; '.join(verdict.reasons)}); quiesced, waiting up to {max_wait:.0f}s")
        deadline = self.clock() + max_wait
        while self.clock() < deadline:
            self.sleep(POLL_S)
            quiesce()  # ahead of its expiry, and standing before the probe
            verdict = probe()
            if not verdict.busy:
                log(f"{seat}: idle")
                if drains:
                    self._note_pause(seat, verdict, log)
                self._note_overdue(seat, verdict, log)
                return verdict
        # What the gate can know: it asked, and the probe never showed the task paused.
        # A seat declines (its kind code changes, its tasks bundle cannot pause yet)
        # exactly as it would look with no safe point reached.
        paused = {j["work_kind"] for j in drain.paused_tasks(verdict.facts)[0]}
        for work_kind in [x for x in self._drain.get(seat, {}) if x not in paused] if drains else []:
            verdict.reasons.append(
                f"{work_kind}: the seat did not pause it in {max_wait:.0f}s (no safe point reached, its code "
                "changes in this release, or the seat cannot pause yet); waited as before"
            )
        return verdict
