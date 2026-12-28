"""A request finished by a person at SMD, once the Document Deliverables System has given it back: their files checked
by code as the older hand tools check them (result_check.py), then saved and replied to by that system's own finish
(eight/finish.py), each document on the matter of the task it was made for, in one reply.

    python -m workrunner_adapters.hand_finish read <row> --seat-app hermes-<slug>
    python -m workrunner_adapters.hand_finish save <row> <result.json> --seat-app hermes-<slug>
    python -m workrunner_adapters.hand_finish save <row> --seat-app hermes-<slug>      go on with a save cut short

``read`` lays the conversation out and names each task. ``result.json`` is the Worker's own form (eight/pages/worker.md):
where a request has more than one task, each file gives its ``task``. The last line is ``HAND <row> <code>``.

Only a request given back (``person:<why>``) and not open here again, under the lock every run of it takes. A result
is saved as the check passed it, byte for byte, or not at all; the check makes its paid read. With no result, a save
that was begun is gone on with as it was planned and nothing is checked: one the system itself began never was, and is
said so. The word that the request is still being worked on (stuck_word.py), sent after the conversation was read, stops
nothing. A person's own hold on the request stops the system's runs; it is set aside here for this command alone.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from eight import save as saves
from eight.finish import ANSWERED, FOR_SMD, Route
from eight.plumbing import Row, Seat, ops, thread
from eight.plumbing.seat import error_code
from eight.record import Place, Record
from workrunner_adapters import hand_closed, handover_from_worker, handover_finish, library_choice
from workrunner_adapters import result_bar, result_check, stuck_word
from workrunner_adapters.seat_home import keep_as_delivered

OPEN, NOT_GIVEN_BACK, WORKING = "still_open_here", "not_given_back", "being_worked_on"
#: Part of it is saved: only what was checked then may be finished. And with nothing begun, there is nothing to go on with.
BEGUN, NOTHING_BEGUN = "save_begun_go_on_without_a_result", "nothing_begun_give_a_result"
NEVER_CHECKED = (
    "NOT CHECKED: any of it. The system began this save itself, and it goes on with those documents and that reply: "
    "{names}. Read them on the matter."
)
CHRONOLOGY_LEFT = "If the chronology was not made, say so in the reply and in the result's `left`."
NOT_LOOKED = (
    "NOT CHECKED: whether the signer's voice was laid out before the work was written, and whose papers it took. "
    "This request's library was not laid out by the older tools, which keep that record: look yourself."
)


class Hand(Route):
    """The system's finish, for a person: it saves nothing but the very bytes code's check passed."""

    def _nothing_new(self, row: Row) -> None:
        try:
            return super()._nothing_new(row)
        except saves.Stop as stop:
            if stop.code != ANSWERED or not self._took_our_word(row):
                raise
        super()._nothing_new(row)

    def _took_our_word(self, row: Row) -> bool:
        """Our own word that the request is still being worked on, sent since the conversation was read, noted as read."""
        at = self.rec.home / thread.AFTER_CLAIM
        read = json.loads(at.read_text(encoding="utf-8"))
        got = ops.answer_thread(self.seat, request_ref=row.request_ref, since=read["read_to"])
        known = read.get("sent") or []
        new = [m for m in got.get("sent") or [] if m not in known and stuck_word.ours(str(m.get("text") or ""))]
        if new:
            thread.whole(at, json.dumps({**read, "sent": [*known, *new]}, indent=1))
        return bool(new)

    def _readied(self, row: Row) -> dict[str, Any]:
        plan = super()._readied(row)
        if not handover_finish.checked(self.rec.home, {"filings": plan["files"]}):
            raise saves.Stop("finish_not_checked", "A file is not the one the check passed: run `save` again with it.")
        held = [(f["matter_id"], f["sha256"]) for f in plan["files"]]
        if twice := [f["name"] for f, at in zip(plan["files"], held, strict=True) if held.count(at) > 1]:
            raise saves.Stop("same_document_twice", f"The same bytes for one matter, where they are saved once and under "
                             f"one name: {', '.join(twice)}. Hand back one, and name it alone in the reply.")  # fmt: skip
        return plan


@contextmanager
def _given_back(rec: Record) -> Iterator[str]:
    """Nothing said while the request is this command's to finish, its lock held and the person's own hold set aside;
    else why it is not."""
    if not rec.take():
        yield WORKING
        return
    held = thread.held_by_person
    try:
        if rec.row in [row for row, _task in rec.place.tasks()]:
            yield OPEN
        elif not str(rec.state.get("ended") or "").startswith("person:"):
            yield NOT_GIVEN_BACK
        else:
            thread.held_by_person = lambda _home: False
            yield ""
    finally:
        thread.held_by_person = held
        rec.drop()


def read(rec: Record, door: Seat) -> str:
    with _given_back(rec) as why:
        if why:
            return why
        route = Hand(rec, door)
        if (code := route.lay("hand")) != "ok":
            return code
        print(f"The conversation: {rec.home / 'inputs' / 'request'}")
        for t in route._row().raw["tasks"]:
            print(f"TASK {t['id'] or '(the only one)'}: {t['lane'] or 'what the email asks'}, "
                  f"on matter {t['matter_id'] or 'not set'}")  # fmt: skip
        return "read"


def save(rec: Record, door: Seat, result: dict[str, Any] | None) -> str:
    with _given_back(rec) as why:
        if why:
            return why
        if (begun := saves.began(rec.home)) == (result is not None):
            return BEGUN if begun else NOTHING_BEGUN
        route = Hand(rec, door)
        if result is not None and (refused := _check(route, result)):
            return refused
        if begun:
            _say_unchecked(rec.home)
        code = route.finish()
        if code == "delivered":
            keep_as_delivered(rec.home)
            for task in (rec.row, f"{rec.row}-person"):  # its own, and the one that gave it to a person
                hand_closed.set_aside_tasks(rec.place.home / "inbox", task)
            rec.save(ended="filed")
        elif said := route.sent_back(FOR_SMD):
            print(said)
        return code


def _check(route: Hand, result: dict[str, Any]) -> str:
    """Nothing said once code's check passed the result and it lies where the finish reads it, each file still naming its task."""
    rec, door = route.rec, route.seat
    if (code := route.ours()) != "ok":
        return code
    row = route._row().raw
    try:
        got = result_check.run(rec.home, row, result, owed=rec.row, seat=lambda op, args: door.call(op, **args))
    except BaseException:
        result_check.crashed(rec.home)
        raise
    _say(rec.home, got, bool(result.get("files")))
    if refused := handover_from_worker.refusal(got):
        print(handover_from_worker.sent_back(rec.home, refused) or f"See {rec.home / result_check.CHECK_JSON}")
        if any(f["code"] == result_bar.NOT_MEASURED for f in got.findings):
            print(CHRONOLOGY_LEFT)
        return refused
    thread.whole(rec.work / "result.json", json.dumps(result, indent=1))
    return ""


def _say_unchecked(home: Path) -> None:
    files = saves.load(home / saves.PLAN)["files"]
    if not handover_finish.checked(home, {"filings": files}):
        print(NEVER_CHECKED.format(names=", ".join(f["name"] for f in files)))


def _say(home: Path, got: result_check.Checked, files: bool) -> None:
    """What the check noted, and each part of it that had nothing to read: a part that did not look never reads as passed."""
    lines = [*got.lines, *(f"NOT CHECKED: {part}" for part in got.skipped)]
    lines += [f"NOTE {n['code']} {n.get('file') or ''}: {n.get('say') or ''}" for n in got.notes]
    if files and not any((home / "library").glob(f"*/examples/{library_choice.CHOICE}")):
        lines.append(NOT_LOOKED)
    print("\n".join(lines))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.hand_finish")
    ap.add_argument("what", choices=("read", "save"))
    ap.add_argument("row")
    ap.add_argument("result", nargs="?", type=Path)
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    a = ap.parse_args(argv)
    rec = Record(Place(a.repo, a.seat_app, ""), a.row)
    try:
        door = Route.open_seat(rec)
        given = json.loads(a.result.read_text(encoding="utf-8")) if a.result else None
        code = read(rec, door) if a.what == "read" else save(rec, door, given)
    except Exception as exc:  # noqa: BLE001 - the last line is what the person goes by, whatever broke
        traceback.print_exc(file=sys.stderr)
        code = f"crashed:{error_code(exc)}"
    print(f"HAND {a.row} {code}")
    return 0 if code in ("read", "delivered") else 1


if __name__ == "__main__":
    raise SystemExit(main())
