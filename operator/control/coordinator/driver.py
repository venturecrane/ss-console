"""The control's own work on a record: sort it, start the Operator, file, reply, close. Each step is one act, and a
step that fails is tried again later, for as long as the request is owed.
"""

from __future__ import annotations

import sqlite3

from control.coordinator import attach, limits, machine
from control.coordinator.doors import ANSWERED, Doors
from control.coordinator.facts import Reading
from control.coordinator.limits import FILED, LISTED, OFFERED, REPLIED, RETURNED, WITH_OPERATOR
from control.coordinator.listing import Listing
from control.coordinator.machine import Refused
from control.ports import PortFailed, Ports


class Driver:
    def __init__(self, conn: sqlite3.Connection, ports: Ports, doors: Doors, reading: Reading) -> None:
        self._conn, self._doors = conn, doors
        self._listing = Listing(conn, ports, doors, reading)

    def advance(self, now: float) -> None:
        moved = True
        while moved:  # an ending may open a record for the mail it did not cover
            found = self._conn.execute("SELECT id FROM requests WHERE state <> 'closed' ORDER BY n").fetchall()
            moved = any([self.drive(r["id"], now) for r in found])

    def drive(self, request_id: str, now: float) -> bool:
        """Take one record as far as it goes now; whether it went anywhere. It may join another and be gone."""
        moved = False
        while r := self._conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone():
            if not self._step(r, now):
                break
            moved = True
        return moved

    def _step(self, r: sqlite3.Row, now: float) -> bool:
        """One step; whether the record may take another."""
        if r["state"] == LISTED:
            return self._listing.step(r["id"], now)
        if r["control"] != attach.LIVE:  # a shadow record is only ever sorted
            return False
        if r["state"] == WITH_OPERATOR:
            return self._operator(r["id"], now)
        if r["state"] == REPLIED:
            sent = self._conn.execute("SELECT by FROM request_replies WHERE request_id = ?", (r["id"],)).fetchone()
            why = "answered" if sent["by"] == machine.OPERATOR else "delivered"
            return self._doors.close(r["id"], why, now=now)
        if r["state"] in (RETURNED, FILED) and now >= (r["next_try_at"] or 0.0):
            return self._deliver(r, now)
        return False

    def _operator(self, request_id: str, now: float) -> bool:
        """Start the Operator's turn, once; then see whether a reply that did not say so was sent."""
        try:
            if machine.receipt(self._conn, request_id, "operator:started") is None:
                self._listing.start_turn(request_id)
                how = (WITH_OPERATOR, WITH_OPERATOR, machine.COORDINATOR)
                machine.move(self._conn, request_id, *how, "operator:started", now=now)
            return self._doors.unsettled(request_id) and bool(self._doors.settle(request_id, now=now))
        except PortFailed:
            return False

    def _deliver(self, r: sqlite3.Row, now: float) -> bool:
        try:
            if r["state"] == RETURNED:
                for it in self._doors.items(r["id"]):
                    self._doors.file(r["id"], it)
                self._doors.filed(r["id"], now=now)
            else:
                self._answer(r["id"], now)
            return True
        except Refused as exc:
            if self._look_again(r, exc.code, now):
                return True
            self._doors.failed(r["id"], exc.code, now=now)
        except PortFailed as exc:
            self._doors.failed(r["id"], exc.code, now=now)
        return False

    def _answer(self, request_id: str, now: float) -> None:
        manifest = self._doors.manifest(request_id)
        if manifest["already_answered"]:
            self._doors.close(request_id, "already_answered", now=now)
        elif not manifest["reply_text"]:
            self._doors.close(request_id, "nothing_asked", now=now)
        else:
            # In the thread of the latest email it answers, to whoever sent that one.
            said = manifest["verdicts"]
            to = [graph_id for graph_id in self._doors.emails(request_id) if said.get(graph_id) == ANSWERED][-1]
            self._doors.reply(request_id, manifest["reply_text"], by=machine.COORDINATOR, to_graph_id=to, now=now)

    def _look_again(self, r: sqlite3.Row, code: str, now: float) -> bool:
        """What no further try can mend goes back to the workspace, as a new pass."""
        if r["state"] == RETURNED and code in limits.SEND_BACK:
            before = len(machine.receipts(self._conn, r["id"], "send_back:"))
            if before >= limits.SEND_BACKS_MAX:
                return False
            key = f"send_back:{before + 1}"
        elif r["state"] == FILED and code == "answered_elsewhere":
            key = f"elsewhere:{r['pass_n']}"
        else:
            return False
        machine.move(self._conn, r["id"], r["state"], OFFERED, machine.COORDINATOR, key, {"code": code}, now=now)
        return True
