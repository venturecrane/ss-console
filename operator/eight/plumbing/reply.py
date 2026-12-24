"""The one ending of a request: its files saved, then one reply. Safe to ask again after a death anywhere.

The seat closes a row once and replies once. What it does not know is what was saved, so the record of that is on
disk before the reply is asked for (``REPLY``). From then on a try saves nothing: it asks whether anything was written
since, then for that same reply.

Every ending is a plain code:

  delivered, already_delivered   done
  not_yet:<why>                  ask again in a minute, everything as it is
  new_email                      something was written since the work began: a Lead reads the conversation again
  answered_meanwhile             somebody replied after the request was taken: the same
      ``:saved`` on either: the files are saved and stay as they are. Only the message is written again, once.
  refused:<code>[:<n>],...       the Worker can put it right; n is the file's place in its list. Nothing was saved,
                                 or the files are and only the message is wrong
  for_smd:<code>:ended           it cannot be finished here, and the row HAS gone back to SMD. Nothing done here later
                                 replies to it
  elsewhere:<code>               this request is not this code's at all: another route or workspace has it
"""

from __future__ import annotations

import fcntl
import json
import time
from collections.abc import Callable
from email.utils import parseaddr
from pathlib import Path
from typing import Any

from eight.plumbing import AFTER_CLAIM, END_CODES, OLD_RECEIPTS, QUIET_FORMS, REPLY, REPLY_DONE, SAVES
from eight.plumbing import Row, Seat, check, cost, ops, ready_made, save, since
from eight.plumbing.save import Stop, keep, load, refused, stop_for

DONE, ENDED, WISHES = f"{SAVES}/delivered.json", f"{SAVES}/ended.json", f"{SAVES}/preferences.json"
#: What the daily sweep looks for: a home is deleted 30 days after the date in it.
SWEEP = ".DELIVERED"
#: The old code's note that a finish of its own was cut short.
OLD_REDO = "restage.json"
#: A row the seat says one of these of has nothing left to give back.
GONE = {"not_the_workspaces", "already_delivered", "no_such_row"}
MOST_WISHES, WISH_TRIES, WISH_CHARS = 5, 4, range(20, 301)


def finish(seat: Seat, home: Path, result: Path, *, settings: dict[str, Any]) -> str:
    """The Worker's hand-back saved and replied to, once: as the Checker passed it (``check.checked``), and with
    nothing written since a Lead last read the conversation (``since.lay``). ``settings``: the firm's own
    (``cost.settings``)."""
    return _locked(home, lambda: _ending(seat, home, lambda: _finish(seat, home, result, settings)))


def end_quietly(seat: Seat, home: Path, form: str, *, answered_by: str = "") -> str:
    """Closed with no reply: nothing was asked, or the email ``answered_by`` already answered it. Never once anything
    was saved: the client would find files that nobody told them of."""

    def act() -> str:
        if form not in QUIET_FORMS or (form == "already_answered" and not answered_by):
            raise refused(["form_unknown" if form not in QUIET_FORMS else "answered_by_missing"])
        if save.touched(home):
            raise refused(["files_already_saved"])
        since.unchanged(seat, home, quiet=True)
        record = {"owed_id": home.name, "form": form} | ({"answered_by": answered_by} if answered_by else {})
        keep(home / REPLY, {"record": record, "mark": since.mark(home)})
        return _deliver(seat, home, record)

    return _locked(home, lambda: _ending(seat, home, act))


def end(seat: Seat, home: Path, code: str) -> str:
    """Back to SMD for a reason of the caller's own: ``ended``, or ``already_delivered`` when it had closed after all.
    Not needed after a ``for_smd``: that has been done. ``for_smd:reply_<why>``: closed, and its reply never goes."""
    if code not in END_CODES:
        raise ValueError(f"not a code a request ends with: {code}")

    def act() -> str:
        if load(home / DONE):
            return "already_delivered"
        _to_smd(seat, home, f"for_smd:{code}", code)
        if ops.handover_row(seat, owed_id=home.name).get("error") != "already_delivered":
            return "ended"
        (home / ENDED).unlink()  # before the reply is asked for: a try cut short here is finish's to go on with
        _closed(seat, home)
        return "already_delivered"

    return _locked(home, act)


def _locked(home: Path, act: Callable[[], str]) -> str:
    """One run at a time on a request: two would each look, each find no file, and each save it."""
    try:
        (home / SAVES).mkdir(parents=True, exist_ok=True)
        with (home / SAVES / "lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return "not_yet:another_run"
            return act()
    except Stop as exc:
        return exc.code
    except OSError:  # this disk: every receipt is written before its send, so nothing went unrecorded
        return "not_yet:disk"


def _ending(seat: Seat, home: Path, act: Callable[[], str]) -> str:
    """``act``'s ending. One for SMD gives the row back here, so no caller can leave a request that nobody has."""
    try:
        if ended := load(home / ENDED):
            raise Stop(ended["why"])
        return _unless_done(seat, home, act)
    except Stop as exc:
        if not exc.code.startswith("for_smd:"):
            raise
        _to_smd(seat, home, exc.code, "work_not_finished")
        return f"{exc.code}:ended"


def _to_smd(seat: Seat, home: Path, why: str, code: str) -> None:
    """The row given back, asked for until the seat has answered. Why is on disk first: from then on no try does
    anything else, or a reply could go out for a request that SMD has been told to do."""
    try:
        held = load(home / ENDED)
    except Stop:  # unreadable: it is written new, and the seat ends a row only once
        held = {}
    if held.get("told"):
        return
    held = {"why": held.get("why") or why, "told": False}
    keep(home / ENDED, held)
    got = ops.handover_end(seat, owed_id=home.name, code=code)
    if got["ok"] and not got["ended"]:  # gone already; or its page to SMD did not land, and the row is still here
        got = ops.handover_row(seat, owed_id=home.name)
        if got["ok"]:
            raise Stop("not_yet:end_not_landed")
    if not got["ok"] and got["error"] not in GONE:
        raise Stop(f"not_yet:{got['error']}")
    keep(home / ENDED, {**held, "told": True})


def _unless_done(seat: Seat, home: Path, act: Callable[[], str]) -> str:
    if load(home / DONE):
        _remember(seat, home)
        return "already_delivered"
    # Its receipts are not ours to read: saving might be saving twice. One cut short was renamed with them inside.
    if any(home.glob(f"{OLD_RECEIPTS}*")) or (home / OLD_REDO).exists():
        raise Stop("elsewhere:begun_by_the_old_code")
    if kept := load(home / REPLY):
        return _still(seat, home, kept, act)
    try:
        return act()
    except Stop as exc:
        if exc.code == "already_delivered":
            _closed(seat, home)
        raise


def _still(seat: Seat, home: Path, kept: dict[str, Any], act: Callable[[], str]) -> str:
    """The reply an earlier try kept, which may be hours old: asked for again only while nothing was written since and
    nobody took the request, unless the seat has it already, which then sends the words it has, once."""
    record = kept["record"]
    try:
        since.unchanged(seat, home, quiet=record["form"] in QUIET_FORMS)
    except Stop as exc:
        if exc.code.startswith(("new_email", "answered_meanwhile")):
            (home / REPLY).unlink()  # the row is open, so it never went: the words are written again
        if exc.code != "already_delivered":
            raise
        return _deliver(seat, home, record)
    if kept["mark"] == since.mark(home):
        return _deliver(seat, home, record)
    (home / REPLY).unlink()  # a Lead has read more since these words were written
    return act()


# -- the reply ---------------------------------------------------------------------------------------------------------


def _finish(seat: Seat, home: Path, result: Path, settings: dict[str, Any]) -> str:
    row, plan = since.unchanged(seat, home), save.pinned(home) if save.began(home) else None
    if plan and plan["matter_id"] != row.matter_id:
        raise Stop("for_smd:another_matter_since")
    given, made = check.handed_back(home, result, row), []
    if plan:  # some may be saved: these files, whatever is handed back now, and only its message is new
        form, names = plan["form"], {f.key: f.name for f in plan["files"]}
    else:
        form = given.get("form")
        if form not in ("new_document", "revision", "answer") or (form == "answer" and given.get("files")):
            raise refused(["answer_with_files" if form == "answer" else "form_unknown"])
        made = [] if form == "answer" else check.prepare(seat, home, row, form, given.get("files"))
        names = {m.file.key: m.file.name for m in made}
    message, blocks = check.message(given.get("message"), names), _blocks(home, row, form, settings)
    staged = ops.handover_stage(seat, owed_id=home.name)  # only now: once staged, no matter can be set to mend it
    if not staged["ok"]:
        raise stop_for(staged["error"])
    if made:
        if since.ours(seat, home).matter_id != row.matter_id:  # set by an agent since it was read above
            raise Stop("for_smd:another_matter_since")
        save.pin(seat, home, row.matter_id, form, made)
    record = {**blocks, "owed_id": home.name, "form": form, "message": message, "files": []}
    if names:
        record["files"] = save.save_all(seat, home)
        since.unchanged(seat, home)
    keep(home / WISHES, {"wishes": _wishes(given.get("preferences"))})
    keep(home / REPLY, {"record": record, "mark": since.mark(home)})
    return _deliver(seat, home, record)


def _blocks(home: Path, row: Row, form: str, settings: dict[str, Any]) -> dict[str, Any]:
    """What a ready-made run adds to the seat's record. The seat refuses a delivery that lacks a block it needs, and
    silently drops one it does not know: both are found here, before a file is saved with no reply to follow it.
    ``record_for`` in a run's settings says which requests the seat needs its block on. That the names there are the
    seat's own is a test on the settings file itself (test_ending.py)."""
    blocks = ready_made.for_the_record(home) or {}
    runs = [e for e in ready_made.declared(settings).values() if "record" in e]
    if any("record_for" not in e for e in runs) or set(blocks) - {e["record"] for e in runs}:
        raise Stop("for_smd:record_block_unknown")
    needed = {e["record"] for e in runs if form != "answer" and cost.is_named(row.raw, e["record_for"])}
    if any(not isinstance(blocks.get(name), dict) or not blocks[name] for name in needed):
        raise Stop("for_smd:record_block_missing")
    return blocks


def _deliver(seat: Seat, home: Path, record: dict[str, Any]) -> str:
    """The same record, as often as it takes: the seat sends the first words it recorded, once."""
    got = ops.handover_deliver(seat, record=record)
    if not got["ok"]:
        stop = stop_for(got["error"])
        if stop.code.startswith("for_smd") and _words_refused(record, got["error"]):
            (home / REPLY).unlink()  # the row is open and nothing went: the words may be written again
            raise refused([got["error"]])
        raise stop
    if got["reply"] not in REPLY_DONE and record["form"] not in QUIET_FORMS:
        raise Stop(f"{'not_yet' if got['reply'] in ('failed', 'unknown') else 'for_smd'}:reply_{got['reply']}")
    _done(seat, home, got["reply"], record["form"])
    return "delivered"


def _closed(seat: Seat, home: Path) -> None:
    """The row is closed. With a reply of ours kept it may have closed on that and not sent it yet, so it is asked for
    again; with none, somebody else closed it and nothing more is ours to do."""
    if kept := load(home / REPLY):
        _deliver(seat, home, kept["record"])
    else:
        _done(seat, home, "", "")


def _done(seat: Seat, home: Path, said: str, form: str) -> None:
    keep(home / DONE, {"reply": said, "form": form})
    keep(home / SWEEP, (time.strftime("%Y-%m-%d") + "\n").encode())
    _remember(seat, home)


def _words_refused(record: dict[str, Any], code: str) -> bool:
    """Whether the seat refused what was written, not the row: it says so before it closes anything."""
    return code in {"message_has_ssn", "empty_message", "unworded", "not_answered"} or (
        record["form"] in QUIET_FORMS and code not in {"not_the_workspaces", "no_such_row", "already_delivered"}
    )


# -- how the client likes things ---------------------------------------------------------------------------------------


def _wishes(given: Any) -> list[dict[str, Any]]:
    """The lasting preferences the Worker found, each the signer's own sentence. The seat checks that it is theirs."""
    out = []
    for w in given if isinstance(given, list) else []:
        quote = str(w.get("quote") or "").strip() if isinstance(w, dict) else ""
        if len(quote) in WISH_CHARS and w.get("kind") and w.get("about", "wording") in ("wording", "layout"):
            about = w.get("about", "wording")
            out.append({"quote": quote, "kind": str(w["kind"]), "about": about, "tries": 0, "said": ""})
    return out[:MOST_WISHES]


def _remember(seat: Seat, home: Path) -> None:
    """Each kept on the seat, after the reply. Nothing here may change how the request ended. One the seat could not
    take now is asked again when the request is; the seat keeps one sentence once."""
    try:
        held = load(home / WISHES)
        waiting = [w for w in held.get("wishes", []) if not w["said"] and w["tries"] < WISH_TRIES]
        if not waiting:
            return
        after = json.loads((home / AFTER_CLAIM).read_text(encoding="utf-8"))
        who = ops.attorney_of(seat, email=parseaddr(str(after.get("requester") or ""))[1].lower())
        for w in waiting if who["ok"] else []:
            w["tries"] += 1
            keep(home / WISHES, held)
            about = {k: w[k] for k in ("quote", "kind", "about")}
            got = (
                ops.handover_prefer(seat, owed_id=home.name, signer=who["attorney"], **about)
                if who["attorney"]
                else {"ok": False, "error": "not_a_signer"}
            )
            w["said"] = "kept" if got["ok"] else "" if save.waits(got["error"]) else got["error"]
        keep(home / WISHES, held)
    except Exception:  # noqa: BLE001 - the reply has gone: a preference not kept must never look like a failed request
        return
