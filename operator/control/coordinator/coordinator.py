"""The calls the control answers, and the one that does its own work.

- the mailbox: ``listed``.
- the Operator: ``operator_reply``, ``to_workspace``.
- the workspace: ``offers``, ``take``, ``sync``, ``matter``, ``act``, ``blob``, ``result``.
- SMD: ``correct``.
- the driver: ``advance``, and ``release`` when the control is switched off.

Every answer is ``{"ok": bool, "protocol", "supports", ...}``; one that is not ok carries ``error``, a fixed code, and
changed nothing but the clock and the count of refusals. Every call runs the clock first. A call repeated is answered
as it was the first time.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
from collections.abc import Callable, Iterable
from hashlib import sha256
from pathlib import Path
from typing import IO, Any, cast

from control.coordinator import attach, clock, corrections, elsewhere, limits, machine, matter_acts, schema
from control.coordinator import result as results
from control.coordinator.doors import Doors, sha_of
from control.coordinator.driver import Driver
from control.coordinator.facts import Reading
from control.coordinator.limits import OFFERED, RETURNED, WITH_OPERATOR, WITH_WORKSPACE
from control.coordinator.machine import Receipt, Refused
from control.ports import Message, PortFailed, Ports

PROTOCOL = 1
#: A code; and a list of ids and codes, each with a digit or a joining mark in it, which no name or plain word has.
_CODE = re.compile(r"[a-z0-9][a-z0-9_.:-]{0,79}")
_IDS = re.compile(r"(?=[^\s,]*[\d_:])[\w.:-]{1,80}(?:[\s,]+(?=[^\s,]*[\d_:])[\w.:-]{1,80}){0,49}", re.ASCII)
SUPPORTS = (
    *("offers", "take", "sync", "matter", "act", "blob", "result", "correct"),
    *("held", "delivered", "already_answered", "same_as", "revises", "asks_firm", "refutes", "sends"),
)

Answer = dict[str, Any]


class Coordinator:
    def __init__(self, db: Path | str, spool: Path | str, ports: Ports, reading: Reading) -> None:
        self._conn, self._ports = schema.connect(db), ports
        self._doors = Doors(self._conn, Path(spool), ports.practice, ports.mail)
        self._driver, self._checks = Driver(self._conn, ports, self._doors, reading), reading.checks
        self._request_usd = reading.request_usd

    def close(self) -> None:
        self._conn.close()

    def _call(self, act: Callable[[float], Answer], speaks: Iterable[int] | None = None) -> Answer:
        told: Answer = {"protocol": PROTOCOL, "supports": list(SUPPORTS)}
        if speaks is not None and PROTOCOL not in set(speaks):
            return {"ok": False, "error": "protocol_mismatch", **told}
        now = self._ports.clock.now()
        clock.tick(self._conn, now)
        try:
            return {"ok": True, **told, **act(now)}
        except Refused as exc:
            return {"ok": False, "error": exc.code, **told, **exc.detail}
        except PortFailed as exc:
            return {"ok": False, "error": "outside_failed", "code": exc.code, **told}

    # -- the mailbox --

    def listed(self, email: Message, control: str = attach.LIVE) -> Answer:
        """Take the email on record, then sort it as far as that goes without waiting."""

        def act(now: float) -> Answer:
            if email.ours:
                return {"request_id": None, "new": False}
            got = attach.attach(self._conn, email, now=now, control=control)
            if got.new:
                self._driver.drive(got.request_id, now)
            at = attach.known(self._conn, email) or got  # it may have joined another record
            return {"request_id": at.request_id, "seq": at.seq, "new": got.new}

        return self._call(act)

    # -- the Operator --

    def operator_reply(self, request_id: str, to_graph_id: str, text: str) -> Answer:
        """Send the Operator's own answer to an email it holds."""

        def act(now: float) -> Answer:
            try:
                sent = self._doors.reply(request_id, text, by=machine.OPERATOR, to_graph_id=to_graph_id, now=now)
            except Refused as exc:
                if exc.code == "answered_elsewhere":
                    self._told(request_id, exc.detail["replies"], machine.COORDINATOR, now)
                raise
            self._driver.drive(request_id, now)
            return {"sent_id": sent}

        return self._call(act)

    def to_workspace(self, request_id: str, why: str) -> Answer:
        """The Operator passes on what it cannot do itself. ``why`` is a code. ``given_back``: the seat's checks do not
        let the workspace have it, and it is the Operator's own again, on the older path."""

        def act(now: float) -> Answer:
            if clock.in_flight(self._conn, machine.row(self._conn, request_id)):
                raise Refused("reply_unsettled")
            how = (WITH_OPERATOR, OFFERED, machine.OPERATOR)
            made = machine.move(self._conn, request_id, *how, "to_workspace", {"why": why}, now=now)
            self._driver.drive(request_id, now)
            return {"at": made.at, "given_back": machine.row(self._conn, request_id)["why"] == "released"}

        return self._call(act)

    # -- SMD --

    def correct(
        self, request_id: str, text: str, correction_id: str = "", speaks: Iterable[int] | None = None
    ) -> Answer:
        """Put delivered work right: ``text`` is SMD's word on what is wrong. ``request_id`` in the answer is the record
        it is on, or None while it waits for the request to close. Refused for a request that is not on record."""

        def act(now: float) -> Answer:
            return corrections.correct(self._conn, self._doors, self._checks, request_id, text, correction_id, now)

        return self._call(act, speaks)

    # -- the workspace --

    def offers(self, speaks: Iterable[int] | None = None) -> Answer:
        def act(now: float) -> Answer:
            found = self._conn.execute(
                "SELECT * FROM requests WHERE control = 'live' AND state IN (?, ?) ORDER BY n",
                (OFFERED, WITH_WORKSPACE),
            ).fetchall()
            free = [r for r in found if self._takeable(r, now)]
            offers = [{"request_id": r["id"], "pass_n": r["pass_n"], "mail_seq": r["mail_seq"]} for r in free]
            return {"offers": offers, "limits": limits.told()}

        return self._call(act, speaks)

    def _takeable(self, r: sqlite3.Row, now: float) -> bool:
        if r["state"] == OFFERED:
            return self._allowed(r) and not elsewhere.held_for(self._conn, r)
        return clock.silent(r, now)

    def _allowed(self, r: sqlite3.Row) -> bool:
        return machine.receipt(self._conn, r["id"], corrections.ALLOWED) is not None

    def take(self, request_id: str, pass_n: int, taker: str, speaks: Iterable[int] | None = None) -> Answer:
        """Hold the work. ``taker`` names one worker's one attempt: the same one asking again gets the same answer."""

        def act(now: float) -> Answer:
            with schema.tx(self._conn):
                r = machine.row(self._conn, request_id)
                if pass_n != r["pass_n"]:
                    raise Refused("stale_pass", pass_n=r["pass_n"])
                takes = self._takes(request_id, pass_n)
                if takes and takes[-1].facts["taker"] == taker:
                    return self._told_words(takes[-1].facts["answer"])
                fresh = r["state"] == OFFERED and not self._allowed(r)
                if r["control"] != attach.LIVE or r["state"] not in (OFFERED, WITH_WORKSPACE) or fresh:
                    raise Refused("not_offered", state=r["state"])
                if not self._takeable(r, now):
                    held = elsewhere.held_for(self._conn, r) if r["state"] == OFFERED else ""
                    raise Refused("held_for", request_id=held) if held else Refused("taken")
                return self._take(r, taker, len(takes) + 1, now)

        return self._call(act, speaks)

    def _takes(self, request_id: str, pass_n: int) -> list[Receipt]:
        return machine.receipts(self._conn, request_id, f"pass:{pass_n}:take:")

    def _take(self, r: sqlite3.Row, taker: str, n: int, now: float) -> Answer:
        request_id, work = r["id"], self._work(r)
        near = elsewhere.answered(self._conn, r, {e["sender"] for e in work["emails"]})
        answer = {
            "token": os.urandom(16).hex(),
            "request_id": request_id,
            "pass_n": r["pass_n"],
            **work,
            "origin": r["origin"],
            "follows": r["follows"],
            "related": attach.related(self._conn, request_id),
            "already_sent": near,  # to the same people, on what may be this same ask, since this one came
            "refused_before": self._refused_before(request_id),
        }
        key, how = f"pass:{r['pass_n']}:take:{n}", (r["state"], WITH_WORKSPACE, machine.WORKSPACE)
        facts = {"taker": taker, "answer": answer}
        machine.move(self._conn, request_id, *how, key, facts, now=now, sets={"heartbeat_at": now})
        elsewhere.tell(self._conn, r, near, machine.WORKSPACE, now)
        return self._told_words(answer)

    def _refused_before(self, request_id: str) -> list[str]:
        """Every code the work was not taken for: as it was given, or when it was to be filed or sent."""
        kinds = ("refused:", "send_back:", "elsewhere:")
        return [e.facts["code"] for k in kinds for e in machine.receipts(self._conn, request_id, k)]

    def _told_words(self, answer: Answer) -> Answer:
        """With SMD's correction, when there is one: its words are kept in one place, never in a receipt."""
        words = corrections.text(self._conn, answer["request_id"], answer["mail_seq"])
        return {**answer, "correction": words}

    def _work(self, r: sqlite3.Row) -> Answer:
        """What the record holds now."""
        keys = ("graph_id", "conversation_id", "seq", "sender", "received_at")
        found = self._conn.execute("SELECT * FROM request_emails WHERE request_id = ? ORDER BY seq", (r["id"],))
        emails = [{k: e[k] for k in keys} for e in found]
        delivered = corrections.delivered(self._conn, r["id"])
        return {"mail_seq": r["mail_seq"], "emails": emails, "matter_id": r["matter_id"], "delivered": delivered}

    def _holder(self, request_id: str, token: str) -> sqlite3.Row:
        """The record, when ``token`` is the one that holds its current pass."""
        r = machine.row(self._conn, request_id)
        takes = [e for e in machine.receipts(self._conn, request_id, "pass:") if ":take:" in e.key]
        mine = next((e for e in takes if e.facts["answer"]["token"] == token), None)
        if mine is None:
            raise Refused("not_holder")
        if mine is not takes[-1] or mine.pass_n != r["pass_n"]:
            raise Refused("stale_pass", pass_n=r["pass_n"])
        return r

    def sync(
        self,
        request_id: str,
        token: str,
        speaks: Iterable[int] | None = None,
        held: bool = False,
        code: str = "",
        why: str = "",
    ) -> Answer:
        """The workspace is alive; what the record holds now, later emails included. ``held``: nothing more is done on
        it until something new comes, for the reason ``code``. That is raised on the record, once for each pass and
        code however often it is said. ``why`` is ids and codes; one that is not is left out, never kept."""

        def act(now: float) -> Answer:
            r = self._holder(request_id, token)
            if held and not _CODE.fullmatch(code):
                raise Refused("malformed_hold")
            if r["state"] == WITH_WORKSPACE:
                machine.beat(self._conn, request_id, now)
                if held:
                    key, how = f"held:{r['pass_n']}:{code}", (WITH_WORKSPACE, WITH_WORKSPACE, machine.WORKSPACE)
                    facts = {"code": code, "why": why if _IDS.fullmatch(why) else "", "flag": True}
                    machine.move(self._conn, request_id, *how, key, facts, now=now)
            told = self._told_words({"request_id": request_id, **self._work(r)})
            return {"state": r["state"], **told}

        return self._call(act, speaks)

    def matter(self, request_id: str, token: str, matter_id: str, speaks: Iterable[int] | None = None) -> Answer:
        """Settle which matter the request is on; the practice system must know it."""

        def act(now: float) -> Answer:
            self._holder(request_id, token)
            self._ports.practice.folders(matter_id)
            how = (WITH_WORKSPACE, WITH_WORKSPACE, machine.WORKSPACE)
            sets = {"matter_id": matter_id, "heartbeat_at": now}
            machine.move(self._conn, request_id, *how, None, {"matter_id": matter_id}, now=now, sets=sets)
            return {"matter_id": matter_id}

        return self._call(act, speaks)

    def act(self, request_id: str, token: str, act: dict[str, Any], speaks: Iterable[int] | None = None) -> Answer:
        """Do one act on the matter's own files, once (matter_acts.py); ``target_id`` is the file or folder it is about."""

        def do(now: float) -> Answer:
            r = self._holder(request_id, token)
            if r["state"] != WITH_WORKSPACE or r["origin"] == limits.CORRECTION:
                raise Refused("wrong_state", state=r["state"])
            machine.beat(self._conn, request_id, now)
            return {"target_id": matter_acts.do(self._conn, cast(matter_acts.Matter, self._ports.practice), r, act)}

        return self._call(do, speaks)

    def blob(self, request_id: str, token: str, sha: str, source: IO[bytes]) -> Answer:
        """Keep one finished file's bytes until the request ends."""

        def act(now: float) -> Answer:
            r = self._holder(request_id, token)
            if r["state"] != WITH_WORKSPACE:
                raise Refused("wrong_state", state=r["state"])
            if not results.SHA.fullmatch(sha):
                raise Refused("malformed_result")
            machine.beat(self._conn, request_id, now)
            path = self._doors.blob(request_id, sha)
            if not (path.is_file() and sha_of(path) == sha):
                _keep(path, sha, source)
            return {"sha256": sha}

        return self._call(act)

    def result(
        self, request_id: str, token: str, manifest: dict[str, Any], speaks: Iterable[int] | None = None
    ) -> Answer:
        """Give the finished work back (its form is in result.py). Accepted once; filed and sent by ``advance``."""

        def act(now: float) -> Answer:
            r = self._holder(request_id, token)
            sha = sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            if r["state"] != WITH_WORKSPACE:
                accepted = machine.receipt(self._conn, request_id, f"pass:{r['pass_n']}:result")
                if accepted is None:  # its time ran out, and nobody holds the work now
                    raise Refused("stale_pass", pass_n=r["pass_n"])
                if accepted.facts["result_sha"] == sha:
                    return {"result_sha": sha, "accepted_at": accepted.at}
                raise Refused("result_already_accepted")
            machine.beat(self._conn, request_id, now)
            try:
                checked = results.check(self._conn, self._doors, self._ports.practice, r, manifest, self._request_usd)
                return self._accept(r, checked, sha, now)
            except Refused as exc:
                if r["origin"] == limits.CORRECTION and exc.code in limits.STOPS_A_CORRECTION:
                    corrections.stop(self._conn, r, exc.code, now)
                else:
                    self._count(r, exc, sha, now)
                raise

        return self._call(act, speaks)

    def _accept(self, r: sqlite3.Row, checked: dict[str, Any], sha: str, now: float) -> Answer:
        with schema.tx(self._conn):
            if machine.row(self._conn, r["id"])["mail_seq"] != checked["mail_seq_seen"]:
                raise Refused("new_mail")  # it came while the result was being checked
            if attach.being_sorted(self._conn, r, now):
                raise Refused("mail_being_sorted")  # the same result again, once it is known whose that email is
            self._conn.execute(
                "INSERT OR REPLACE INTO request_results VALUES (?, ?, ?, ?, ?)",
                (r["id"], r["pass_n"], sha, checked["mail_seq_seen"], json.dumps(checked)),
            )
            key, how = f"pass:{r['pass_n']}:result", (WITH_WORKSPACE, RETURNED, machine.WORKSPACE)
            sets = {"matter_id": checked["matter_id"]}
            made = machine.move(self._conn, r["id"], *how, key, {"result_sha": sha}, now=now, sets=sets)
        return {"result_sha": sha, "accepted_at": made.at}

    def _count(self, r: sqlite3.Row, why: Refused, sha: str, now: float) -> None:
        """Keep a refusal that says something of the work. The same result refused again counts once."""
        if why.code == "answered_elsewhere":
            self._told(r["id"], why.detail["replies"], machine.WORKSPACE, now)
        if why.code in limits.NOT_COUNTED:
            return
        key = f"refused:{r['pass_n']}:{sha}"
        with schema.tx(self._conn):
            if machine.receipt(self._conn, r["id"], key) is None:
                sets = {"refusals": machine.row(self._conn, r["id"])["refusals"] + 1}
                how = (WITH_WORKSPACE, WITH_WORKSPACE, machine.WORKSPACE)
                machine.move(self._conn, r["id"], *how, key, {"code": why.code}, now=now, sets=sets)

    def _told(self, request_id: str, replies: list[dict[str, Any]], by: str, now: float) -> None:
        with schema.tx(self._conn):
            elsewhere.tell(self._conn, machine.row(self._conn, request_id), replies, by, now)

    # -- the driver --

    def advance(self) -> Answer:
        """Take every record as far as it goes now: sort, file, reply, close."""

        def act(now: float) -> Answer:
            self._driver.advance(now)
            return {}

        return self._call(act)

    def release(self) -> Answer:
        """The control is switched off: every record with nothing filed or sent goes back to the older route. One that
        holds a correction is kept too, and finished here: the older route has no place for it."""

        def act(now: float) -> Answer:
            released, kept = [], []
            for r in self._conn.execute("SELECT id FROM requests WHERE state <> 'closed' ORDER BY n").fetchall():
                try:
                    self._doors.close(r["id"], "released", now=now)
                    released.append(r["id"])
                except Refused:
                    kept.append(r["id"])
            return {"released": released, "kept": kept}

        return self._call(act)


def _keep(path: Path, sha: str, source: IO[bytes]) -> None:
    """Stream the bytes to ``path``, whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as part:
        while chunk := source.read(1 << 20):
            part.write(chunk)
        part.flush()
        os.fsync(part.fileno())
    if (got := sha_of(Path(part.name))) != sha:
        Path(part.name).unlink()
        raise Refused("not_those_bytes", sha256=got)
    Path(part.name).replace(path)


__all__ = ["PROTOCOL", "SUPPORTS", "Coordinator"]
