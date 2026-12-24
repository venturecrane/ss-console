"""What becomes of a listed record: Intake is asked what its first email is, and its verdict is acted on once."""

from __future__ import annotations

import json
import sqlite3

from control.coordinator import attach, facts, machine, schema
from control.coordinator.doors import Doors
from control.coordinator.facts import Reading
from control.coordinator.limits import LISTED, OFFERED, WITH_OPERATOR
from control.coordinator.machine import Refused
from control.intake import decide
from control.intake import facts as f
from control.intake.facts import Verdict
from control.ports import Answered, Ask, PortFailed, Ports

#: How the classes with no route end the record. The rest of them join, or go the older way.
_ENDS = {f.NOTHING_ASKED: "nothing_asked", f.AUTOMATED: "not_a_request", f.ECHO: "not_a_request"}
#: Mail that never joins the open record of its conversation: no request of the firm's, or one with its own answer.
_APART = frozenset({f.AUTOMATED, f.ECHO, f.OUTSIDE, f.SMD, f.QUESTION})


class Listing:
    def __init__(self, conn: sqlite3.Connection, ports: Ports, doors: Doors, reading: Reading) -> None:
        self._conn, self._ports, self._doors, self._reading = conn, ports, doors, reading

    def step(self, request_id: str, now: float) -> bool:
        """Take the listed record one step on; False while there is nothing to do but wait."""
        own = machine.row(self._conn, request_id)
        e = self._conn.execute("SELECT * FROM request_emails WHERE request_id = ? AND seq = 1", (own["id"],)).fetchone()
        if own["control"] == attach.LIVE and not machine.receipt(self._conn, own["id"], "listing:allowed"):
            return self._may_be_taken_up(own["id"], e, now)
        late = now >= e["verdict_due_at"]
        try:
            verdict = self._verdict(own, e, now, late)
        except PortFailed:
            if not late:
                return False
            verdict = Verdict(f.WORKSPACE, f.WORK, "mail_unread")
        if isinstance(verdict, bool):
            return verdict
        try:
            return self._act(own, e, verdict, now)
        except PortFailed:  # the Operator's turn did not start: told again on the next step
            return False

    def _may_be_taken_up(self, request_id: str, e: sqlite3.Row, now: float) -> bool:
        try:
            why = self._reading.checks.listing(e["graph_id"], e["sender"])
        except PortFailed:
            return False
        if why:
            return self.give_back(request_id, why, now)
        machine.move(self._conn, request_id, LISTED, LISTED, machine.INTAKE, "listing:allowed", now=now)
        return True

    def give_back(self, request_id: str, why: str, now: float) -> bool:
        """The seat's checks stopped it: the Operator has it the older way, once, and the record is over."""
        try:
            if machine.receipt(self._conn, request_id, "operator:started") is None:
                self.start_turn(request_id)
        except PortFailed:
            return False
        return self._doors.close(request_id, "released", now=now, because=why)

    def start_turn(self, request_id: str) -> None:
        """Hand the record's first email to the Operator."""
        e = self._conn.execute(
            "SELECT * FROM request_emails WHERE request_id = ? AND seq = 1", (request_id,)
        ).fetchone()
        self._ports.mail.start_operator_turn(facts.message(self._ports.mail, e))

    def _verdict(self, own: sqlite3.Row, e: sqlite3.Row, now: float, late: bool) -> Verdict | bool:
        """The verdict; or whether the read moved on."""
        email = facts.email_facts(self._ports.mail, self._reading, own, facts.message(self._ports.mail, e))
        firm = self._reading.firm
        if e["ask_id"]:
            near = facts.named(self._conn, self._ports.mail, self._reading, json.loads(e["near_json"]))
            first = decide.begin(email, near, firm)
            if isinstance(first, Verdict):
                return first
            answered = self._answer(e, first.ask)
            return False if answered is None and not late else decide.finish(email, near, firm, answered)
        near = facts.candidates(self._conn, self._ports.mail, self._reading, own)
        first = decide.begin(email, near, firm)
        if isinstance(first, Verdict):
            return first
        self._asked(own, e, first.ask, [c.record_id for c in f.near(email, near)], now)
        return True

    def _asked(self, own: sqlite3.Row, e: sqlite3.Row, ask: Ask, near: list[str], now: float) -> None:
        handle = self._ports.reasoner.start(ask)
        with schema.tx(self._conn):
            self._conn.execute(
                "UPDATE request_emails SET ask_id = ?, ask_handle = ?, near_json = ? WHERE graph_id = ?",
                (ask.ask_id, handle, json.dumps(near), e["graph_id"]),
            )
            machine.move(
                self._conn, own["id"], LISTED, LISTED, machine.INTAKE, "intake:asked", {"ask_id": ask.ask_id}, now=now
            )

    def _answer(self, e: sqlite3.Row, ask: Ask) -> Answered | None:
        try:
            return self._ports.reasoner.result(e["ask_handle"])
        except ValueError:  # a handle from before a restart: ask the same again, in what is left of the same time
            handle = self._ports.reasoner.start(ask)
        with schema.tx(self._conn):
            self._conn.execute("UPDATE request_emails SET ask_handle = ? WHERE graph_id = ?", (handle, e["graph_id"]))
        return self._ports.reasoner.result(handle)

    def _act(self, own: sqlite3.Row, e: sqlite3.Row, got: Verdict, now: float) -> bool:
        here = attach.joinable(self._conn, e["conversation_id"], own["id"])
        if here and got.intake_class not in _APART:
            got = Verdict(f.NONE, f.ATTACH, "same_conversation", joins=here, facts=got.facts)
        if got.joins:
            try:
                attach.join(self._conn, own["id"], got.joins, now=now, why=got.why)
                return True
            except Refused as exc:  # it took its last mail meanwhile, or is gone: this one follows it
                if exc.code == "too_late":
                    with schema.tx(self._conn):
                        follows = (got.joins, own["id"])
                        self._conn.execute("UPDATE requests SET follows = ? WHERE id = ?", follows)
                got = Verdict(f.WORKSPACE, f.WORK, "joined_too_late", facts=got.facts)
        live = own["control"] == attach.LIVE
        if got.intake_class in f.OLDER_PATH and live:
            # The Operator takes it the way it does today. Told first: a restart between the two tells it twice.
            self.start_turn(own["id"])
        with schema.tx(self._conn):
            attach.stand(self._conn, own["id"], e["conversation_id"])
            if here and got.intake_class == f.QUESTION:
                attach.relate(self._conn, own["id"], here, beside=True)
            self._keep(own["id"], e["graph_id"], got)
            if got.route == f.NONE:
                self._doors.close(own["id"], _ENDS.get(got.intake_class, "released"), now=now)
            else:
                to = OFFERED if got.route == f.WORKSPACE else WITH_OPERATOR
                said = {"class": got.intake_class, "act": got.act, "why": got.why, **got.facts}
                machine.move(self._conn, own["id"], LISTED, to, machine.INTAKE, "intake", said, now=now)
        return True

    def _keep(self, request_id: str, graph_id: str, got: Verdict) -> None:
        said = (got.intake_class, got.act)
        self._conn.execute("UPDATE requests SET intake_class = ?, act = ? WHERE id = ?", (*said, request_id))
        self._conn.execute("UPDATE request_emails SET intake_class = ?, act = ? WHERE graph_id = ?", (*said, graph_id))
        for other in got.related:
            if self._conn.execute("SELECT 1 FROM requests WHERE id = ?", (other,)).fetchone():
                attach.relate(self._conn, request_id, other)
