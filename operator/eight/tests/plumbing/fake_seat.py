"""A fake seat: an invented firm in memory, behind the plumbing's one door (``Seat.call``), that records every call.

It keeps the guarantees the real seat keeps (one reply and one close a row; a delivery only of files that are there at
their sha256; no matter set once staged; a version only on the file as it was read) and, on purpose, NOT the one it
does not: ``send_file`` or ``begin_file`` asked twice is two files.

The slowness and the oddities of the client's system are plain attributes, off until a test sets them: ``late_files``,
``late_folders``, ``late_versions``, ``list_begun``, ``kept_name``, ``ext_in_name``, ``unread_deliveries``,
``lost_pages``.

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

from eight.plumbing import END_CODES, FORMS, OPS, QUIET_FORMS

ROW, MATTER, FOLDER = "01HZZZZZZZZZZZZZZZZZZZZZZ1", "matter-1", "folder-1"
REQUESTER, SIGNER = "robin@example.test", "Avery Quill"
ROSTER = "attorneys/attorneys.json"  # its name in firm_files
CLAIMED = "2026-01-05T10:00:00.000Z"
NOTE_BYTES = 4000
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
    sent: dict[str, Any] = field(default_factory=dict)  # a save's bytes: sha256 and size


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def folded(name: str | None) -> str | None:
    """An attorney's name as the library files it."""
    return " ".join(name.split()).casefold() if name else None


def cut_at_first_period(name: str) -> str:
    """A name as the client's system was seen to show some: "09.22 notes.docx" is "09.docx"."""
    return name.partition(".")[0] + Path(name).suffix


def no(code: str) -> dict[str, Any]:
    return {"ok": False, "error": code}


#: What the seat passes on of a delivery record, with the one lane's block.
RECORD = ("owed_id", "form", "files", "answer", "message", "answered_by")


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
        self.preferences: list[dict[str, Any]] = []
        self.late_versions = 0  # reads for which a new version still shows the old bytes
        self.late_files = 0  # listings a file saved from now on is missing from; by its id it is there at once
        self.late_folders = 0  # listings a folder made from now on, and all under it, is missing from
        self.unlisted: dict[str, int] = {}  # a file's or a folder's id -> listings it is still missing from
        self.list_begun = False  # whether a file begun and never sent is listed: nobody has seen which it is
        self.kept_name: Callable[[str], str] = str  # the name a new file is kept under, e.g. cut_at_first_period
        self.ext_in_name = False  # rows whose name carries its extension beside ``ext``, as a few real ones do
        self.unread_deliveries = 0  # deliveries at which a named file's bytes cannot be fetched: THE ROW ENDS
        self.lost_pages = 0  # endings whose page to SMD does not land: ok, ended false, and the row still ours
        # What the next replies answer in place of "sent" (nothing goes out). "refused" and "not_owed" are for good.
        self.reply_outcomes: list[str] = []
        self.unsendable: dict[str, str] = {}  # row -> why its reply will never go
        self._sent_at_close: dict[str, int] = {}
        self.quiet_refusal = ""  # the code a quiet ending is refused with
        self._made = 0
        self._call: Call | None = None
        self._fault: Fault | None = None
        self._uploads: dict[str, dict[str, Any]] = {}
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
        self.notes: dict[str, str | None] = {}  # None: there, and not one root would take
        self.responsible = SIGNER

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
        if "path" in args:
            data = Path(args["path"]).read_bytes()
            self._call.sent = {"sha256": sha(data), "size": len(data)}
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
        """Whether this call stops between its two halves (a file made, its bytes not; a row closed, not replied to)."""
        return self._fault is not None and self._fault.when == HALF

    def fail(self, when: str = BEFORE, error: str | None = None, op: str = "", at: int = -1, times: int = 1) -> Fault:
        """Plan one: ``fail(AFTER, "connection_reset_error", "send_file")`` is a lost answer; ``fail()`` a death."""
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
        """The calls that change something, in order: ``op``, ``landed``, and what was asked: matter_id, folder_id,
        name, sha256 and size for a save, file_id and base_sha256 for a version, the record for a delivery.
        ``landed``: only the ones that took effect, each with what it did."""
        out = []
        for c in self.calls:
            if OPS[c.op].read or (c.op == "handover_answered" and not c.args.get("reclaim")):
                continue
            if landed and not c.landed:
                continue
            asked = {k: v for k, v in c.args.items() if k not in ("path", "url")}
            out.append({"op": c.op, "landed": c.landed, **asked, **c.sent, **(c.effect if landed else {})})
        return out

    def repeated(self) -> list[str]:
        """What happened more than once and must not: the same file saved twice, a version of a file at the same
        bytes twice, a row replied to twice. Told by what took effect, whatever the caller was answered."""
        did = [str(c.effect["once"]) for c in self.calls if c.effect.get("once")]
        did += [f"reply {r['owed_id']}" for r in self.replies]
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
        supports = ["message", "handover_matter", "already_answered", "sent", "direct_upload", "nothing_asked"]
        shown = {k: v for k, v in row.items() if k not in ("closed", "taker", "staged_at")}
        return {"ok": True, "row": json.loads(json.dumps(shown)), "supports": supports}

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
        self._did(matter_id=id)
        return {"ok": True, "set": True, "matter_id": id}

    def _op_handover_stage(self, owed_id: str) -> dict[str, Any]:
        row = self._open(owed_id)
        if isinstance(row, str):
            return no(row)
        first = not row["staged_at"]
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

    def _listed_folders(self, matter_id: str) -> set[str]:
        """The folders one listing shows: not one just made, nor anything under it."""
        folders = self.matters[matter_id]["folders"]
        hidden = {i for i in folders if self.unlisted.get(i, 0) > 0}
        for i in hidden:
            self.unlisted[i] -= 1

        def shown(i: str) -> bool:
            return i not in hidden and (not folders[i]["parent"] or shown(folders[i]["parent"]))

        return {i for i in folders if shown(i)}

    def _listed_files(self, matter_id: str) -> list[dict[str, Any]]:
        """The files one listing shows: not one just saved, nor one begun and never sent."""
        out = []
        for f in self.matters[matter_id]["files"].values():
            if self.unlisted.get(f["id"], 0) > 0:
                self.unlisted[f["id"]] -= 1
            elif f["data"] is not None or self.list_begun:
                out.append(f)
        return out

    def _name(self, f: dict[str, Any]) -> str:
        """The file's name as its own record gives it: the name and the extension joined."""
        return f["name"] + (Path(f["name"]).suffix if self.ext_in_name else "")

    def _op_matter_listing(self, matter_id: str) -> dict[str, Any]:
        folders = self._listed_folders(matter_id)
        dated = dict.fromkeys(("updated", "modified", "created"), CLAIMED)
        rows = [
            {
                "id": f["id"],
                "name": f["name"] if self.ext_in_name else Path(f["name"]).stem,
                "ext": Path(f["name"]).suffix,
                "size": len(f["data"] or b""),
            }
            | {"folderId": f["folder"], **dated}
            | {"folder": self._path(matter_id, f["folder"]).strip("/") if f["folder"] in folders else ""}
            for f in self._listed_files(matter_id)
        ]
        return {"ok": True, "files": rows}

    def _op_matter_folders(self, matter_id: str) -> dict[str, Any]:
        held, listed = self.matters[matter_id], self._listed_folders(matter_id)
        folders = [
            {"id": i, "name": f["name"], "parentId": f["parent"] or None, "path": self._path(matter_id, i)}
            for i, f in held["folders"].items()
            if i in listed
        ]
        return {"ok": True, "folders": folders, "files": [{"folderId": f["folder"], "created": CLAIMED}
                                                          for f in self._listed_files(matter_id)]}  # fmt: skip

    def _shown(self, matter_id: str, file_id: str) -> bytes | None:
        """The bytes a read of the file gives now: the old ones while a new version is late to appear."""
        f = self.matters[matter_id]["files"].get(file_id)
        if f is None:
            return None
        if f["late"] > 0:
            f["late"] -= 1
            return f["old"]
        return f["data"]

    def _op_read_sha(self, matter_id: str, file_id: str) -> dict[str, Any]:
        data = self._shown(matter_id, file_id)
        if data is None:
            return no("not_readable")
        f = self.matters[matter_id]["files"][file_id]
        return {"ok": True, "sha256": sha(data), "folder_id": f["folder"], "name": self._name(f)}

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

    def _op_attorney_of(self, email: str) -> dict[str, Any]:
        from jobs.attorneys import roster  # pyright: ignore[reportMissingImports] - the jobs runner, on the tests' path

        text = self.firm_files.get(ROSTER, "")
        if not text.strip():
            return no("roster_missing")
        found = roster.parse(text)
        if found.status != roster.OK:
            return no("roster_unusable")
        person = found.by_email(email)
        return {"ok": True, "attorney": person.name if person else ""}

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

    def _note(self, name: str) -> list[str]:
        text = self.notes.get(name, "")
        if text is None:
            return ["not root's own", ""]
        if len(text.encode()) > NOTE_BYTES:
            return [f"over {NOTE_BYTES} bytes", ""]
        return [sha(text.encode()), text] if name in self.notes else ["none", ""]

    # -- saving --------------------------------------------------------------------------------------------------

    def _saved(self, matter_id: str, folder: str, name: str, sha256: str) -> str:
        return f"file {matter_id} {self._path(matter_id, folder)} {name} {sha256}"

    def _new_version(self, matter_id: str, file_id: str, data: bytes) -> None:
        f = self.matters[matter_id]["files"][file_id]
        f |= {"old": f["data"], "data": data, "version": f["version"] + 1, "late": self.late_versions}
        self._did(once=f"version {file_id} {sha(data)}", file_id=file_id)

    def _op_make_folder(self, matter_id: str, name: str, parent_id: str = "") -> dict[str, Any]:
        fid = self._id("folder")
        self.matters[matter_id]["folders"][fid] = {"name": name, "parent": parent_id}
        self.unlisted[fid] = self.late_folders
        self._did(once=f"folder {matter_id} {parent_id} {name}", folder_id=fid)
        return {"ok": True, "folder_id": fid}

    # -- the single sends ----------------------------------------------------------------------------------------

    def _op_file_meta(self, matter_id: str, file_id: str) -> dict[str, Any]:
        f = self.matters[matter_id]["files"].get(file_id)
        if f is None:
            return {"ok": True, "version": "", "folder_id": "", "name": "", "deleted": True}
        head = {"version": f"{file_id}-v{f['version']}", "folder_id": f["folder"], "name": self._name(f)}
        return {"ok": True, **head, "deleted": False}

    def _new_file(self, matter_id: str, folder_id: str, name: str) -> str:
        """A file made in the client's system, its bytes still to come."""
        fid = self.add_file(self.kept_name(name), None, matter_id, folder_id)
        self.unlisted[fid] = self.late_files
        return fid

    def _op_send_file(self, matter_id: str, folder_id: str, folder_name: str, name: str, path: str) -> dict[str, Any]:
        if not folder_id:
            return no("no_folder")
        data = Path(path).read_bytes()
        fid = self._new_file(matter_id, folder_id, name)
        self._did(once=self._saved(matter_id, folder_id, name, sha(data)), file_id=fid, folder_id=folder_id)
        if self._halfway():  # the file is made by one call and its bytes go in another
            return {}
        self.matters[matter_id]["files"][fid]["data"] = data
        return {"ok": True, "folder_id": folder_id}

    def _moved(self, matter_id: str, file_id: str, version: str, folder_id: str, name: str) -> bool:
        meta = self._op_file_meta(matter_id, file_id)
        return meta["deleted"] or (meta["version"], meta["folder_id"], meta["name"]) != (version, folder_id, name)

    def _op_send_version(
        self, matter_id: str, file_id: str, version: str, folder_id: str, name: str, path: str
    ) -> dict[str, Any]:
        if self._moved(matter_id, file_id, version, folder_id, name):
            return no("version_refused")
        self._new_version(matter_id, file_id, Path(path).read_bytes())
        return {"ok": True}

    def _begin(self, matter_id: str, file_id: str, sha256: str, new: bool) -> dict[str, Any]:
        url = f"https://store.example.test/{self._id('put')}"
        self._uploads[url] = {"matter_id": matter_id, "file_id": file_id, "new": new}
        return {"ok": True, "url": url, "write": {"write_id": self._id("write"), "sha256": sha256}}

    def _op_begin_file(
        self, matter_id: str, folder_id: str, folder_name: str, name: str, sha256: str
    ) -> dict[str, Any]:
        if not folder_id:
            return no("no_folder")
        fid = self._new_file(matter_id, folder_id, name)
        self._did(once=self._saved(matter_id, folder_id, name, sha256), file_id=fid, folder_id=folder_id)
        return {**self._begin(matter_id, fid, sha256, new=True), "file_id": fid, "folder_id": folder_id}

    def _op_begin_version(
        self, matter_id: str, file_id: str, version: str, folder_id: str, name: str, sha256: str
    ) -> dict[str, Any]:
        if self._moved(matter_id, file_id, version, folder_id, name):
            return no("version_refused")
        self._did()
        return self._begin(matter_id, file_id, sha256, new=False)

    def _op_put_bytes(self, url: str, path: str) -> dict[str, Any]:
        up = self._uploads.get(url)
        if up is None:
            return no("upload_refused")
        data = Path(path).read_bytes()
        if up["new"]:
            self.matters[up["matter_id"]]["files"][up["file_id"]]["data"] = data
            self._did(file_id=up["file_id"])
        else:
            self._new_version(up["matter_id"], up["file_id"], data)
        return {"ok": True}

    def _op_end_upload(self, write: dict[str, Any], error: str | None) -> dict[str, Any]:
        if not write.get("write_id"):
            return no("bad_state")
        self._did(ended=write["write_id"])
        return {"ok": True}

    # -- the ending ----------------------------------------------------------------------------------------------

    def _unproven(self, row: dict[str, Any], files: list[dict[str, Any]]) -> str:
        """As the seat: a named file not there at its sha256 ends the row, and so does one whose bytes it could not
        fetch in its two minutes of trying; a closed row was proven when it closed."""
        if not files or row["closed"]:
            return ""
        if row["taker"] != "workspace":
            return "row_not_the_workspaces"
        unread = self.unread_deliveries > 0
        self.unread_deliveries -= unread
        for f in files:
            looked = row["matter_id"] and not unread
            data = self._shown(row["matter_id"], str(f.get("file_id"))) if looked else None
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
        return "seat_turn_open" if row["seat_turn_open"] else self._unfit_block(row, record)

    @staticmethod
    def _unfit_block(row: dict[str, Any], record: dict[str, Any]) -> str:
        """One lane's documents need a block of their own in the record, and the seat says so only here: AFTER the
        files were saved. The seat's own check, lane and name for it, so that none is written twice."""
        from workspace_broker import handover_chron as own

        if record["form"] == "answer" or row["envelope"].get("lane") != own.LANE:
            return ""
        try:
            own.pages(record.get(_block_name()))
        except own.Bad as exc:
            return exc.code
        return ""

    def _op_handover_deliver(self, record: dict[str, Any]) -> dict[str, Any]:
        owed = str(record.get("owed_id") or "")
        row = self.rows.get(owed)
        if row is None:
            return no("row_no_such_row" if record.get("files") else "no_such_row")
        named = [f for f in record.get("files") or [] if isinstance(f, dict)]
        why = self._unproven(row, named) or self._unfit(row, record)
        if why:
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
        self._did(replied=owed)
        return "sent"

    def _op_handover_end(self, owed_id: str, code: str) -> dict[str, Any]:
        row = self.rows.get(owed_id)
        if code not in END_CODES:
            return no("not_a_could_not_code")
        if row is None:  # the seat does not say that there is no such row
            return {"ok": True, "ended": False}
        ended = not row["closed"] and row["taker"] == "workspace"
        if ended and self.lost_pages > 0:  # the seat put the row back, so that it can be asked again
            self.lost_pages -= 1
            return {"ok": True, "ended": False}
        if ended:
            row["taker"], row["refusal_code"] = "smd", code
            self._did(ended=code)
        return {"ok": True, "ended": ended}

    def _op_handover_prefer(
        self, owed_id: str, quote: str, kind: str, signer: str, about: str = "wording"
    ) -> dict[str, Any]:
        kept = {"quote": quote, "kind": kind, "signer": signer, "about": about}
        again = kept in self.preferences
        if not again:
            self.preferences.append(kept)
            self._did(kept=quote)
        head = {"ok": True, "accepted": True, "already_recorded": again}
        return {**head, "proposal_id": f"p-{self.preferences.index(kept)}", "run_id": "run-1"}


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
