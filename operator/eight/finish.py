"""What the Coordinator asks of the seat, the money and the firm's ready-made runs (:class:`Route`), and the finish: the
work readied, saved once (save.py), replied to once (reply.py).

One try goes in this order: what the client or we wrote since the Lead read is looked for, once; the documents are
stripped and accepted; the request is staged; then saved, read back and replied to. From the first receipt on, nothing
goes back: an email that comes then is the next request's."""

from __future__ import annotations

import json
import shutil
import time
from email.utils import parseaddr
from pathlib import Path
from typing import Any

from jobs.attorneys import roster
from records_contract import first_copy

from eight import attach, drafts, reply, save, strip
from eight.plumbing import CUT_OFF, LATER, NOTHING_SENT, STAGED, UNREACHABLE, Row, Seat
from eight.plumbing import cost, files, library, ops, ready_made, seat, thread
from eight.record import Record
from eight.save import Stop, asked

NEW_EMAIL, ANSWERED = "new_email_from_the_client", "finish_answered_since"  # back to the Lead: nothing is saved yet
HELD = "finish_held_by_person"
SAID, FOR_SMD = "saves/refused.txt", "saves/refused-for-smd.txt"  # why the last try saved nothing: the Worker's, SMD's
FORMS = ("new_document", "revision", "answer")


def not_yet(code: str) -> bool:
    """A code the Coordinator asks again on: the seat out of reach, a send not seen yet, the reply not out yet, or a
    person holding the request. Nothing is done twice for it."""
    return code.startswith(("seat_error_", "reply_")) or code == HELD or _later(code)


def _later(code: str) -> bool:
    return code in NOTHING_SENT or code.partition(":")[0] in UNREACHABLE | CUT_OFF | LATER


class Route:
    TOOLS = """
You run from the checkout {repo}. The request is laid out in {home}/inputs/request/.
Your reach into the client's file, the conversation, the Document Library and the User Profile is one command, eight.tool:
  cd {repo}/operator && runners/jobs/.venv/bin/python -m eight.tool <verb> {row}
Its verbs are thread, new, related, cases, matter, list, fetch, read, save, library and ready, each explained at the top
of {repo}/operator/eight/tool.py. Start with `thread {row}`, the whole conversation as it is now. `library {row}` names
the Library's kinds, and `library {row} <kind> --for "<person>"` lays one out for the person who signs. `ready {row}`
names the ready-made runs there are, and where your page or a tool says `recipe` or `prepare` it means the run of that
name. When the request names the person who signs, give that name to `library` with `--for`, and say in the plan whose
papers the work takes. The work goes in {work}/.
Nobody resumes you. When a tool says to wait, wait and ask it again, or hand back."""

    def __init__(self, rec: Record, door: Seat) -> None:
        self.rec, self.seat = rec, door
        self.settings = cost.settings(rec.place.repo, rec.place.seat_app)

    @staticmethod
    def open_seat(rec: Record) -> Any:
        return seat.open_seat(rec.place.seat_app, rec.place.repo, rec.home)

    @staticmethod
    def agent_settings(repo: Path) -> Path:
        return repo / "operator" / "eight" / "settings.json"

    def _row(self) -> Row:
        row = thread.still_ours(self.seat, self.rec.home)
        if isinstance(row, Row):
            if row.raw.get("seat_turn_open") is True:
                raise Stop("seat_turn_open")
            return row
        if row == "held_by_person":
            raise Stop(HELD)
        if _later(row):
            raise Stop(f"seat_error_{row}")
        raise Stop(f"handover_row_{'not_the_workspaces' if row == 'not_here' else row}")

    def ours(self) -> str:
        try:
            self._row()
        except Stop as why:
            return why.code
        return "ok"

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

    def busy(self) -> bool:
        return ready_made.awaited(self.rec.home, self.settings)

    def reserve(self, least: float) -> tuple[Path, float] | None:
        return cost.reserve(self.rec.home, "eight", 0.5, least=least)

    # -- the endings that send nothing ---------------------------------------------------------------------------------

    def quiet(self, answered_by: str = "") -> str:
        """``ok`` once the request is closed with no reply: it asks for nothing, or ``answered_by`` answered it."""
        try:
            if save.began(self.rec.home):
                raise Stop("filed_needs_reply")
            reply.quiet(self.seat, self.rec.row, answered_by)
        except Stop as why:
            return why.code
        return "ok"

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
        said = self.rec.home / by
        return said.read_text(encoding="utf-8") if said.is_file() else ""

    def nothing_made(self) -> bool:
        """The Worker's own word that it could not make the document: a hand-back with no files that is no answer."""
        try:
            result = json.loads((self.rec.work / "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return isinstance(result, dict) and result.get("form") != "answer" and not result.get("files")

    def _saved(self) -> dict[str, Any]:
        """The reply's record, every file it names saved and read back."""
        home, owed = self.rec.home, self.rec.row
        row = self._row()
        if save.began(home):
            plan = save.load(home / save.PLAN)
        else:
            self._nothing_new(row)
            plan = self._readied(row)
            ids = self.rec.state.get("tasks", []) if "tasks" in row.supports else []
            if (got := ops.handover_stage(self.seat, owed_id=owed, tasks=ids)).get("error") == "new_task":
                raise Stop(NEW_EMAIL)  # one was put on the request since: the Lead has not read it
            asked(got)  # from here the seat puts nothing more on it and lets nobody set another matter
            if any(t["matter_id"] != was["matter_id"] for t, was in zip(self._row().raw["tasks"], row.raw["tasks"])):
                raise Stop("seat_error_matter_set_meanwhile")  # nothing is saved: the next try takes it as it is
            save.keep(home / save.PLAN, plan)
        done = save.save_all(home, self.seat, plan)
        return {**plan["accepted"], "owed_id": owed, "form": plan["form"], "files": done, "answer": [],
                "message": plan["message"]}  # fmt: skip

    def _nothing_new(self, row: Row) -> None:
        """No email, and no reply of ours, that the Lead has not read. A reply it has read is no bar to this one: the
        seat, which sends nothing in a thread answered since the claim, is told by moving the claim to now. One the
        Lead was never shown, Sent Items unread as its step began, goes back to it."""
        if not (read := thread._after(self.rec.home)):
            raise Stop("mailbox_unread")
        got = asked(ops.answer_thread(self.seat, request_ref=row.request_ref, since=read["read_to"]))
        if any(m.get("queued") is not True for m in got["messages"]):
            raise Stop(NEW_EMAIL)
        if got.get("sent") is None:
            raise Stop("mailbox_unread")
        known = {_id(m) for m in read.get("sent") or []}
        if any(_id(m) not in known for m in got["sent"]):
            raise Stop(ANSWERED)
        if asked(ops.handover_answered(self.seat, owed_id=row.owed_id))["answered"]:
            if not known:
                raise Stop(ANSWERED)
            asked(ops.handover_answered(self.seat, owed_id=row.owed_id, reclaim=True))

    def _readied(self, row: Row) -> dict[str, Any]:
        """The plan of what is saved and said, its documents stripped, accepted and set aside; else what is wrong."""
        try:
            result = json.loads((self.rec.work / "result.json").read_text(encoding="utf-8"))
            form, message, given = result["form"], str(result.get("message") or "").strip(), result.get("files") or []
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise Stop("result_unreadable") from None
        wrong, left = [] if message else ["the reply is empty."], str(result.get("left") or "").strip()
        wrong += [f"the reply {strip.SAY['ssn']}"] if strip.has_ssn(f"{message}\n{left}") else []
        if form not in FORMS or bool(given) == (form == "answer"):
            wrong.append(f"the form is one of {', '.join(FORMS)}: an answer has no files, and the others have some.")
        held = self.rec.home / STAGED / "filed"
        shutil.rmtree(held, ignore_errors=True)
        on = {t["id"]: t["matter_id"] or "" for t in row.raw["tasks"]}
        out = [self._file(n, f, held, on, wrong) for n, f in enumerate(given)]
        papers = attach.readied(self.rec.home, self.seat, row, result.get("attach"), wrong)
        if wrong:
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
        accepted |= {k: v for k, v in (("attach", papers), ("left", "tasks" in row.supports and left)) if v}
        return {"form": form, "message": message, "files": out, "accepted": accepted}

    def _file(self, n: int, f: dict[str, Any], held: Path, on: dict[str, str], wrong: list[str]) -> dict[str, Any]:
        """One document of the result, its bytes as they will be saved set aside in ``held``. Only from this request's
        own folders: one named from another request's would put that client's words on this matter."""
        path, fid = Path(str(f.get("path") or "")).resolve(), str(f.get("file_id") or "")
        roots = (self.rec.work.resolve(), self.rec.home.resolve())
        if not path.is_file() or not any(path.is_relative_to(r) for r in roots):
            wrong.append(f"there is no document at {f.get('path')}.")
            return {}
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
        if not fid and not any(save._key(f.get("folder_name"))):
            wrong.append(f"{name} names no folder: give its folder_name.")
        if not fid and (of := drafts.revises(self.rec.home, name)):
            wrong.append(f"{name} is a later draft of {of[1]}, which is on the matter: `fetch` {of[0]}, put this work in "
                         "that copy, and hand it back with that file_id, as a revision.")  # fmt: skip
        data, codes = strip.clean(name if Path(name).suffix else path.name, path.read_bytes())
        wrong += [f"{name} {strip.SAY[c]}" for c in codes]
        kept = held / f"{n + 1} {name}"
        save.keep(kept, data)
        task = attach.task_of(on, f, name, wrong)
        at = {"path": str(kept), "name": name, "folder_name": str(f.get("folder_name") or ""), "file_id": fid}
        at |= {"task": task, "matter_id": on.get(task, "")}
        return at | {"base": str(base or ""), "base_sha256": first, "sha256": files._sha(kept), "bytes": len(data)}

    def _delivered(self) -> None:
        """Marked as delivered, for the daily sweep and the Coordinator; then what the client's emails taught us."""
        home = self.rec.home
        shutil.rmtree(home / "inputs", ignore_errors=True)
        thread.whole(home / ".DELIVERED", time.strftime("%Y-%m-%d") + "\n")
        thread.whole(home / "delivered.json", json.dumps({"owed_id": self.rec.row, "at": time.time(), "from": "eight"}))
        try:
            self._preferences()
        except Exception as exc:  # noqa: BLE001 - the request is done: nothing learned from it may undo that
            print(f"preferences not kept: {type(exc).__name__}")

    def _preferences(self) -> None:
        """The signer's own lasting sentences, given to the seat, which checks that each is theirs. Five at most."""
        listed = json.loads((self.rec.work / "result.json").read_text(encoding="utf-8")).get("preferences") or []
        if not listed:
            return
        asker = thread._after(self.rec.home)["requester"]
        text = asked(ops.firm_files(self.seat, names=[library.ROSTER]))["files"][library.ROSTER]
        who = roster.parse(text or "").by_email(parseaddr(asker)[1])
        for p in listed[:5] if who else []:
            said = {"quote": " ".join(p["quote"].split()), "kind": p["kind"], "about": p.get("about") or "wording"}
            if 20 <= len(said["quote"]) <= 300:
                ops.handover_prefer(self.seat, owed_id=self.rec.row, signer=who.name, **said)


def _id(m: dict[str, Any]) -> str:
    return str(m.get("graph_message_id") or m.get("internet_message_id") or "")
