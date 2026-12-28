"""The person whose request is stuck is told, once, in their own thread, that the Operator is still on it.

    python -m workrunner_adapters.stuck_word --seat-app hermes-<slug> --repo R --home ~/workrunner

Run by bin/ops-monitor where ``monitor.stuck_word`` in workspaces.json is ``true``; anything else is off. A request the
Document Deliverables System gave to SMD (``person:<why>``, eight/record.py) gets :data:`WORDS`, through the seat's own note
(note_by_hand.py), which sends the same words on the same email once however often it is asked. The finished work follows in
the same thread. The seat is asked first: the row is open, this workspace's, a "request", not paused, and nobody has replied.

ONLY AN ENDING OF THE LAST :data:`FRESH_S`, by the line its closing wrote. So nothing old is answered when the switch is first
turned on, or after a workspace was stopped; and a row SMD has is not read for longer than that (each read keeps it from its
deadline). The record's own ``at`` will not do: SMD reading the request (hand_finish.py) moves it.

NOT WHILE ANOTHER REQUEST OF THE SAME CONVERSATION IS OPEN HERE. Its Lead would be sent back to read these words as a reply it
had not seen, paid for, and the second time the request would go to SMD.

NOT WHERE THE LEAD FOUND NOTHING TO DO: nothing was asked, it was answered, or it could not tell which matter. "I'm still
working on this" would not be true, and SMD may have to ask the person.

The seat does not count this note as SMD's answer to an open item from the same email (workspace_broker/ops_owed.py, by
:data:`MARK`). BEFORE THE SWITCH IS FIRST TURNED ON, one thing elsewhere: the older hand finish (handover_finish.py
``answered_since``) must pass over these words as hand_finish.py does; until then it sends the work back once because of them.

NOT COVERED, on purpose: a row the seat opened as "no_reply" (the seat would take these words for the answer and refuse the
finished one: workspace_broker/thread_answered.py ``after_finish``), and a row the seat itself ends at its deadline.
"""

from __future__ import annotations

import argparse
import re
import time
import traceback
from calendar import timegm
from pathlib import Path

from eight.coordinator import last_line
from eight.plumbing import cost, take
from eight.plumbing.thread import whole
from eight.record import ROW, Place, Record
from workrunner_adapters import note_by_hand
from workspace_broker.note_ledger import RECORDED_BY_STUCK_WORD

WORDS = (
    "I'm still working on this. You don't need to do anything."  # the Captain's, 2026-12-27; the send adds "Thanks,"
)
FRESH_S = 2 * 3600.0
MARK = RECORDED_BY_STUCK_WORD  # in the request's record: how it was settled, and it is never asked about again
CLOSED = re.compile(r"^MONITOR \S+ person:\S+ at=(\d{8}T\d{6}Z)$", re.M)


def ours(text: str) -> bool:
    """Whether a message this mailbox sent is these words and nothing more."""
    return " ".join(text.split()) in (WORDS, f"{WORDS} Thanks,")


def no_work(rec: Record) -> bool:
    """Whether the Lead's latest word on the request is that there is nothing to do."""
    said = rec.state.get("said") or {}
    if again := said.get("lead again"):  # as eight/coordinator.py ``work`` takes each: any other word means work
        return last_line(again).startswith("LEAD: ALREADY ANSWERED")
    first = last_line(said["lead"]) if said.get("lead") else ""
    return first.startswith("LEAD: ") and first != "LEAD: PLAN"


def waiting(rec: Record) -> bool:
    """Whether, by what lies here alone, the person is owed the words."""
    if not str(rec.state.get("ended") or "").startswith("person:") or (rec.dir / MARK).exists() or no_work(rec):
        return False
    said = [p.read_text(encoding="utf-8") for p in (rec.place.home / "outbox").glob(f"task-monitor-*-{rec.row}.md")]
    ends = [timegm(time.strptime(at, "%Y%m%dT%H%M%SZ")) for text in said for at in CLOSED.findall(text)]
    if not ends or time.time() - max(ends) > FRESH_S or take.routine(rec.home):
        return False
    inbox, talk = rec.place.home / "inbox", take.conversation(rec.home)
    tasks = [*inbox.glob("monitor-*.md"), *inbox.glob("task-monitor-*.md")]
    here = [m.group() for t in tasks if (m := ROW.search(t.stem))]
    return rec.row not in here and all(take.conversation(rec.home.parent / row) != talk for row in here)


def tell(rec: Record, call: note_by_hand.SeatCall) -> str:
    """How it was settled, for good; "" when it was not: the next tick asks again, and the seat never sends twice."""
    got = call("handover_row", {"owed_id": rec.row})
    if not got.get("ok"):
        return "closed" if got.get("error") in take.CLOSED else ""
    row = got["row"]
    if row.get("reason") != "request":
        return "not_a_request"
    if row.get("seat_paused") or row.get("seat_turn_open") is not False or not (email := row.get("request_graph_id")):
        return ""
    a = note_by_hand.parser().parse_args(
        ["--seat-app", rec.place.seat_app, "--text", WORDS, "--approved-by", "the Captain", "--recorded-by", MARK]
    )
    a.graph_id = email
    seen = call("note_preview", {"request": note_by_hand.request_of(call, a)})
    if not seen.get("ok") or (p := seen.get("reply") or {}).get("ok") is not True:
        return ""  # no answer, or a mailbox the seat could not read: nothing was decided
    if p.get("accepted") is not True:
        print(f"REFUSED: {p.get('reason')}")
        return "refused"
    if p.get("sent"):  # by an earlier tick that did not live to write it down
        return str(p["sent"])
    replied = call("handover_answered", {"owed_id": rec.row})
    if not replied.get("ok") or not isinstance(replied.get("answered"), bool):
        return ""
    if replied["answered"]:
        return "answered"
    a.confirm = p["digest"]
    return {0: "sent", 1: "", 2: "refused"}[_send(a, call)]


def _send(a: argparse.Namespace, call: note_by_hand.SeatCall) -> int:
    try:
        return note_by_hand.run(a, call)
    except note_by_hand.Refused as no:
        print(f"REFUSED: {no}")
        return 2


def tick(place: Place, call: note_by_hand.SeatCall) -> None:
    if cost.firm(place.repo, place.seat_app, "monitor").get("stuck_word") is not True:
        return
    for at in sorted((place.home / "state" / "monitor" / "eight").glob("*/state.json")):
        try:
            rec = Record(place, at.parent.name)
            if not ROW.fullmatch(rec.row) or not waiting(rec) or not rec.take():
                continue  # a run of it, a person finishing it, or another tick has the lock
            try:
                if waiting(rec) and (how := tell(rec, call)):
                    whole(rec.dir / MARK, how + "\n")
                    print(f"STUCK {rec.row} {how}")
            finally:
                rec.drop()
        except Exception:  # noqa: BLE001 - one bad record never holds up the rest
            traceback.print_exc()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.stuck_word")
    for flag in ("--seat-app", "--repo", "--home"):
        ap.add_argument(flag, required=True)
    a = ap.parse_args(argv)
    from workrunner_adapters.seat_calls import RealSeat

    tick(Place(Path(a.repo), a.seat_app, "", Path(a.home).parent), RealSeat(a.seat_app, Path(a.repo)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
