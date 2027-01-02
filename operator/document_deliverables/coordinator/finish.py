"""What the Coordinator asks of the seat, the money and the firm's ready-made runs (:class:`Route`), and the finish: the
work readied, saved once (save.py), replied to once (reply.py).

In this order: what was written since the Lead read is looked for, once; the documents are stripped and accepted; the
request is staged, saved, read back, looked over (reply.py) and replied to. An email after a receipt is the next one's."""

from __future__ import annotations

import contextlib
import json
import shutil
import time
from collections.abc import Callable
from email.utils import parseaddr
from functools import partial
from pathlib import Path
from typing import Any

from records_contract import changed_since, first_copy, left_out
from document_deliverables.matter_file.papers import hidden
from tasks.wording_rules_store import ABOUT_EMAILS, learned
from workspace_broker.knowledge_for import people_of, who_is

from document_deliverables.delivery import attach, reply, save
from document_deliverables.matter_file import files, strip
from document_deliverables.plumbing import OPS, PAUSED, STAGED, Row, Seat, firm, later  # fmt: skip
from document_deliverables.coordinator import ready_made, thread
from document_deliverables.seat import ops, reads, door as seat  # fmt: skip
from document_deliverables.coordinator.record import Record
from document_deliverables.delivery.save import Stop, asked

NEW_EMAIL, ANSWERED = "new_email_from_the_client", "finish_answered_since"  # back to the Lead: nothing is saved yet
SAID, FOR_SMD = "saves/refused.txt", "saves/refused-for-smd.txt"  # why the last try saved nothing: the Worker's, SMD's
HELD, FORMS = "finish_held_by_person", ("new_document", "revision", "answer")


def not_yet(code: str) -> bool:
    """A code asked again on: the seat out of reach, a send not seen or a reply not out yet, a person holding it."""
    return code.startswith(("seat_error_", "reply_")) or code == HELD or later(code)


def _told(do: Callable[[], object]) -> str:
    try:
        do()
    except Stop as why:
        return why.code
    return "ok"


class Route:
    TOOLS = """
You run from the checkout {repo}. The request is laid out in {home}/inputs/request/.
Your reach into the client's file, the conversation, the Document Library and the client's Standards is one command, document_deliverables.tool:
  cd {repo}/operator && {python} -m document_deliverables.tool <verb> {row}
Its verbs are thread, related, cases, matter, list, fetch, read, save, redact, look, library, left and ready, each explained at the top
of {repo}/operator/document_deliverables/tool.py. Start with `thread {row}`, the whole conversation as it is now. `library {row}` names
the Library's kinds, and `library {row} <kind> --for "<person>"` lays one out for the person who signs. `ready {row}`
names the ready-made runs there are, and where your page or a tool says `recipe` or `prepare` it means the run of that
name. When the request names the person who signs, give that name to `library` with `--for`, and say in the plan whose
papers the work takes. The work goes in {work}/, and so does every file you make on the way, never in /tmp.
Never convert a client's Word file yourself: `fetch` gives its words, or says why it was NOT READ.
Nobody resumes you. When a tool says to wait, wait and ask it again, or hand back."""
    true_now = staticmethod(reply.true_now)  # a person's own finish has no Worker to ask (hand_finish.py)

    def __init__(self, rec: Record, door: Seat) -> None:
        self.rec, self.seat = rec, door
        self.settings = firm.settings(rec.place.repo, rec.place.seat_app)

    @staticmethod
    def open_seat(rec: Record) -> Any:
        return seat.open_seat(rec.place.seat_app, rec.place.repo, rec.home)

    def _row(self) -> Row:
        row = thread.still_ours(self.seat, self.rec.home)
        if isinstance(row, Row):
            word, turn = row.raw.get("seat_paused"), row.raw.get("seat_turn_open") is True
            if word or turn:  # a word a newer seat holds with is a hold too, never an ending
                raise Stop(word if word in PAUSED else "seat_held" if word else "seat_turn_open")
            return row
        if row == "held_by_person":
            raise Stop(HELD)
        if later(row):
            raise Stop(f"seat_error_{row}")
        raise Stop(f"handover_row_{'not_the_workspaces' if row == 'not_here' else row}")

    def ours(self) -> str:
        return _told(self._row)

    def lay(self, step: str) -> str:
        """Before every Lead's step, never again for one whose run was started: a later email would pass for one read."""
        if (self.rec.state.get("run") or {}).get("step") == step:
            return "ok"
        try:
            row = self._row()
        except Stop as why:
            return why.code
        self.rec.save(tasks=[t["id"] for t in row.raw["tasks"]])  # the Lead's: no `thread` of another agent adds to it
        return "ok" if thread.lay(self.seat, self.rec.home, row, lambda _line: None) else "mailbox_unread"

    # -- the endings that send nothing ---------------------------------------------------------------------------------

    def quiet(self, answered_by: str = "") -> str:
        """``ok`` once the request is closed with no reply: it asks for nothing, or ``answered_by`` answered it."""
        if save.began(self.rec.home):
            return "filed_needs_reply"
        return _told(partial(reply.quiet, self.seat, self.rec.row, answered_by))

    # -- the finish ----------------------------------------------------------------------------------------------------

    def finish(self) -> str:
        """One try; the ending's code. Safe to ask again after any stop, a kill too."""
        home = self.rec.home
        try:
            record = save.load(home / save.SENT) or self._saved()
            if thread.held_by_person(home):  # taken since, or before a later try at the reply alone
                raise Stop(HELD)
            reply.deliver(home, self.seat, record)
        except Stop as why:
            thread.whole(home / SAID, why.say)
            thread.whole(home / FOR_SMD, why.smd or why.say)
            return why.code
        self._delivered()
        return "delivered"

    def sent_back(self, by: str = SAID) -> str:
        """What the last try told the Worker to fix; "" when it is SMD's. ``by`` FOR_SMD: whatever it said."""
        return thread.text_of(self.rec.home / by)

    def _saved(self) -> dict[str, Any]:
        """The reply's record, every file it names saved and read back."""
        home, owed = self.rec.home, self.rec.row
        row = self._row()
        if save.began(home) or (home / reply.SINCE).exists():
            plan = save.load(home / save.PLAN)
        else:
            self._nothing_new(row)
            plan = self._readied(row)
            ids = {"tasks": self.rec.state.get("tasks", [])} if "tasks" in row.supports else {}
            if (got := ops.handed_stage(self.seat, owed_id=owed, **ids)).get("error") == "new_task":
                raise Stop(NEW_EMAIL)  # one was put on the request since: the Lead has not read it
            asked(got)  # from here the seat puts nothing more on it and lets nobody set another matter
            if any(t["matter_id"] != was["matter_id"] for t, was in zip(self._row().raw["tasks"], row.raw["tasks"])):
                raise Stop("seat_error_matter_set_meanwhile")  # nothing is saved: the next try takes it as it is
            save.keep(home / save.PLAN, plan)
        done = save.save_all(home, self.seat, plan)
        record = {"owed_id": owed, "form": plan["form"], "files": done, "answer": [], "message": plan["message"]}
        record = self.true_now(self.rec, self.seat, row, plan["accepted"] | record)
        if (home / reply.SINCE).exists() and ops.handover_answered(self.seat, owed_id=owed).get("answered"):
            raise Stop("answered_during_the_last_look")
        save.as_they_are(self.seat, plan, done)  # always: the listing alone can take minutes
        return record

    def _nothing_new(self, row: Row) -> None:
        """No email, and no reply of ours, that the Lead has not read: one goes back to it. A reply it has read is no bar:
        the seat, which sends nothing in a thread answered since the claim, is told by moving the claim to now."""
        if not (read := thread.after(self.rec.home)):
            raise Stop("mailbox_unread")
        got = asked(ops.answer_thread(self.seat, request_ref=row.request_ref, since=read["read_to"]))
        if any(m.get("queued") is not True for m in got["messages"]):
            raise Stop(NEW_EMAIL)
        if got.get("sent") is None:
            raise Stop("mailbox_unread")
        known = {_id(m) for m in read.get("sent") or []}
        if any(_id(m) not in known for m in got["sent"]):
            raise Stop(ANSWERED)
        if asked(ops.handed_answered(self.seat, owed_id=row.owed_id))["answered"]:
            if not known:
                raise Stop(ANSWERED)
            asked(ops.handed_answered(self.seat, owed_id=row.owed_id, reclaim=True))

    def unfit(self) -> str:
        """What the save would refuse of the hand-back, before the Checker reads it; "" too where it cannot be told now."""
        try:
            self._readied(self._row(), look=True)
        except Exception as why:  # noqa: BLE001 - whatever stopped the look, the finish looks again
            return str(getattr(why, "say", ""))
        return ""

    def _readied(self, row: Row, look: bool = False) -> dict[str, Any]:
        """The plan of what is saved and said, its documents stripped, accepted and set aside; else, or in a ``look``, why not."""
        if "form" not in (result := self.rec.result()):
            raise Stop("result_unreadable")
        form, message, given = result["form"], str(result.get("message") or "").strip(), result.get("files") or []
        wrong, left = [] if message else ["the reply is empty."], str(result.get("left") or "").strip()
        wrong += [f"the reply {strip.SAY['ssn']}"] if strip.has_ssn(f"{message}\n{left}") else []
        if form not in FORMS or bool(given) == (form == "answer"):
            wrong.append(f"the form is one of {', '.join(FORMS)}: an answer has no files, and the others have some.")
        shutil.rmtree(held := self.rec.home / STAGED / ("look" if look else "filed"), ignore_errors=True)
        on = {t["id"]: t["matter_id"] or "" for t in row.raw["tasks"]}
        out = [self._file(n, f, held, on, wrong) for n, f in enumerate(given)]
        papers = attach.readied(self.rec.home, self.seat, row, result.get("attach"), wrong)
        wrong += left_out.asks(given, self.rec.home, self.rec.work) if look else []  # never what stops the save
        if wrong or look:
            raise Stop("not_ready_to_save", "\n".join(f"WRONG: not saved: {w}" for w in wrong))
        shown = [{k: f[k] for k in ("path", "name", "file_id", "base", "task")} for f in out]
        try:
            accepted = ready_made.accept(self.rec.home, row.raw, result, shown, self.settings)
        except ready_made.Refused as no:
            if not no.lines:
                raise Stop(f"seat_error_{no.name}_gave_no_judgment") from None  # a code the Coordinator asks again on
            said = "\n".join(no.lines)
            raise Stop(f"not_accepted_by_{no.name}", said if no.fix else "", smd=said) from None
        built = accepted.pop("built", [])  # the tasks whose files a ready-made run made, as its ``accept`` found them
        if far := [f["name"] for f in out if f["matter_id"] != row.matter_id and f["task"] not in built]:
            raise Stop("not_ready_to_save", f"WRONG: not saved: {', '.join(far)}: for a task on a matter your tools do "
                       "not read. Leave it out; step 17 of your page says how to tell what was not made.")  # fmt: skip
        accepted |= {k: v for k, v in (("attach", papers), ("left", {"tasks", "left"} & {*row.supports} and left)) if v}
        message = reply.with_acts(message, row, result.get("acts_done"))
        kept = {k: result.get(k) for k in ("acts_done", "rules")}  # as checked: no later step changes them
        return {"form": form, "message": message, "files": out, "accepted": accepted, **kept}

    def _file(self, n: int, f: dict[str, Any], held: Path, on: dict[str, str], wrong: list[str]) -> dict[str, Any]:
        """One document of the result, its bytes as they will be saved set aside in ``held``. Only from this request's
        own folders: one named from another request's would put that client's words on this matter."""
        path, fid = Path(str(f.get("path") or "")).resolve(), str(f.get("file_id") or "")
        if not path.is_file() or not any(path.is_relative_to(r.resolve()) for r in (self.rec.work, self.rec.home)):
            wrong.append(f"there is no document at {f.get('path')}.")
            return {}
        if path.is_relative_to((self.rec.home / files.CASE_FILES).resolve()):
            wrong.append(f"{path.name} is what `fetch` gave you: `fetch` it again, and change a copy of your own.")
        name = thread.fitted(str(f.get("name") or path.name).replace("/", "-"))
        base, first = files.fetched(self.rec.home, fid), first_copy.sha(self.rec.home, fid) if fid else ""
        if fid:
            if not base or not first:
                wrong.append(f"{path.name} is a new version of {fid}: `fetch` that file and make your changes in it.")
                return {}
            name = base.name.partition(" ")[2]
            if Path(name).suffix.lower() not in ("", path.suffix.lower()):
                wrong.append(f"{path.name} is not the kind of file {name} is, so it cannot be its new version.")
        elif Path(name).suffix.lower() != path.suffix.lower():
            name += path.suffix
        if not fid and not any(save.folder_key(f.get("folder_name"))):
            wrong.append(f"{name} names no folder: give its folder_name.")
        task = attach.task_of(on, f, name, wrong)
        saved = name if Path(name).suffix else path.name
        data, codes = strip.clean(saved, path.read_bytes(), not fid, on.get(task, ""))
        wrong += [f"{name} {strip.SAY[c]}" for c in codes] + hidden.unhidden(self.rec.home, path, data, fid)
        kept = held / f"{n + 1} {name}"
        save.keep(kept, data)
        at = {"path": str(kept), "name": name, "folder_name": str(f.get("folder_name") or ""), "file_id": fid}
        at |= {"task": task, "matter_id": on.get(task, "")}
        whose = {(c.get("name") or "", c.get("person") or "") for c in self.rec.chosen([f])}  # whom it teaches
        at |= {k: v for k, v in zip(("attorney", "person"), whose.pop(), strict=True) if v} if len(whose) == 1 else {}
        return at | {"base": str(base or ""), "base_sha256": first, "sha256": files._sha(kept), "bytes": len(data)}

    def _delivered(self) -> None:
        """What the request taught is given; then it is marked as delivered, for the daily sweep and the Coordinator."""
        home = self.rec.home
        with changed_since.told_if_it_breaks(home):  # no trouble with a lesson changes how the request ended
            self._teach()  # first: it reads what was changed in our papers
        shutil.rmtree(home / "inputs", ignore_errors=True)
        thread.whole(home / ".DELIVERED", time.strftime("%Y-%m-%d") + "\n")
        thread.whole(home / "delivered.json", json.dumps({"owed_id": self.rec.row, "at": time.time(), "from": "eight"}))

    def _teach(self) -> None:
        """What the client's emails and changes taught, each given to the seat to judge (rule_record_stated.py), after the
        reply: nobody is written to about it. One not settled is asked for once more, then SMD's (result_preferences.py)."""
        done = dict(self.rec.state.get("rules") or {})
        for n, r in changed_since.given(reply.as_checked(self.rec, "rules") or []) * 2:
            if done.setdefault(str(n), False):
                continue
            with contextlib.suppress(Exception):  # one that is not as asked for, or got no answer, stops no other
                if (r := changed_since.taught(self.rec.home, self.rec.row, r)) is False:
                    done[str(n)] = True  # nothing shows it: no lesson, and nobody's to look at
                    continue
                named = {k: r[k] for a in OPS["handover_rule"].args.split()[1:] if (k := a.rstrip("?")) in r or k == a}
                got = ops.handed_rule(self.seat, owed_id=self.rec.row, **named | {"after_reply": True})
                done[str(n)] = got["ok"] and any((got["accepted"], got.get("to_smd"), got.get("technical"), learned(r)))
                done[str(n)] |= got.get("error") == "usage" and (learned(r) or self._older(r))  # no such command
            self.rec.save(rules=done)
        changed_since.not_kept(self.rec.home, [int(n) for n, settled in done.items() if not settled])

    def _older(self, r: dict[str, Any]) -> bool:
        """Whether a seat not restarted since this release took the rule: one stated, by its writer, for a kind. SMD has
        what it cannot say; a learned one is dropped, as by that release. Goes when none is left (alignment.md)."""
        people = people_of(asked(ops.firm_files(self.seat, names=[reads.ROSTER]))["files"][reads.ROSTER])
        name, _all = who_is(parseaddr(thread.after(self.rec.home)["requester"])[1], people or {})
        about, kinds = ("emails", ["emails"]) if r["about"] == ABOUT_EMAILS else (r["about"], r["kinds"])
        if {*r} & {"reader", "matter"} or r.get("whose", "sender") not in ("sender", "everyone", name):
            return False
        ask = partial(ops.handed_prefer, self.seat, owed_id=self.rec.row, quote=r["proof"], signer=name, about=about)
        kept = [ask(kind=k).get("accepted") is True for k in kinds]  # one for everyone, as its writer's alone
        return bool(kept) and all(kept) and (about == "emails" or r.get("whose") != "everyone")


def _id(m: dict[str, Any]) -> str:
    return str(m.get("graph_message_id") or m.get("internet_message_id") or "")
