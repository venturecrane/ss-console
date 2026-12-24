"""The control's one loop, run in the seat's root process beside its appliers (``root_pollers``).

Each round: take the listed emails on record, take every record as far as it goes, and say what becomes of each email.
The poller and the broker hold the rest of an email's way (workspace_broker/control_verbs.py). While the switch is off
and nothing was ever taken, a round reads two small files and does no more.

What a round finds half done it finishes: every step here may be made again.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from control import live
from control.coordinator import attach, limits, schema
from control.coordinator.coordinator import Coordinator
from control.live import switch, waiting
from control.live.mail import Broker, LiveMail
from control.live.seat import Seat, open_seat
from control.ports import PortFailed, Reasoner

logger = logging.getLogger("request_control")

#: An email the control cannot take on record this long after it was listed goes the older way.
GIVE_UP_S = limits.INTAKE_S
#: Intake's reads are kept this long: a read is asked again under the same name only while its email waits.
ASKS_KEPT_S = 24 * limits.HOUR
#: What shadow records are kept open for: they are only compared, and every open one is near a new email.
SHADOW_OPEN_S = 24 * limits.HOUR
#: The release's probe counts any such file whose process lives as work under way (bin/lib/fleet/remote_busy_probe.py).
DRAIN = "control-child.pid"
#: The record's word for a reply the Operator sent by its own path, whose words are in the mailbox.
SENT_BY_ITSELF = "The Operator sent this reply itself."

_RECORDS = (
    "SELECT e.graph_id, r.id, r.state, r.why, r.control, r.opened_at FROM request_emails e "
    "JOIN requests r ON r.id = e.request_id"
)


@dataclass(frozen=True)
class Record:
    id: str
    state: str
    why: str | None
    live: bool
    opened_at: float

    @property
    def open(self) -> bool:
        return self.state != limits.CLOSED


def records(store: Path) -> dict[str, Record]:
    """Every listed email's record, by the email's id."""
    conn = schema.connect_read_only(store)
    try:
        return {
            r["graph_id"]: Record(r["id"], r["state"], r["why"], r["control"] == attach.LIVE, r["opened_at"])
            for r in conn.execute(_RECORDS)
        }
    finally:
        conn.close()


# -- the Operator, woken again ---------------------------------------------------------------------------------


def replay(graph_id: str) -> subprocess.Popen[bytes]:
    """The seat's own way to give the Operator an email that is past forwarding; run as the agent, as by hand."""
    kept = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "PYTHONPATH")}
    kept |= {k: v for k, v in os.environ.items() if k.startswith(("HERMES_", "MSGRAPH_", "WEBHOOK_SECRET_", "SMD_"))}
    return subprocess.Popen(  # noqa: S603 - a fixed argv, no shell; the id is one Graph gave
        [sys.executable, "-m", "shared.msgraph_replay", "--message-id", graph_id],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env=kept, cwd="/", user="hermes", group="hermes", extra_groups=[],
    )  # fmt: skip


@dataclass
class Rewakes:
    """One replay an email, looked at once a round; a failed one is made again after a pause."""

    start: Callable[[str], Any] = replay
    now: Callable[[], float] = time.time
    _going: dict[str, Any] = field(default_factory=dict)
    _failed: dict[str, tuple[int, float]] = field(default_factory=dict)

    def done(self, graph_id: str) -> bool:
        going = self._going.get(graph_id)
        if going is None:
            tries, at = self._failed.get(graph_id, (0, 0.0))
            if self.now() >= at:
                self._going[graph_id] = self.start(graph_id)
            return False
        ended = going.poll()
        if ended is None:
            return False
        del self._going[graph_id]
        if ended == 0:
            self._failed.pop(graph_id, None)
            return True
        tries = self._failed.get(graph_id, (0, 0.0))[0] + 1
        pause = limits.PAUSES[min(tries, len(limits.PAUSES)) - 1]
        self._failed[graph_id] = (tries, self.now() + pause)
        logger.error("control: the Operator was not woken for an email (try %d, exit %s)", tries, ended)
        return False


# -- one round -------------------------------------------------------------------------------------------------


@dataclass
class Round:
    seat: Seat
    ask: Broker
    control: Coordinator
    said: switch.Reading
    rewakes: Rewakes
    now: float

    @property
    def mail(self) -> LiveMail:
        return self.seat.mail

    @property
    def on(self) -> bool:
        return self.said.value == switch.ON

    def settle(self, graph_id: str, **said: Any) -> str:
        return self.ask("settle", graph_id=graph_id, **said)["was"]

    def records(self) -> dict[str, Record]:
        return records(self.seat.store)

    def take_in(self) -> None:
        """Put every listed email on record. One that was let go under shadow never comes back as live."""
        held = self.records()
        for row in self.ask("rows")["emails"]:
            if row["taken_in"]:
                continue
            graph_id, on_record = row["graph_id"], held.get(row["graph_id"])
            alive = on_record.live if on_record else row["control"] == attach.LIVE and self.on
            if not alive and row["said"] == "hold":
                self.settle(graph_id, said="forward", control=attach.SHADOW)
            if on_record is None and self.said.value != switch.OFF and not self._list(row, alive):
                continue
            self.settle(graph_id, taken_in=True)

    def _list(self, row: dict[str, Any], alive: bool) -> bool:
        """Whether the email needs no more looking at."""
        try:
            there = self.mail.incoming(row["conversation_id"])
            email = next((m for m in there if m.message_id == row["graph_id"]), None)
            if email is None:
                raise PortFailed("email_not_there")
            if self.control.listed(email, attach.LIVE if alive else attach.SHADOW)["ok"]:
                return True
        except PortFailed as exc:
            logger.warning("control: an email is not on record yet (%s)", exc.code)
        if self.now - row["listed_at"] < GIVE_UP_S:
            return False
        logger.error("control: an email could not be taken on record; it goes the older way")
        if alive:
            self.settle(row["graph_id"], said="forward", control="")
        return True

    def hear_operator(self) -> None:
        """What the Operator did on its own path with the emails it holds: opened a row for one, or answered it."""
        held = self.records()
        for row in self.ask("rows")["emails"]:
            r = held.get(row["graph_id"])
            if r is None or row["control"] != attach.LIVE:
                continue
            if row["outgrew"]:
                self._outgrown(row["graph_id"], r)
            elif r.live and r.state == limits.WITH_OPERATOR:
                sent_id = self.ask("answered", graph_id=row["graph_id"])["sent_id"]
                if sent_id:
                    self.mail.adopt[r.id] = sent_id
                    self.control.operator_reply(r.id, row["graph_id"], SENT_BY_ITSELF)

    def _outgrown(self, graph_id: str, r: Record) -> None:
        if r.state == limits.WITH_OPERATOR:
            got = self.control.to_workspace(r.id, "older_path_row")
            if not got["ok"]:
                return  # a reply is on its way: asked again next round
            back = got["given_back"]
        else:
            back = r.why in ("released", "answered")  # its row was not opened, and nobody else has it
        self.settle(graph_id, outgrew=False)
        if back:
            self.settle(graph_id, said="rewake", control="")

    def say(self) -> None:
        """What the poller is to do with each email that has been judged, and which the older path answers for."""
        held = self.records()
        for row in self.ask("rows")["emails"]:
            r = held.get(row["graph_id"])
            if row["said"] == "rewake" and self.rewakes.done(row["graph_id"]):
                self.settle(row["graph_id"], said="forward")
            if r is None or row["control"] != attach.LIVE or r.state == limits.LISTED:
                continue
            if row["said"] == "hold" and r.state != limits.WITH_OPERATOR:  # that one waits for its turn to be started
                self.settle(row["graph_id"], said="taken", **self._arrival(row, r))
            if not r.open and not row["outgrew"]:
                self.settle(row["graph_id"], control="")

    def _arrival(self, row: dict[str, Any], r: Record) -> dict[str, Any]:
        """What the audit log's row of the email's arrival is made from. Mail that asks for nothing has none."""
        if r.why == "not_a_request":
            return {}
        try:
            there = self.mail.incoming(row["conversation_id"])
        except PortFailed:
            there = []  # the row is written all the same, without who sent it
        email = next((m for m in there if m.message_id == row["graph_id"]), None)
        return {"arrived": {"sender": email.sender, "text": email.text} if email else {}}

    def give_back(self, kept: set[str]) -> set[str]:
        """The switch is no longer on: whatever nothing went out for is the older path's again. ``kept``: what an
        earlier round could not give back, which is finished here."""
        held = self.records()
        if not {r.id for r in held.values() if r.live and r.open} - kept:
            return kept
        got = self.control.release()
        released = set(got["released"])
        for row in self.ask("rows")["emails"]:
            r = held.get(row["graph_id"])
            if r is None or not r.live or r.id not in released:
                continue
            to = {"hold": "forward", "taken": "rewake"}.get(row["said"])
            self.settle(row["graph_id"], control="", **({"said": to} if to else {}))
        return kept | set(got["kept"])

    def end_shadows(self) -> None:
        held = [r for r in self.records().values() if r.open]
        if any(r.live or r.state == limits.LISTED for r in held):
            return
        if held and self.now - min(r.opened_at for r in held) > SHADOW_OPEN_S:
            self.control.release()


# -- the loop --------------------------------------------------------------------------------------------------


@contextmanager
def draining(run_dir: Path, active: Callable[[], bool]) -> Iterator[bool]:
    """Whether work may go out now. Said first and asked after, so a release sees the work or the work the release."""
    at = run_dir / DRAIN
    at.write_text(str(os.getpid()), encoding="utf-8")
    try:
        yield not active()
    finally:
        at.unlink(missing_ok=True)


@dataclass
class Loop:
    """``open`` makes the seat anew each round, so a changed customer.yaml counts from the next one."""

    open: Callable[[Reasoner | None, switch.Reader | None], Seat]
    reasoner: Callable[[Path, switch.Reader], Reasoner]
    ask: Callable[[Seat], Broker]
    active: Callable[[], bool]
    rewakes: Rewakes
    now: Callable[[], float] = time.time
    _read_by: tuple[switch.Reader, Reasoner] | None = None
    _kept: set[str] = field(default_factory=set)
    _pruned: float = 0.0

    def round(self) -> None:
        switch.note_lowered()
        said = switch.read()
        store = live.store(live.home())
        if (said.value == switch.OFF and not store.is_file()) or self.active():
            return
        seat = self.open(self._reader(said), said.reader)
        control = seat.coordinator()
        try:
            r = Round(seat, self.ask(seat), control, said, self.rewakes, self.now())
            r.take_in()
            r.hear_operator()
            if said.sure and not r.on:
                self._kept = r.give_back(self._kept)
                r.end_shadows()
            else:
                self._kept = set()
            if any(x.live and x.open for x in r.records().values()):
                with draining(switch.folder(), self.active) as may:
                    if may:
                        control.advance()
            else:
                control.advance()  # shadow records act on nothing outside
            r.say()
            waiting.write(seat.store, self.now())
        finally:
            control.close()
            seat.practice.close()
        self._prune(live.asks(live.home()))

    def _reader(self, said: switch.Reading) -> Reasoner | None:
        if said.reader is None:
            return None
        if self._read_by is None or self._read_by[0] != said.reader:
            self._read_by = (said.reader, self.reasoner(live.asks(live.home()), said.reader))
        return self._read_by[1]

    def _prune(self, asks: Path) -> None:
        if self.now() - self._pruned < limits.HOUR or not asks.is_dir():
            return
        self._pruned = self.now()
        for old in asks.iterdir():
            if self.now() - old.stat().st_mtime > ASKS_KEPT_S:
                shutil.rmtree(old, ignore_errors=True)


def on_the_seat() -> Loop:
    from shared import release_hold

    from control.live.reasoner import reasoner

    return Loop(open_seat, reasoner, lambda seat: seat.mail.ask, release_hold.active, Rewakes())


def run(stop: Callable[[], bool], loop: Loop | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
    """Until ``stop``. A round that fails is said, by the failure's name alone, and the next is made all the same."""
    going = loop or on_the_seat()
    while not stop():
        try:
            going.round()
        except (PortFailed, OSError, RuntimeError, ValueError, KeyError, sqlite3.Error) as exc:
            logger.error("control: a round failed (%s)", getattr(exc, "code", type(exc).__name__))
        until = time.monotonic() + limits.TICK_S
        while not stop() and time.monotonic() < until:
            sleep(1.0)


__all__ = ["DRAIN", "Loop", "Record", "Rewakes", "Round", "draining", "on_the_seat", "records", "replay", "run"]
