"""The three doors: ``file``, ``reply`` and ``close``. Nothing else files, sends, or ends a request.

Each effect is claimed on the record before it is made and settled after. On re-entry the outside is read first: a
file already there is found and never sent again, a reply already sent is found by its request and never sent again.
One caller at a time drives a request's doors (``Coordinator.advance``): a claim is what a restart reads, not a lock.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Any, cast

from control.coordinator import attach, elsewhere, limits, machine, matter_acts, schema
from control.coordinator.folders import Item, Place, item, resolve
from control.coordinator.machine import Refused
from control.coordinator.text import check_text
from control.ports import FILES_REFUSED, OPERATOR_ANSWERED, Mail, PortFailed, PracticeSystem, Reply, SentFile

ANSWERED, NOTHING_ASKED = "answered", "nothing_asked"


def sha_of(path: Path) -> str:
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def _at(stamp: str) -> float:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


class Doors:
    def __init__(self, conn: sqlite3.Connection, spool: Path, practice: PracticeSystem, mail: Mail) -> None:
        self._conn, self._practice, self._mail = conn, practice, mail
        self._spool = Path(spool)

    def blob(self, request_id: str, sha: str) -> Path:
        """Where a result's bytes are kept until the request ends."""
        return self._spool / request_id / sha

    def result(self, request_id: str) -> sqlite3.Row:
        found = self._conn.execute("SELECT * FROM request_results WHERE request_id = ?", (request_id,)).fetchone()
        if found is None:
            raise Refused("no_result")
        return found

    def manifest(self, request_id: str) -> dict[str, Any]:
        return json.loads(self.result(request_id)["manifest_json"])

    def items(self, request_id: str) -> list[Item]:
        manifest = self.manifest(request_id)
        return [item(raw, manifest["matter_id"]) for raw in manifest["items"]]

    # -- file --

    def file(self, request_id: str, it: Item) -> None:
        """File one item of the accepted result, once, and read it back."""
        filed = self._filing(request_id, it)
        if filed and filed["state"] == "done":
            return
        held = machine.row(self._conn, request_id)
        if held["state"] != limits.RETURNED:
            raise Refused("wrong_state", state=held["state"])
        if it not in self.items(request_id):
            raise Refused("not_in_result")
        path = self.blob(request_id, it.sha256)
        if not path.is_file() or sha_of(path) != it.sha256:
            raise Refused("bytes_missing", sha256=[it.sha256])
        if it.revises:
            self._version(request_id, it, path, filed is None)
        else:
            self._new_file(request_id, it, path, filed, held["tries"])

    def filed(self, request_id: str, *, now: float) -> None:
        """Every item is read back: the filing is over. A result with no items passes straight through."""
        rows = [(it.name, self._filing(request_id, it)) for it in self.items(request_id)]
        if left := [name for name, row in rows if row is None or row["state"] != "done"]:
            raise Refused("not_all_filed", names=left)
        # A later pass files again, so the receipt is the pass's.
        key = f"pass:{machine.row(self._conn, request_id)['pass_n']}:filed"
        machine.move(self._conn, request_id, limits.RETURNED, limits.FILED, machine.FILE_DOOR, key, now=now)

    def _filing(self, request_id: str, it: Item) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM request_filings WHERE request_id = ? AND item_sha256 = ? AND name = ? AND asked_for = ?",
            (request_id, it.sha256, it.name, it.asked_for),
        ).fetchone()

    def _claim(self, request_id: str, it: Item, place: Place) -> None:
        with schema.tx(self._conn):
            self._conn.execute(
                "INSERT INTO request_filings (request_id, item_sha256, name, asked_for, folder_id, folder_path, bytes, "
                "state) VALUES (?, ?, ?, ?, ?, ?, ?, 'claimed')",
                (request_id, it.sha256, it.name, it.asked_for, place.folder_id, place.path, it.bytes),
            )

    def _settle_filing(self, request_id: str, it: Item, file_id: str, state: str) -> None:
        with schema.tx(self._conn):
            self._conn.execute(
                "UPDATE request_filings SET file_id = ?, state = ? "
                "WHERE request_id = ? AND item_sha256 = ? AND name = ? AND asked_for = ?",
                (file_id, state, request_id, it.sha256, it.name, it.asked_for),
            )

    def _new_file(self, request_id: str, it: Item, path: Path, claim: sqlite3.Row | None, tries: int) -> None:
        if claim is None:
            place = self._used(request_id, it) or self._made(it.matter, resolve(self._practice, it))
            self._claim(request_id, it, place)
            folder_id, file_id = place.folder_id, ""
        else:  # an earlier try may have landed: look before sending anything
            folder_id = claim["folder_id"]
            file_id = self._kept(claim["file_id"], tries) or self._landed(it, folder_id)
        if not file_id:
            file_id = self._practice.add_file(
                it.matter, folder_id, it.name, path, lambda new: self._settle_filing(request_id, it, new, "begun")
            )
        self._settle_filing(request_id, it, file_id, "begun")
        if self._practice.read_back(file_id).sha256 != it.sha256:
            raise Refused("not_read_back")
        self._settle_filing(request_id, it, file_id, "done")

    def _kept(self, file_id: str, tries: int) -> str:
        """The begun file, while the practice system may hold any of it; empty once it plainly holds nothing. A file
        that is there with other bytes is only ever read again: sending it again could leave two."""
        if not file_id:
            return ""
        try:
            if self._practice.read_back(file_id).bytes:
                return file_id
        except PortFailed as exc:
            if exc.code != "no_such_file":
                raise
        if tries:
            return ""
        raise Refused("not_read_back")  # it may still be arriving

    def _landed(self, it: Item, folder_id: str) -> str:
        for f in self._practice.files(it.matter):
            if (f.folder_id, f.name) == (folder_id, it.name):
                if self._practice.read_back(f.file_id).sha256 == it.sha256:
                    return f.file_id
        return ""

    def _used(self, request_id: str, it: Item) -> Place | None:
        """Where this request already put a file asked for in the same place."""
        found = self._conn.execute(
            "SELECT folder_id, folder_path FROM request_filings WHERE request_id = ? AND asked_for = ? LIMIT 1",
            (request_id, it.asked_for),
        ).fetchone()
        return Place(found["folder_id"], found["folder_path"]) if found else None

    def _made(self, matter: str, place: Place) -> Place:
        folder_id, path = place.folder_id, place.path
        for name in place.make:
            folder_id = self._practice.make_folder(matter, name, folder_id)
            path = f"{path}/{name}" if path else name
        return Place(folder_id, path)

    def _version(self, request_id: str, it: Item, path: Path, first: bool) -> None:
        # The version's mark is read before its bytes, so a change between the two reads is refused by the system.
        held = next((f for f in self._practice.files(it.matter) if f.file_id == it.revises), None)
        if held is None:
            raise Refused("revised_file_gone")
        now_there = self._practice.read_back(it.revises).sha256
        if now_there not in (it.sha256, it.base_sha256):
            raise Refused("base_changed")
        if first:
            folders = self._practice.folders(it.matter)
            where = next((f.path for f in folders if f.folder_id == held.folder_id), "")
            self._claim(request_id, it, Place(held.folder_id, where))
        self._settle_filing(request_id, it, it.revises, "begun")
        if now_there != it.sha256:
            self._practice.add_version(it.revises, held.version, path)
            if self._practice.read_back(it.revises).sha256 != it.sha256:
                raise Refused("not_read_back")
        self._settle_filing(request_id, it, it.revises, "done")

    # -- reply --

    def reply(self, request_id: str, text: str, *, by: str, to_graph_id: str, now: float) -> str:
        """Send the request's one reply, or find that it was sent; the sent message's id. ``by``: the coordinator
        with a filed result and the matter's files it says to send, or the Operator answering the email itself."""
        check_text(text)
        held = machine.row(self._conn, request_id)
        prior = self._reply(request_id)
        if prior and prior["state"] == "sent" and held["state"] in (limits.REPLIED, limits.CLOSED):
            return prior["sent_id"]
        legal = {machine.COORDINATOR: limits.FILED, machine.OPERATOR: limits.WITH_OPERATOR}
        if held["state"] != legal[by]:
            raise Refused("wrong_state", state=held["state"])
        if prior:
            if sent_id := self.settle(request_id, now=now):
                return sent_id
            if prior["state"] != "lost" and now - prior["claimed_at"] < limits.RESEND_AFTER_S:
                raise Refused("reply_unsettled")
        files = self._to_send(request_id) if by == machine.COORDINATOR else ()
        recipient = self._claim_reply(held, to_graph_id, text, by, now)
        own = f"operator:{to_graph_id}"
        also = machine.receipt(self._conn, request_id, f"told:{own}") is not None
        try:
            sent_id = self._mail.send(Reply(request_id, to_graph_id, (recipient,), text, files, also))
        except PortFailed as exc:
            if exc.code == FILES_REFUSED:
                self._mark_reply(request_id, "lost")  # nothing went, and with these files nothing will
                raise Refused(FILES_REFUSED) from None
            if exc.code == OPERATOR_ANSWERED:
                self._mark_reply(request_id, "lost")
                told = [{"request_id": request_id, "sent_id": own}]
                with schema.tx(self._conn):  # whoever works on it is told of that reply, and stopped by it only once
                    elsewhere.tell(self._conn, held, told, machine.REPLY_DOOR, now)
                raise Refused("answered_elsewhere", replies=told) from None
            self._mark_reply(request_id, "unknown")  # it may have gone: the next try looks before it sends
            raise
        self._sent(request_id, sent_id, now)
        return sent_id

    def _to_send(self, request_id: str) -> tuple[SentFile, ...]:
        manifest = self.manifest(request_id)
        if not (sends := manifest.get("sends") or []):
            return ()
        practice = cast(matter_acts.Matter, self._practice)
        return matter_acts.sent_with(practice, manifest["matter_id"], sends, lambda s: self.blob(request_id, s), sha_of)

    def settle(self, request_id: str, *, now: float) -> str:
        """Whether a reply that did not say it was sent was sent: its id, with the record moved on, or empty."""
        prior, held = self._reply(request_id), machine.row(self._conn, request_id)
        if prior is None:
            return ""
        sent_id = prior["sent_id"] or self._mail.sent_lookup(request_id) or ""
        if sent_id and prior["by"] == machine.OPERATOR and held["state"] == limits.FILED:
            # The Operator's own answer went out late, and the finished work's reply never can: not a delivery.
            raise Refused("operator_already_replied")
        if sent_id:
            self._sent(request_id, sent_id, now)
        elif prior["by"] == machine.OPERATOR and now - prior["claimed_at"] > limits.REPLY_LOST_S:
            self._mark_reply(request_id, "lost")
        return sent_id

    def unsettled(self, request_id: str) -> bool:
        prior = self._reply(request_id)
        return prior is not None and prior["state"] in ("claimed", "unknown")

    def _reply(self, request_id: str) -> sqlite3.Row | None:
        return self._conn.execute("SELECT * FROM request_replies WHERE request_id = ?", (request_id,)).fetchone()

    def _claim_reply(self, held: sqlite3.Row, to: str, text: str, by: str, now: float) -> str:
        """Claim the send and give its recipient, unless the same person was answered elsewhere since: read and
        claimed in one transaction, so of two records only one can send."""
        with schema.tx(self._conn):
            email = self._conn.execute(
                "SELECT sender FROM request_emails WHERE request_id = ? AND graph_id = ?", (held["id"], to)
            ).fetchone()
            if email is None:
                raise Refused("email_not_found")
            if already := elsewhere.answered(self._conn, held, {email["sender"]}):
                raise Refused("answered_elsewhere", replies=already)
            self._conn.execute(
                "INSERT INTO request_replies (request_id, to_graph_id, recipient, text, text_sha256, by, state, "
                "claimed_at) VALUES (?, ?, ?, ?, ?, ?, 'claimed', ?) ON CONFLICT (request_id) DO UPDATE SET "
                "to_graph_id = excluded.to_graph_id, recipient = excluded.recipient, text = excluded.text, "
                "text_sha256 = excluded.text_sha256, by = excluded.by, state = 'claimed', "
                "claimed_at = excluded.claimed_at",
                (held["id"], to, email["sender"], text, sha256(text.encode()).hexdigest(), by, now),
            )
        return str(email["sender"])

    def _mark_reply(self, request_id: str, state: str, sent_id: str = "", at: float | None = None) -> None:
        with schema.tx(self._conn):
            self._conn.execute(
                "UPDATE request_replies SET state = ?, sent_id = ?, sent_at = ? WHERE request_id = ?",
                (state, sent_id, at, request_id),
            )

    def _sent(self, request_id: str, sent_id: str, now: float) -> None:
        self._mark_reply(request_id, "sent", sent_id, now)  # first and alone: it is true whatever the record says next
        state = machine.row(self._conn, request_id)["state"]
        facts = {"sent_id": sent_id}
        machine.move(self._conn, request_id, state, limits.REPLIED, machine.REPLY_DOOR, "reply", facts, now=now)

    # -- a try that failed --

    def failed(self, request_id: str, code: str, *, now: float) -> None:
        """Count a filing or a reply that did not happen, and set when it is tried again."""
        held = machine.row(self._conn, request_id)
        state, tries = held["state"], held["tries"] + 1
        by = {limits.RETURNED: machine.FILE_DOOR, limits.FILED: machine.REPLY_DOOR}[state]
        sets = {"tries": tries, "next_try_at": now + limits.PAUSES[min(tries, len(limits.PAUSES)) - 1]}
        machine.move(self._conn, request_id, state, state, by, None, {"failed": code}, now=now, sets=sets)

    # -- close --

    def close(self, request_id: str, why: str, *, now: float, because: str = "") -> bool:
        """End the request; False when it had ended already. The only writer of ``closed_at``. Mail that the ending
        does not cover moves to a record that follows this one, in the same transaction. ``because``: a code."""
        ending = limits.ENDINGS[why]
        with schema.tx(self._conn):
            held = machine.row(self._conn, request_id)
            if held["state"] == limits.CLOSED:
                return False
            if held["state"] not in ending.states or ending.origin not in ("", held["origin"]):
                raise Refused("not_an_ending_here", why=why, state=held["state"])
            filed = self._filed_ids(request_id)
            if why == "released":
                self._may_be_released(held, filed)
            seen = self._covered(held, why) if ending.answers else held["mail_seq"]
            flag = ending.flag or (held["origin"] == limits.CORRECTION and why == "nothing_asked")
            facts = {"why": why, "because": because, "firm": ending.firm, "flag": flag, "filed": filed}
            sets = {"closed_at": now, "why": why, "mail_seq": seen}
            machine.move(
                self._conn,
                request_id,
                held["state"],
                limits.CLOSED,
                machine.CLOSE_DOOR,
                "close",
                facts,
                now=now,
                sets=sets,
            )
            attach.carry(self._conn, request_id, seen, now)
        shutil.rmtree(self._spool / request_id, ignore_errors=True)
        return True

    def _may_be_released(self, held: sqlite3.Row, filed: list[str]) -> None:
        if filed or self._reply(held["id"]) or matter_acts.any_done(self._conn, held["id"]):
            raise Refused("something_went_out")
        if self._conn.execute("SELECT 1 FROM request_corrections WHERE request_id = ?", (held["id"],)).fetchone():
            raise Refused("holds_a_correction")  # the older path would never hear of it

    def told_how(self, request_id: str) -> str:
        """The close reason of a request whose reply was sent."""
        prior = self._reply(request_id)
        if prior is None or prior["by"] == machine.OPERATOR:
            return "answered"
        return "asked_firm" if self.manifest(request_id)["asks_firm"] else "delivered"

    def _filed_ids(self, request_id: str) -> list[str]:
        done = "SELECT file_id FROM request_filings WHERE request_id = ? AND state = 'done' ORDER BY rowid"
        return [f["file_id"] for f in self._conn.execute(done, (request_id,))]

    def _covered(self, held: sqlite3.Row, why: str) -> int:
        """The last email this ending deals with, from what is on record; refused when the record does not show it."""
        if held["state"] == limits.LISTED:
            return 1  # Intake reads a listed record's first email
        if held["state"] == limits.FILED:
            manifest = self.manifest(held["id"])
            if why == "already_answered":
                return manifest["covered"]
            if why == "corrected":
                if not self._filed_ids(held["id"]):
                    raise Refused("nothing_corrected")
            elif manifest["items"] or manifest["reply_text"] or not self._nothing_asked(held, manifest):
                raise Refused("something_was_asked")
            return manifest["mail_seq_seen"]
        prior = self._reply(held["id"])
        if prior is None or prior["state"] != "sent" or self.told_how(held["id"]) != why:
            raise Refused("no_such_reply", why=why)
        if prior["by"] == machine.COORDINATOR:
            return self.manifest(held["id"])["mail_seq_seen"]
        return self.emails(held["id"])[prior["to_graph_id"]]["seq"]

    @staticmethod
    def _nothing_asked(held: sqlite3.Row, manifest: dict[str, Any]) -> bool:
        if held["origin"] == limits.CORRECTION:
            return bool(manifest["refutes"])
        return set(manifest["verdicts"].values()) == {NOTHING_ASKED}

    def emails(self, request_id: str) -> dict[str, sqlite3.Row]:
        found = self._conn.execute("SELECT * FROM request_emails WHERE request_id = ? ORDER BY seq", (request_id,))
        return {e["graph_id"]: e for e in found}

    def covered_by(self, request_id: str, message_id: str) -> int:
        """The last of the request's emails that our message ``message_id`` came after and could answer: one sent to
        its sender on another record, or one standing in its conversation."""
        emails = list(self.emails(request_id).values())
        sent = self._conn.execute(
            "SELECT recipient, sent_at FROM request_replies WHERE sent_id = ? AND state = 'sent'", (message_id,)
        ).fetchone()
        if sent:
            who = sent["recipient"].casefold()
            seqs = [
                e["seq"] for e in emails if e["sender"].casefold() == who and _at(e["received_at"]) <= sent["sent_at"]
            ]
        else:
            seqs = []
            for conversation in {e["conversation_id"] for e in emails} - {None}:
                here = {m.message_id: m for m in self._mail.incoming(conversation)}
                ours = here.get(message_id)
                if ours and ours.ours:
                    before = [e for e in emails if e["conversation_id"] == conversation]
                    seqs = [e["seq"] for e in before if _at(e["received_at"]) <= _at(ours.received_at)]
        if not seqs:
            raise Refused("no_such_reply", why="already_answered")
        return max(seqs)


__all__ = ["ANSWERED", "NOTHING_ASKED", "Doors", "sha_of"]
