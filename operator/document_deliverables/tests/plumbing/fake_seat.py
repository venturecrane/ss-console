"""A fake seat: an invented firm in memory, behind the plumbing's one door (``Seat.call``), that records every call.

It keeps the guarantees the real seat keeps: one reply and one close a row; a delivery only of files that are there at
their sha256; no matter set once staged; a version only on the file as it was read. And, on purpose, NOT the one it does
not: a file or a folder asked for twice is there twice. ``late_versions``, ``late_files`` and ``late_folders`` are the
client's system being slow to show what it took: how many looks still miss it.

Break it with :meth:`FakeSeat.fail`; run a function through a kill at every call with :func:`killed_everywhere`.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest import mock

from document_deliverables.plumbing import OPS
from tasks import handover_attach
from tasks.records import send_files
from workspace_broker import handover, handover_settle, handover_tasks
from workspace_broker import knowledge_for as knowledge

QUIET_FORMS = frozenset({"already_answered", "nothing_asked"})
FORMS = frozenset({"new_document", "revision", "answer"}) | QUIET_FORMS

ROW, MATTER, FOLDER = "01HZZZZZZZZZZZZZZZZZZZZZZ1", "matter-1", "folder-1"
REQUESTER, SIGNER = "robin@example.test", "Avery Quill"
ROSTER = "attorneys/attorneys.json"  # its name in firm_files
WORDING, LAYOUT = (f"specs/{part[2]}" for part in knowledge.PARTS)
CLAIMED = "2026-01-05T10:00:00.000Z"
NOTE_BYTES = 4000
#: The seat's settings, as much as the limit's reader needs: ``{exposure}`` is the persona's own.
SETTINGS = """customer_id: example-seat
personas:
  - slug: rowan
    status: active
    entitlements:
      exposure: {exposure}
"""
ALLOWS = "{internal_write: autonomous}"
BEFORE, HALF, AFTER = "before", "half", "after"


class Killed(BaseException):
    """The workspace process died here. Not an Exception, so no handler in the code under test can swallow it."""


class NotInTheContract(BaseException):
    """A call no seat takes: an op or an argument misspelled, renamed or left out. Not an Exception, for the same
    reason: code that catches everything would turn it into "the seat could not be reached" and its test would pass."""


@dataclass
class Fault:
    """One planned failure. ``error`` None is the workspace's own death; a code is what the call answers instead."""

    when: str
    error: str | None
    op: str = ""  # "" is any
    at: int = -1  # the index of the call it strikes, -1 for the next ones
    times: int = 1
    struck: int = 0

    def strikes(self, op: str, index: int) -> bool:
        return self.struck < self.times and self.op in ("", op) and self.at in (-1, index)


@dataclass
class Call:
    """One call as it was asked. ``landed``: it took effect, whatever was answered. ``effect`` says what it did."""

    op: str
    args: dict[str, Any]
    landed: bool = False
    answer: dict[str, Any] | None = None  # None: the caller never heard
    effect: dict[str, Any] = field(default_factory=dict)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def folded(name: str | None) -> str | None:
    """An attorney's name as the library files it."""
    return " ".join(name.split()).casefold() if name else None


def no(code: str) -> dict[str, Any]:
    return {"ok": False, "error": code}


#: What the seat passes on of a delivery record, with the one lane's block.
RECORD = ("owed_id", "form", "files", "answer", "message", "answered_by", "attach", "left")


def _block_name() -> str:
    """The name of the one block the seat takes beside those: its own argument for it."""
    from workspace_broker import handover_return

    takes = set(inspect.signature(handover_return.deliver).parameters)
    (name,) = takes - {*RECORD, "db_path", "append", "ops"}
    return name


def _proven(f: Any) -> bool:
    """Whether a file in a record says enough for the seat to take it: its id, its size and its whole sha256."""
    size = f.get("bytes") if isinstance(f, dict) else None
    whole = isinstance(size, int) and not isinstance(size, bool) and size > 0
    return whole and bool(str(f.get("file_id") or "").strip() and re.match(r"^[0-9a-f]{64}$", str(f.get("sha256"))))


class FakeSeat:
    """See the module. The firm is plain attributes, so a test changes what it needs directly."""

    def __init__(self) -> None:
        self.calls: list[Call] = []
        self.faults: list[Fault] = []
        self.replies: list[dict[str, Any]] = []
        self.deliveries: dict[str, dict[str, Any]] = {}
        # What the next replies answer in place of "sent" (nothing goes out). "refused" and "not_owed" are for good.
        self.reply_outcomes: list[str] = []
        self.unsendable: dict[str, str] = {}  # row -> why its reply will never go
        self._sent_at_close: dict[str, int] = {}
        self.taught: list[dict[str, Any]] = []  # each rule given, as given
        self.preferred: list[dict[str, Any]] = []  # each given as a seat one release behind takes it
        self.takes_usage, self.usage = True, dict[str, dict[str, Any]]()  # False: a seat not updated yet
        self.supports = [*handover_settle.SUPPORTS]  # without "attach": a person who may not be sent papers
        self.shows_tasks = True  # False: a seat not updated yet, whose stage takes the row alone
        self.cannot_go: dict[str, str] = {}  # file id -> why the seat will not send it
        self.late_versions = self.late_files = self.late_folders = 0
        self._unlisted: dict[str, int] = {}  # a new file's or folder's id -> the listings it is still missing from
        self.quiet_refusal = ""  # the code a quiet ending is refused with
        self._made = 0
        self._call: Call | None = None
        self._fault: Fault | None = None
        self.matters: dict[str, dict[str, Any]] = {}
        self.add_matter(MATTER, "1001", "Invented One")
        self.rows: dict[str, dict[str, Any]] = {}
        self.add_row(ROW, matter_id=MATTER)
        self.mail: dict[str, list[dict[str, Any]]] = {"conv-1": [self.message("m-1", "Please do the work.", CLAIMED)]}
        self.sent: list[dict[str, Any]] | None = []  # None: Sent Items could not be read
        self.attachments: dict[tuple[str, str], tuple[str, bytes]] = {}
        self.readings: dict[str, dict[int, str]] = {}  # sha256 -> page -> its words
        # {kind, role: base|examples, name, data, attorney: name or None, set_type?, accepted_at?}; None: unreadable
        self.library: list[dict[str, Any]] | None = []
        people = [{"name": SIGNER, "emails": [REQUESTER]}]
        self.firm_files = {ROSTER: json.dumps({"schema_version": 1, "attorneys": people})}
        self.listed_late: dict[str, dict[str, Any]] = {}  # file id -> what its row in the matter's list still shows
        self.notes: dict[str, str | None] = {}  # None: there, and not one root would take
        self.responsible = SIGNER
        self.ways: dict[str, list[list[str | None]]] = {}  # address -> source, recorded_at, preference, how_to_apply
        self.notes_unread = ""  # why the notes cannot be read
        self.writes_to = list[str]()  # everyone a scheduled run writes to, in the seat's own settings

    # -- the firm ------------------------------------------------------------------------------------------------

    def _id(self, what: str) -> str:
        self._made += 1
        return f"{what}-new-{self._made}"

    def add_matter(self, matter_id: str, number: str, title: str) -> None:
        folders = {FOLDER: {"name": "Work", "parent": ""}}
        about = {"id": matter_id, "number": number, "title": title, "caption": title, "status": "Open"}
        self.matters[matter_id] = {"about": about, "folders": folders, "files": {}}

    def add_file(self, name: str, data: bytes | None, matter_id: str = MATTER, folder: str = FOLDER) -> str:
        """A file on the matter; its id. ``data`` None: begun, and no bytes there yet."""
        fid = self._id("file")
        kept = {"id": fid, "name": name, "folder": folder, "data": data, "version": 1, "old": None, "late": 0}
        self.matters[matter_id]["files"][fid] = kept
        return fid

    def add_row(self, owed_id: str, matter_id: str = "", conversation: str = "conv-1") -> None:
        number = self.matters[matter_id]["about"]["number"] if matter_id else ""
        self.rows[owed_id] = {
            **{"id": owed_id, "kind": "job_request", "reason": "request", "refusal_code": "", "document_class": ""},
            **{"request_ref": f"<{owed_id}@example.test>", "request_graph_id": "m-1", "conversation_id": conversation},
            **{"matter_id": matter_id, "matter_number": number, "claimed_at": "", "seat_turn_open": False},
            **{"inferred_matter_id": "", "inferred_matter_number": "", "envelope": {}, "delivered": []},
            **{"deadline_at": "2026-01-05T22:00:00.000Z", "staged_at": "", "closed": False, "taker": "workspace"},
        }

    @staticmethod
    def message(mid: str, text: str, at: str, sender: str = REQUESTER, **more: Any) -> dict[str, Any]:
        head = {"graph_message_id": mid, "internet_message_id": f"<{mid}@example.test>", "sender": sender}
        return {**head, "received_at": at, "ours": False, "subject": "Work", "text": text, "attachments": [], **more}

    def files(self, matter_id: str = MATTER) -> list[dict[str, Any]]:
        """The matter's files as they are: id, name, folder, sha256 (None while no bytes are there)."""
        return [
            {**{k: f[k] for k in ("id", "name", "folder", "version")}, "sha256": sha(f["data"]) if f["data"] else None}
            for f in self.matters[matter_id]["files"].values()
        ]

    # -- the door ------------------------------------------------------------------------------------------------

    def call(self, op: str, **args: Any) -> dict[str, Any]:
        self._known(op, args)
        fault = next((f for f in self.faults if f.strikes(op, len(self.calls))), None)
        self._call, self._fault = Call(op, args), fault
        self.calls.append(self._call)
        if fault is not None and fault.when == BEFORE:
            return self._struck(fault)
        got = getattr(self, f"_op_{op}")(**args)
        if fault is not None and fault.when in (HALF, AFTER):  # HALF of a call with no half is the whole of it
            return self._struck(fault)
        self._call.answer = got
        return got

    @staticmethod
    def _known(op: str, args: dict[str, Any]) -> None:
        if op not in OPS:
            raise NotInTheContract(f"no seat call is named {op!r}")
        takes = OPS[op].args.split()
        extra = set(args) - {a.rstrip("?") for a in takes}
        missing = {a for a in takes if not a.endswith("?")} - set(args)
        if extra or missing:
            raise NotInTheContract(f"{op}: does not take {sorted(extra)}, was not given {sorted(missing)}")

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        """The same door as today's code asks it, so one fake can take both finishes in a comparison."""
        return self.call(op, **args)

    def _struck(self, fault: Fault) -> dict[str, Any]:
        fault.struck += 1
        if fault.error is None:
            raise Killed(f"{fault.when} {len(self.calls) - 1} {self.calls[-1].op}")
        return no(fault.error)

    def _halfway(self) -> bool:
        """Whether this call stops between its two halves (a row closed, not replied to; a file named, with no bytes)."""
        return self._fault is not None and self._fault.when == HALF

    def fail(self, when: str = BEFORE, error: str | None = None, op: str = "", at: int = -1, times: int = 1) -> Fault:
        """Plan one: ``fail(AFTER, "connection_reset_error", "handover_matter")`` is a lost answer; ``fail()`` a death."""
        self.faults.append(Fault(when, error, op, at, times))
        return self.faults[-1]

    def unreachable(self, calls: int) -> Fault:
        return self.fail(BEFORE, "seat_unreachable", times=calls)

    def restarting(self, calls: int) -> Fault:
        return self.fail(BEFORE, "seat_draining", times=calls)

    def _did(self, **effect: Any) -> None:
        assert self._call is not None
        self._call.landed, self._call.effect = True, effect

    def writes(self, landed: bool = False) -> list[dict[str, Any]]:
        """The calls that change something, in order: ``op``, ``landed`` and what was asked. ``landed``: only the ones
        that took effect, each with what it did."""
        out = []
        for c in self.calls:
            if OPS[c.op].read or (c.op == "handover_answered" and not c.args.get("reclaim")):
                continue
            if c.landed or not landed:
                out.append({"op": c.op, "landed": c.landed, **c.args, **(c.effect if landed else {})})
        return out

    def repeated(self) -> list[str]:
        """What took effect twice and must not: a file, a folder or a version at the same bytes, a row replied to. Told
        by what happened, whatever the caller was answered."""
        did = [str(r["owed_id"]) for r in self.replies]
        did += [str(c.effect["once"]) for c in self.calls if "once" in c.effect]
        return sorted({d for d in did if did.count(d) > 1})

    # -- the request ---------------------------------------------------------------------------------------------

    def _open(self, owed_id: str) -> dict[str, Any] | str:
        """The open row, or why there is none."""
        row = self.rows.get(owed_id)
        if row is None:
            return "no_such_row"
        if row["closed"]:
            return "already_delivered"
        return row if row["taker"] == "workspace" else "not_the_workspaces"

    def _op_handover_row(self, owed_id: str) -> dict[str, Any]:
        row = self._open(owed_id)
        if isinstance(row, str):
            return no(row)
        row["claimed_at"] = row["claimed_at"] or CLAIMED
        shown = {k: v for k, v in row.items() if k not in ("closed", "taker", "staged_at")}
        shown |= {"tasks": self._tasks(row)} if self.shows_tasks else {}
        return {"ok": True, "row": json.loads(json.dumps(shown)), "supports": [*self.supports]}

    @staticmethod
    def _tasks(row: dict[str, Any]) -> list[dict[str, Any]]:
        """The seat's own reader over the row's envelope, its first task on the row's matter where it names none."""
        first, *rest = handover.tasks_of(row["envelope"])
        return [{**first, "matter_id": first["matter_id"] or row["matter_id"] or None}, *rest]

    def ask(self, owed_id: str, task: str, matter_id: str = "", lane: str = "", **envelope: Any) -> None:
        """One more thing asked for on the row, as a task of its own. The task the agents read is the first with no
        accepted envelope, the kind the agents make; when every task has one, it is the first. It is kept ahead of the
        rest, and the row is on its matter."""
        row = self.rows[owed_id]
        new = {"id": task, "lane": lane, "matter_id": matter_id or None, "envelope": envelope}
        held = row["envelope"].get("tasks") or []
        if handover_tasks.read([*held, new]) is new:
            row["matter_id"], held = matter_id, [new, *held]
        else:
            held = [*held, new]
        row["envelope"]["tasks"] = held

    def _op_handover_mail(self, owed_id: str) -> dict[str, Any]:
        row = self._open(owed_id)
        if isinstance(row, str):
            return no(row)
        until = row["claimed_at"] or CLAIMED
        thread = [m for m in self.mail.get(row["conversation_id"], []) if m["received_at"] <= until]
        asked = [m for m in thread if m["graph_message_id"] == row["request_graph_id"]]
        return {"ok": True, "request": asked[0], "thread": thread} if asked else no("request_not_found")

    def _op_answer_thread(self, request_ref: str, since: str) -> dict[str, Any]:
        row = next((r for r in self.rows.values() if r["request_ref"] == request_ref), None)
        if row is None:
            return no("request_not_found")
        later = [m for m in self.mail.get(row["conversation_id"], []) if m["received_at"] > since and not m["ours"]]
        got = {"ok": True, "requester": REQUESTER, "messages": [{**m, "queued": m.get("queued", False)} for m in later]}
        return got if self.sent is None else {**got, "sent": [m for m in self.sent if m["received_at"] > since]}

    def _op_answer_file(self, graph_message_id: str, attachment_id: str, dest: str) -> dict[str, Any]:
        found = self.attachments.get((graph_message_id, attachment_id))
        if found is None:
            return no("not_a_file")
        Path(dest).write_bytes(found[1])
        return {"ok": True, "name": found[0], "sha256": sha(found[1]), "bytes": len(found[1])}

    def _op_handover_answered(self, owed_id: str, reclaim: bool = False) -> dict[str, Any]:
        row = self._open(owed_id)
        if isinstance(row, str):
            return no(row)
        if reclaim:
            row["claimed_at"] = f"2026-01-05T11:00:00.{len(self.calls):03d}Z"
            self._did(claimed_at=row["claimed_at"])
            return {"ok": True, "claimed_at": row["claimed_at"]}
        if self.sent is None:
            return no("mailbox_unread")
        return {"ok": True, "answered": any(m["received_at"] > row["claimed_at"] for m in self.sent)}

    def _op_handover_matter(self, owed_id: str, number: str, id: str) -> dict[str, Any]:
        row = self._open(owed_id)
        if isinstance(row, str):
            return no(row)
        found = next((m for m, held in self.matters.items() if held["about"]["number"] == number), "")
        if row["staged_at"] or found != id:
            return no("staged" if row["staged_at"] else "matter_mismatch" if found else "matter_not_found")
        row["matter_id"], row["matter_number"] = id, number
        for t in row["envelope"].get("tasks") or []:
            if t.get("matter_number", number) == number:
                t["matter_id"] = t["matter_id"] or id
        self._did(matter_id=id)
        return {"ok": True, "set": True, "matter_id": id}

    def _op_handover_stage(self, owed_id: str, tasks: list[str] | None = None) -> dict[str, Any]:
        row = self._open(owed_id)
        if isinstance(row, str):
            return no(row)
        assert self.shows_tasks or not tasks, "an older seat takes no task ids here"
        first = not row["staged_at"]
        if first and {t["id"] for t in row["envelope"].get("tasks") or []} - set(tasks or []):
            return no("new_task")
        if first:
            row["staged_at"], row["deadline_at"] = "2026-01-05T12:00:00.000Z", "2026-01-08T12:00:00.000Z"
            self._did(staged=True)
        return {"ok": True, "staged": first, "staged_at": row["staged_at"], "deadline_at": row["deadline_at"]}

    # -- the client's system, read -------------------------------------------------------------------------------

    def _op_cases(self, words: str) -> dict[str, Any]:
        if not words.strip() or len(words) > 120:
            return no("bad_words")
        want = words.casefold()
        found = [m["about"] for m in self.matters.values()]
        return {
            "ok": True,
            "more": False,
            "matters": [a for a in found if want in f"{a['number']} {a['title']}".lower()],
        }

    def _path(self, matter_id: str, folder: str) -> str:
        """A folder's whole path from the top, a slash before each name."""
        f = self.matters[matter_id]["folders"][folder]
        return (self._path(matter_id, f["parent"]) if f["parent"] else "") + "/" + f["name"]

    def _seen(self, what: str) -> bool:
        """Whether this listing shows it: one just made can be missing from the next few."""
        late = self._unlisted.get(what, 0)
        self._unlisted[what] = max(late - 1, 0)
        return not late

    def _op_matter_folders(self, matter_id: str) -> dict[str, Any]:
        held = self.matters[matter_id]
        folders = [{"id": i, "name": f["name"], "parentId": f["parent"] or None, "path": self._path(matter_id, i)}
                   for i, f in held["folders"].items() if self._seen(i)]  # fmt: skip
        files = [{"folderId": f["folder"], "created": CLAIMED} for f in held["files"].values()]
        return {"ok": True, "folders": folders, "files": files}

    def _op_matter_listing(self, matter_id: str, within: float = 0) -> dict[str, Any]:
        """Never one begun and not sent, which has no bytes."""
        held = [f for f in self.matters[matter_id]["files"].values() if f["data"] is not None]
        held = [f for f in held if self._seen(f["id"])]
        named = [(f, Path(f["name"])) for f in held]
        return {"ok": True, "files": [{"id": f["id"], "name": n.stem, "ext": n.suffix, "size": len(f["data"]),
                                       "folderId": f["folder"], "folder": self._path(matter_id, f["folder"]).strip("/"),
                                       "created": f.get("created", CLAIMED), "updated": f.get("modified", CLAIMED),
                                       "modified": f.get("modified", CLAIMED),
                                       **self.listed_late.get(f["id"], {})} for f, n in named]}  # fmt: skip

    def _shown(self, matter_id: str, file_id: str) -> bytes | None:
        """The bytes a read of the file gives now: the old ones while a new version is late to appear."""
        f = self.matters[matter_id]["files"].get(file_id) or {"data": None, "late": 0}
        if f["late"] > 0:
            f["late"] -= 1
            return f["old"]
        return f["data"]

    def _op_read_sha(self, matter_id: str, file_id: str) -> dict[str, Any]:
        if (data := self._shown(matter_id, file_id)) is None:
            return no("not_readable")
        return {"ok": True, "sha256": sha(data), **self._where(matter_id, file_id)}

    def _where(self, matter_id: str, file_id: str) -> dict[str, str]:
        f = self.matters[matter_id]["files"][file_id]
        return {"version": f"v{f['version']}", "folder_id": f["folder"], "name": f["name"]}

    def _op_pull_files(self, matter_id: str, files: dict[str, str], dest: str, partial: bool = False) -> dict[str, Any]:
        if len({n.casefold() for n in files.values()}) != len(files):
            return no("ambiguous_delivery")
        got = {fid: self._shown(matter_id, fid) for fid in files}
        failed = {fid: "not_held" for fid, data in got.items() if data is None}
        if failed and not partial:
            return {**no("delivered_file_missing"), "failed": failed}
        came = {fid: data for fid, data in got.items() if data is not None}
        for fid, data in came.items():
            (Path(dest) / files[fid]).write_bytes(data)
        hashes = {fid: sha(data) for fid, data in came.items()}
        return {"ok": True, "sha256": hashes, "created": dict.fromkeys(came, CLAIMED), "failed": failed}

    def _op_page_readings(self, sha256: str, pages: list[int]) -> dict[str, Any]:
        if len(pages) > 400:
            return no("bad_query")
        return {"ok": True, "pages": {str(n): self.readings.get(sha256, {}).get(n) for n in pages}}

    # -- the library and the rules -------------------------------------------------------------------------------

    def _op_library(self, kind: str, dest: str) -> dict[str, Any]:
        if self.library is None:
            return no("library_unreadable")
        files = []
        for i, e in enumerate(self.library):
            if not kind or e["kind"] != kind:
                continue
            (Path(dest) / f"{sha(e['data'])}.docx").write_bytes(e["data"])
            head = {"role": e["role"], "attorney": folded(e.get("attorney")), "set_type": e.get("set_type")}
            files.append(
                {
                    **head,
                    "file_id": f"library-{i}",
                    "sha256": sha(e["data"]),
                    "accepted_at": e.get("accepted_at", CLAIMED),
                }
            )
        attorneys = sorted({k for e in self.library if (k := folded(e.get("attorney")))})
        return {"ok": True, "files": files, "kinds": sorted({e["kind"] for e in self.library}), "attorneys": attorneys}

    def _op_firm_files(self, names: list[str]) -> dict[str, Any]:
        return {"ok": True, "files": {n: self.firm_files.get(n) for n in names}}

    def _op_responsible_attorney(self, matter_id: str) -> dict[str, Any]:
        return {"ok": True, "name": self.responsible}

    def _op_working_notes(self, names: list[str]) -> dict[str, Any]:
        return {"ok": True, "notes": {n: self._note(n) for n in names}}

    def _op_knowledge_for(
        self, work: str, person: str = "", subject: str = "", scheduled: bool = False
    ) -> dict[str, Any]:
        """The Knowledge Base's own choice, of the firm's files and the notes this seat holds."""
        files = {p[0]: knowledge.rules_of(self.firm_files.get(f"specs/{p[2]}")) for p in knowledge.PARTS}
        people = knowledge.people_of(self.firm_files.get(ROSTER)) or {}
        whom = {knowledge.who_is(to, people)[0]: to for to in self.writes_to} if scheduled else {person: person}
        several = len(whom) if len(whom) > 1 else 0  # nobody's own: the verb gives the whole client's rules alone
        asked = {"work": work, "person": "" if several else "".join(whom.values()), "subject": subject}
        got = knowledge.select(files, people, asked) | ({"several": several} if several else {})
        told = [n for a in sorted(got["addresses"]) for n in knowledge.notes(a, self.ways.get(a, []))]
        return got | {"relationships": [] if self.notes_unread else told, "notes_unread": self.notes_unread}

    def _note(self, name: str) -> list[str]:
        text = self.notes.get(name, "")
        if text is None:
            return ["not root's own", ""]
        if len(text.encode()) > NOTE_BYTES:
            return [f"over {NOTE_BYTES} bytes", ""]
        return [sha(text.encode()), text] if name in self.notes else ["none", ""]

    # -- the client's system, written ----------------------------------------------------------------------------

    def _op_make_folder(self, matter_id: str, name: str, parent_id: str = "") -> dict[str, Any]:
        fid = self._id("folder")
        self.matters[matter_id]["folders"][fid] = {"name": name, "parent": parent_id}
        self._unlisted[fid] = self.late_folders
        self._did(once=f"folder {matter_id} {parent_id} {name}", folder_id=fid)
        return {"ok": True, "folder_id": fid}

    def _op_send_file(self, matter_id: str, folder_id: str, folder_name: str, path: str, name: str) -> dict[str, Any]:
        if folder_id not in self.matters[matter_id]["folders"]:
            return no("no_folder")
        data = Path(path).read_bytes()
        fid = self.add_file(name, None if self._halfway() else data, matter_id, folder_id)
        self._unlisted[fid] = self.late_files
        self._did(once=f"file {matter_id} {folder_id} {name} {sha(data)}", file_id=fid, sha256=sha(data))
        return {"ok": True, "folder_id": folder_id}

    def _op_send_version(
        self, matter_id: str, file_id: str, version: str, folder_id: str, name: str, path: str
    ) -> dict[str, Any]:
        if self._where(matter_id, file_id) != {"version": version, "folder_id": folder_id, "name": name}:
            return no("version_refused")
        f, data = self.matters[matter_id]["files"][file_id], Path(path).read_bytes()
        f |= {"old": f["data"], "data": data, "version": f["version"] + 1, "late": self.late_versions}
        self._did(once=f"version {file_id} {sha(data)}", file_id=file_id, sha256=sha(data))
        return {"ok": True}

    # -- the ending ----------------------------------------------------------------------------------------------

    def _unproven(self, row: dict[str, Any], files: list[dict[str, Any]]) -> str:
        """As the seat: a named file not there at its sha256 ends the row; a closed row was proven when it closed."""
        if not files or row["closed"]:
            return ""
        if row["taker"] != "workspace":
            return "row_not_the_workspaces"
        for f in files:
            matter = handover_attach.matter_of({**row, "tasks": self._tasks(row)}, f)
            data = self._shown(matter, str(f.get("file_id"))) if matter else None
            if data is None or sha(data) != f.get("sha256"):
                row["taker"] = "smd"
                self._did(ended="work_not_finished")
                return "unproven_on_matter"
        return ""

    def _unfit(self, row: dict[str, Any], record: dict[str, Any]) -> str:
        """Why the record cannot be taken, whatever state its row is in."""
        form, files = record.get("form"), record.get("files") or []
        if not all(_proven(f) for f in files):
            return "unproven_filing"
        words = str(record.get("message") or "").strip()
        if form not in FORMS or (form in QUIET_FORMS and (files or words)) or (form == "answer" and files):
            return "unworded"
        if form in ("new_document", "revision") and not files:
            return "nothing_filed"
        if form in QUIET_FORMS:
            unnamed = form == "already_answered" and not record.get("answered_by")
            return self.quiet_refusal or ("not_answered" if unnamed else "")
        if not words and not (form == "answer" and record.get("answer")):
            return "empty_message"
        if (tasks := row["envelope"].get("tasks")) and any(
            f.get("task") not in {t["id"] for t in tasks} for f in [*files, *(record.get("attach") or [])]
        ):
            return "unknown_task"
        return "seat_turn_open" if row["seat_turn_open"] else self._unfit_block(row, record)

    def _unfit_block(self, row: dict[str, Any], record: dict[str, Any]) -> str:
        """One lane's documents need a block of their own in the record, and the seat says so only here: AFTER the
        files were saved. The seat's own check, lane and name for it, so that none is written twice."""
        from workspace_broker import handover_chron as own

        tasks = self._tasks(row)
        made = {f.get("task") or tasks[0]["id"] for f in record.get("files") or []}
        if record["form"] == "answer" or not any(t["lane"] == own.WORK_KIND and t["id"] in made for t in tasks):
            return ""
        try:
            own.pages(record.get(_block_name()))
        except own.Bad as exc:
            return exc.code
        return ""

    def _op_handover_attach(self, owed_id: str, attach: list[dict[str, Any]]) -> dict[str, Any]:
        """The seat's own program over this firm: only what one file is, is answered here."""
        with mock.patch.object(handover_attach, "_cuts", self._cuts):
            return handover_attach.prepare(
                lambda ask: self._op_handover_row(ask["owed_id"]), {"owed_id": owed_id, "attach": attach}, None, dict
            )

    def _cuts(self, _client: Any, matter: str, f: dict[str, str], _out: Path) -> list[dict[str, Any]]:
        """One paper as the seat cuts it, or why it cannot go."""
        data, name = self._shown(matter, f["id"]), self.matters[matter]["files"].get(f["id"], {}).get("name", "")
        for code, say, bad in (
            ("bad_pages", "its pages are written like 3-11", not handover_attach._PAGES.fullmatch(f["pages"])),
            ("not_on_matter", "it is not on this matter now", data is None),
            ("cannot_go", "it is not a PDF or a saved email", Path(name).suffix.lstrip(".") not in send_files.SENDABLE),
            ("changed", "it changed since it was fetched; fetch it again", sha(data or b"") != f["sha256"]),
            ("cannot_go", self.cannot_go.get(f["id"], ""), f["id"] in self.cannot_go),
        ):
            if bad:
                raise handover_attach._No(code, say)
        spans = [p.replace("end", "99").split("-") for p in f["pages"].split(",") if p]
        paper = {"file_id": f["id"], "base": name, "blob": data}
        return [{**paper, "span": (int(s[0]), int(s[-1]))} for s in spans] or [{**paper, "span": None}]

    def _op_handover_deliver(self, record: dict[str, Any]) -> dict[str, Any]:
        owed = str(record.get("owed_id") or "")
        row = self.rows.get(owed)
        if row is None:
            return no("row_no_such_row" if record.get("files") else "no_such_row")
        named = [f for f in record.get("files") or [] if isinstance(f, dict)]
        if why := self._unproven(row, named):
            return no(why)
        if record.get("attach") and not row["closed"]:
            looked = self._op_handover_attach(owed, record["attach"])
            if not looked["ok"]:
                return looked
        if why := self._unfit(row, record):
            return no(why)
        already = row["closed"]
        if not already:
            if row["taker"] != "workspace":
                return no("not_the_workspaces")
            taken = {k: v for k, v in record.items() if k in (*RECORD, _block_name())}  # any other goes unsaid
            row["closed"], self.deliveries[owed] = True, json.loads(json.dumps(taken))
            self._sent_at_close[owed] = len(self.sent or [])
            self._did(closed=owed)
            if self._halfway():
                return {}
        if record["form"] in QUIET_FORMS:
            return {"ok": True, "delivered": not already, "already": False, "reply": "none"}
        return {"ok": True, "delivered": not already, "already": already, "reply": self._reply(owed)}

    def _reply(self, owed: str) -> str:
        if any(r["owed_id"] == owed for r in self.replies):
            return "already_sent"
        if self.sent is None:
            return "failed"  # nothing goes out unless the thread could be read
        if len(self.sent) > self._sent_at_close[owed]:  # somebody answered after the row closed: never ours too
            self.unsendable[owed] = "refused"
        said = self.unsendable.get(owed) or (self.reply_outcomes.pop(0) if self.reply_outcomes else "")
        if said in ("refused", "not_owed"):
            self.unsendable[owed] = said
        if said:
            return said
        first = self.deliveries[owed]  # the first words recorded are the ones sent
        self.replies.append({"owed_id": owed, "form": first["form"], "message": first.get("message")})
        self.replies[-1] |= {"attach": first["attach"]} if first.get("attach") else {}
        self._did(replied=owed)
        return "sent"

    def _op_usage_report(self, requests: list[dict[str, Any]]) -> dict[str, Any]:
        """As the seat keeps them: the last payload of each request it knows; an older seat has no such call."""
        if not self.takes_usage:
            return no("usage")
        known = [r["request"] for r in requests if r["request"] in self.rows]
        self.usage |= {r["request"]: r for r in requests if r["request"] in known}
        self._did(told=known)
        unknown = [r["request"] for r in requests if r["request"] not in known]
        return {"ok": True, "kept": known, "unknown": unknown}

    def _op_handover_rule(
        self,
        owed_id: str,
        rule: str,
        proof: list[str],
        about: str,
        how: str,
        message_id: str = "",
        kinds: list[str] | None = None,
        whose: str = "",
        reader: str = "",
        matter: str = "",
        evidence: list[dict[str, str]] | None = None,
        after_reply: bool = False,
    ) -> dict[str, Any]:
        given = {"rule": rule, "proof": proof, "how": how, "message_id": message_id}
        self.taught.append({**given, "after_reply": after_reply})
        self._did(kept=rule)
        return {"ok": True, "accepted": True, "held": f"held-{len(self.taught)}"}

    def _op_handover_prefer(self, owed_id: str, quote: list[str], kind: str, signer: str, about: str) -> dict[str, Any]:
        self.preferred.append({"owed_id": owed_id, "quote": quote, "kind": kind, "signer": signer, "about": about})
        self._did(kept=quote)
        return {"ok": True, "accepted": True}


def killed_everywhere(
    make: Callable[[], Any],
    run: Callable[[Any], Any],
    seat_of: Callable[[Any], FakeSeat] = lambda made: made,
    check: Callable[[Any], None] = lambda made: None,
    again: int = 2,
) -> int:
    """``run(make())`` cut short at every call it makes, then run again ``again`` times on what is left.

    Three deaths of the workspace at each call: before it takes effect, half way, and after it with the answer lost.
    And the same call answering "connection reset" after it took effect, which ``run`` sees and must not take for
    "nothing happened". ``make`` builds a fresh firm and row home each time. After each, nothing that must happen once
    has happened twice (:meth:`FakeSeat.repeated`), and ``check`` passes. Answers how many cuts were made."""
    cuts = 0
    for when, error in ((BEFORE, None), (HALF, None), (AFTER, None), (AFTER, "connection_reset_error")):
        at = 0
        while True:
            made = make()
            seat = seat_of(made)
            fault = seat.fail(when, error, at=len(seat.calls) + at)
            for _ in range(1 + again):
                try:
                    run(made)
                except Killed:
                    continue
            if not fault.struck:
                break
            where = f"{when} {error or 'death'} at call {at} ({[c.op for c in seat.calls]})"
            assert not seat.repeated(), f"{where}: {seat.repeated()}"
            check(made)
            cuts, at = cuts + 1, at + 1
    assert cuts, "the function never called the seat"
    return cuts
