"""REHEARSAL ONLY, never the product: the replay seat a rehearsed lead and code's finish run against
(rehearse_lead.py runs the rehearsal; the plan's "Proof", step 2).

ONE SWITCH. ``seat_calls.RealSeat(...)`` asks :func:`door` first. With ``OPS_REHEARSAL_CASE`` (a case home) set, no
live seat is made: the case's :class:`ReplaySeat` is, and only when that home holds the marker ``REHEARSAL`` naming
the case, the case file names the same case, and the caller's home (its ``scratch``) is under the case home. Any
of those missing refuses (:class:`Refused`); it never falls back to a live seat. Unset, a seat whose scratch is
under a case home, or names a case id, refuses too. A case id (:data:`CASE_ID`) is lowercase with a dash, a shape
no live row id has (a ULID), so the live seat's own checks refuse it as well.

WHAT IT ANSWERS. The case's row is the open hand-over row, claimed at the case's ``as_of``. The request and its
thread are the case's own mail file (a past email's saved copy, or an invented one), cut at ``as_of``; messages
after it arrive only when ``rehearse_lead step --release`` lets them. Reads of the firm's matter, Library and rules
go to the live seat through an ALLOWLIST (:data:`LIVE_READS`), each cut at ``as_of``: a file updated after it is
absent or served in its earlier bytes by sha (the case's ``after_as_of``, recovered with readiness_asof), else the
case is marked "cannot be rerun"; Library entries and rules recorded after it are left out. Filings, versions,
the matter set, the quiet ending and the reply land in the case folder, answered as the seat answers them
(jobs/handover_seat.py, workspace_broker/handover_settle.py). Every other op, and any op added later, is refused
``not_in_rehearsal``. Ids and codes only in what it logs.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from workrunner_adapters import rehearse_quiet

ENV = "OPS_REHEARSAL_CASE"
MARKER = "REHEARSAL"
CASE_ID = re.compile(r"^rh-[0-9a-z]{6,24}$")
#: The live seat's reads a rehearsal may make, each cut at the case's as-of time. Nothing else reaches it.
LIVE_READS = frozenset(
    {"matter_listing", "pull_files", "read_sha", "page_readings", "library", "rules", "matter_attorney", "lead_attorney", "voice",
     "drafting_levers", "client_names"}
)  # fmt: skip
QUIET = "already_answered"
SUPPORTS = ("message", "handover_matter", QUIET, "sent", rehearse_quiet.NOTHING_ASKED)
DATED = ("accepted_at", "recorded_at", "created_at", "added_at", "at")
SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_NEVER = datetime.max.replace(tzinfo=timezone.utc)


class Refused(RuntimeError):
    """The rehearsal switch and the case do not agree: no seat of any kind is made."""


#: A listing's files changed after the as-of with no ``after_as_of`` entry: this many named, the rest counted.
UNCLASSIFIED_SHOWN = 20
#: The state's ids of the files the listing read as made after the as-of: absent, as ``after_as_of`` "absent".
BORN_AFTER = "created_after_as_of"


def when(stamp: Any) -> datetime | None:
    """An ISO time as UTC, or None when it cannot be read (read as later than any as-of)."""
    try:
        got = datetime.fromisoformat(str(stamp).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return got if got.tzinfo else got.replace(tzinfo=timezone.utc)


def _under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _case_home_of(path: Path | None) -> Path | None:
    for p in [path, *path.parents] if path is not None else []:
        if (p / MARKER).is_file():
            return p
    return None


def _cwd() -> Path | None:
    try:
        return Path.cwd()
    except OSError:
        return None


def door(cls: type, *args: Any, **kwargs: Any) -> Any:
    """``RealSeat.__new__``: the live seat (unset), else the case's replay seat, else :class:`Refused`. It reads
    only ``scratch`` and ``log`` (RealSeat's 4th and 3rd), so a subclass with its own arguments is made as before."""
    given = kwargs.get("scratch", args[3] if len(args) > 3 else None)
    scratch = Path(given) if isinstance(given, (str, os.PathLike)) else None
    home = os.environ.get(ENV, "")
    if not home:
        names = scratch.parts if scratch is not None else ()
        if any(CASE_ID.match(n) for n in names) or _case_home_of(scratch) or _case_home_of(_cwd()):
            raise Refused("a case home or case id with the rehearsal switch unset: nothing is run")
        return object.__new__(cls)
    return ReplaySeat.open(Path(home), scratch, kwargs.get("log", args[2] if len(args) > 2 else print))


def load_case(path: Path) -> dict[str, Any]:
    case = json.loads(path.read_text(encoding="utf-8"))
    if not CASE_ID.match(str(case.get("case") or "")) or when(case.get("as_of")) is None:
        raise Refused("the case file needs a case id rh-<6 to 24 of a-z 0-9> and an ISO as_of")
    return case


class ReplaySeat:
    """The seat, for one case (module doc). ``live``: the live seat its allowlisted reads go to."""

    def __init__(self, home: Path, case: dict[str, Any], folder: Path, live: Any, log: Any = print) -> None:
        self.home, self.case, self.folder, self.live, self.log = home, case, folder, live, log
        self.id, self.as_of = str(case["case"]), when(case["as_of"]) or _NEVER
        self.mail = json.loads(Path(case["mail"]).read_text(encoding="utf-8"))
        self.mailbox = str(self.mail.get("mailbox") or "").lower()
        self.state_path = home / "state" / "replay.json"

    @classmethod
    def open(cls, home: Path, scratch: Path | None, log: Any) -> "ReplaySeat":
        try:
            mark = json.loads((home / MARKER).read_text(encoding="utf-8"))
            case = load_case(Path(mark["case_file"]))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise Refused(f"no rehearsal marker for {home}: nothing is run") from exc
        if mark.get("case") != case["case"]:
            raise Refused("the marker names another case: nothing is run")
        if scratch is not None and not _under(scratch, home):
            raise Refused("a home outside the case home with the rehearsal switch set: nothing is run")
        case.setdefault("real_home", mark.get("real_home"))
        return cls(home, case, Path(mark["case_file"]).parent, _live(case, Path(mark["repo"]), log), log)

    # -- the switchboard --------------------------------------------------------------------------------

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        own = getattr(self, f"rh_{op}", None)
        if own is not None:
            out = own(**args)
        elif op in LIVE_READS:
            out = self.live(op, args)
        else:
            out = {"ok": False, "error": "not_in_rehearsal"}
            self._note("refused_ops", op)
        self.log(f"replay {op}: {'ok' if out.get('ok') else out.get('error')}")
        return out

    def state(self) -> dict[str, Any]:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"claimed_at": self.case["as_of"], "filings": [], "sent": [], "released": 0}

    def save(self, st: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(self.state_path)

    def _note(self, key: str, value: str) -> None:
        st = self.state()
        st[key] = sorted(set(st.get(key) or []) | {value})
        self.save(st)

    def _absent(self, fid: Any) -> bool:
        """Not on the matter as of: the case file says so, or the listing read it made after the as-of."""
        return (self.case.get("after_as_of") or {}).get(str(fid)) == "absent" or str(fid) in (
            self.state().get(BORN_AFTER) or []
        )

    def _ours(self, owed_id: Any) -> dict[str, Any] | None:
        return None if str(owed_id) == self.id else {"ok": False, "error": "no_such_row"}

    # -- the row ----------------------------------------------------------------------------------------

    def row(self) -> dict[str, Any]:
        st, given = self.state(), dict(self.case.get("row") or {})
        req = self.mail["request"]
        return {
            **{k: given.get(k, "") for k in ("kind", "reason", "refusal_code", "document_class", "matter_number")},
            "id": self.id, "request_ref": str(req["id"]), "request_graph_id": str(req["id"]),
            "conversation_id": f"rehearsal-{self.id}", "claimed_at": st["claimed_at"], "deadline_at": "",
            "envelope": dict(given.get("envelope") or {}), "delivered": list(given.get("delivered") or []),
            "matter_id": str(st.get("matter_id", given.get("matter_id") or "")),
            **{k: "" if st.get("matter_id") else str(given.get(k) or "") for k in ("inferred_matter_id", "inferred_matter_number")},
        }  # fmt: skip

    def rh_handover_row(self, owed_id: str) -> dict[str, Any]:
        """The row; a case the Operator only guessed is shown as inferred, never its matter until set."""
        if (bad := self._ours(owed_id)) or (bad := self._closed()):
            return bad
        return {"ok": True, "row": self.row(), "supports": list(SUPPORTS)}

    def _closed(self) -> dict[str, Any] | None:
        return {"ok": False, "error": "already_delivered"} if self.state().get("closed") else None

    def rh_handover_stage(self, owed_id: str) -> dict[str, Any]:
        if (bad := self._ours(owed_id)) or (bad := self._closed()):
            return bad
        st = self.state()
        first = not st.get("staged_at")
        st["staged_at"] = st.get("staged_at") or self.case["as_of"]
        self.save(st)
        return {"ok": True, "staged": first, "staged_at": st["staged_at"], "deadline_at": ""}

    def rh_handover_end(self, owed_id: str, code: str) -> dict[str, Any]:
        if (bad := self._ours(owed_id)) or (bad := self._closed()):
            return bad
        if code == QUIET and not self._answered_last():
            return {"ok": False, "error": "not_answered"}
        self._close(
            "handover_already_answered" if code == QUIET else f"could_not:{code}", QUIET if code == QUIET else ""
        )
        return {"ok": True}

    def _close(self, why: str, form: str) -> None:
        st = self.state()
        st["closed"] = {"why": why, "form": form}
        self.save(st)

    def rh_cases(self, words: str) -> dict[str, Any]:
        """The case's own ``matters`` ({number: id}) whose number and title (optional ``titles``, {number: title})
        hold every one of the words, in any order, case and punctuation ignored, in the seat's shape (seat_scripts
        ``CASES_SCRIPT``: title, status from the optional ``statuses``, and ``more``, never cut off here)."""

        def bare(text: str) -> list[str]:
            return re.sub(r"[^0-9a-z\s]+", "", text.lower()).split()

        titles, statuses = self.case.get("titles") or {}, self.case.get("statuses") or {}
        want = bare(str(words))
        got = [
            {
                "number": n,
                "id": i,
                "title": str(titles.get(n) or ""),
                "caption": "",
                "status": str(statuses.get(n) or ""),
            }
            for n, i in (self.case.get("matters") or {}).items()
            if want and all(any(w in t for t in bare(f"{n} {titles.get(n) or ''}")) for w in want)
        ]
        return {"ok": True, "more": False, "matters": got}

    def rh_handover_matter(
        self, owed_id: str = "", number: str = "", id: str = "", record: Any = None
    ) -> dict[str, Any]:
        if isinstance(record, dict):
            owed_id, number, id = str(record.get("owed_id") or ""), str(record.get("number") or ""), str(record.get("id") or "")  # fmt: skip
        if (bad := self._ours(owed_id)) or (bad := self._closed()):
            return bad
        number, claimed = " ".join(str(number).split()), str(id).strip()
        found = (self.case.get("matters") or {}).get(number)
        given = str((self.case.get("row") or {}).get("matter_id") or "")
        st = self.state()
        why = ("bad_matter" if not number or not claimed else "matter_not_found" if not found
               else "matter_mismatch" if found != claimed else "staged" if st.get("staged_at")
               else "operator_matter" if given and given != claimed else "")  # fmt: skip
        if why:
            return {"ok": False, "error": why}
        st["matter_id"] = claimed
        self.save(st)
        return {"ok": True, "set": True, "matter_id": claimed}

    # -- the mail ---------------------------------------------------------------------------------------

    def visible(self) -> list[dict[str, Any]]:
        """The thread as the seat would read it now: up to as-of, the later messages released, the replies sent."""
        st = self.state()
        cut = [m for m in self.mail.get("thread") or [] if (when(m.get("received_at")) or _NEVER) <= self.as_of]
        stamps = list(st.get("arrived") or [])
        came = [m | ({"arrived": stamps[i]} if i < len(stamps) else {})
                for i, m in enumerate(list(self.mail.get("later") or [])[: int(st.get("released") or 0)])]  # fmt: skip
        return sorted(cut + came + st["sent"], key=lambda m: str(m.get("received_at")))

    @staticmethod
    def arrived(m: dict[str, Any]) -> str:
        """When a message reached the mailbox in this run: a released one when it was released (the run's own
        clock, which code's finish reads the thread against), any other at its own time."""
        return str(m.get("arrived") or m.get("received_at") or "")

    def release(self, n: int) -> int:
        """Let the next ``n`` later emails arrive, now; how many have."""
        st = self.state()
        later = list(self.mail.get("later") or [])
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for m in later[int(st.get("released") or 0) : int(st.get("released") or 0) + n]:
            st.setdefault("arrived", []).append(max(now, str(m.get("received_at") or "")))
        st["released"] = min(len(later), int(st.get("released") or 0) + n)
        self.save(st)
        return st["released"]

    def _out(self, m: dict[str, Any]) -> dict[str, Any]:
        mid = str(m.get("id"))
        return {"graph_message_id": mid, "internet_message_id": mid, "sender": str(m.get("sender") or ""),
                "received_at": self.arrived(m), "subject": str(m.get("subject") or ""),
                "text": str(m.get("text") or ""), "ours": not self._firm(m)}  # fmt: skip

    def _files(self, m: dict[str, Any]) -> list[dict[str, Any]]:
        """The message's files as the seat lists them (workspace_broker/firm_answer.py ``file_entry``)."""
        out = []
        for i, a in enumerate(m.get("attachments") or []):
            if a.get("type"):  # a forwarded email or a cloud link: not a file (``_skipped``)
                continue
            path = Path(a["path"])
            name = Path(str(a.get("name") or path)).name
            kind = str(a.get("content_type") or mimetypes.guess_type(name)[0] or "application/octet-stream")
            out.append({"attachment_id": str(i), "name": name, "content_type": kind,
                        "size": path.stat().st_size if path.is_file() else 0, "inline": a.get("inline") is True})  # fmt: skip
        return out

    @staticmethod
    def _skipped(m: dict[str, Any]) -> list[dict[str, str]]:
        """What is attached that is not a file, by name and kind (``skipped_entry``)."""
        return [{"name": str(a.get("name") or ""), "type": str(a["type"])}
                for a in m.get("attachments") or [] if a.get("type")]  # fmt: skip

    def _before(self, m: dict[str, Any]) -> dict[str, Any]:
        """A message's files and what is not one, as the seat's handover_mail gives them."""
        return {**self._out(m), "attachments": self._files(m), "attachments_skipped": self._skipped(m)}

    def _after(self, m: dict[str, Any]) -> dict[str, Any]:
        """The same as its answer_thread gives them: ``attachments_skipped`` only when there are any."""
        files = {"attachments": self._files(m)}
        return {**files, "attachments_skipped": s} if (s := self._skipped(m)) else files

    def rh_handover_mail(self, owed_id: str) -> dict[str, Any]:
        if (bad := self._ours(owed_id)) or (bad := self._closed()):
            return bad
        # Each message with its files, the request email's included, as the seat's handover_mail lists them.
        return {
            "ok": True,
            "request": self._before(self.mail["request"]),
            "thread": [self._before(m) for m in self.visible()],
        }

    def _firm(self, m: dict[str, Any]) -> bool:
        return str(m.get("sender") or "").lower() != self.mailbox

    def rh_answer_thread(self, request_ref: str, since: str) -> dict[str, Any]:
        if str(request_ref) != str(self.mail["request"]["id"]) or not since:
            return {"ok": False, "error": "request_not_found"}
        after = when(since) or _NEVER
        later = [m for m in self.visible()
                 if m.get("id") != self.mail["request"]["id"] and (when(self.arrived(m)) or _NEVER) > after]  # fmt: skip
        msgs = [
            {**self._out(m), **self._after(m), "queued": False} for m in later if self._firm(m)
        ]  # sent: ours, apart
        got = {"ok": True, "requester": str(self.mail["request"]["sender"]).lower(), "messages": msgs}
        sent = [] if self.case.get("sent_unreadable") else [{k: v for k, v in self._out(m).items() if k not in ("subject", "ours")}
                | {"recipients": list(m.get("recipients") or []), **self._after(m)}
                for m in later if not self._firm(m)]  # fmt: skip
        return got if self.case.get("sent_unreadable") else {**got, "sent": sent}

    def rh_request_mail(self, ref: str) -> dict[str, Any]:
        req = self.mail["request"]
        return {"ok": True, "text": str(req.get("text") or ""), "subject": str(req.get("subject") or "")}

    def rh_answer_file(self, graph_message_id: str, attachment_id: str, dest: str) -> dict[str, Any]:
        for m in [self.mail["request"], *self.visible()]:
            files = m.get("attachments") or []
            if str(m.get("id")) == graph_message_id and attachment_id in {f["attachment_id"] for f in self._files(m)}:
                data = Path(files[int(attachment_id)]["path"]).read_bytes()
                Path(dest).write_bytes(data)
                return {"ok": True, "name": Path(dest).name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}  # fmt: skip
        return {"ok": False, "error": "file_unreadable"}

    def rh_handover_answered(self, owed_id: str, reclaim: bool = False) -> dict[str, Any]:
        if (bad := self._ours(owed_id)) or (bad := self._closed()):
            return bad
        st = self.state()
        if reclaim:
            st["claimed_at"] = max([st["claimed_at"], *(self.arrived(m) for m in self.visible())])
            self.save(st)
            return {"ok": True, "claimed_at": st["claimed_at"]}
        claim, ours = when(st["claimed_at"]) or _NEVER, {str(m.get("id")) for m in st["sent"]}
        after = [m for m in self.visible() if not self._firm(m) and (when(m.get("received_at")) or _NEVER) > claim]
        return {"ok": True, "answered": any(str(m.get("id")) not in ours | self._promises() for m in after)}

    def _promises(self) -> set[str]:
        return {str(x) for x in self.mail.get("promises") or []}

    def _answered_last(self) -> bool:
        """The Operator's last message in the thread is later than the firm's, and no promise (the old quiet rule)."""
        seen = self.visible()
        firm = [m for m in seen if self._firm(m)]
        ours = [m for m in seen if not self._firm(m)]
        if not ours or str(ours[-1].get("id")) in self._promises():
            return False
        return not firm or str(ours[-1].get("received_at")) > str(firm[-1].get("received_at"))

    def _answered_by(self, mid: str) -> bool:
        """The quiet ending's rule: our mailbox sent ``mid`` in the thread after the row's email, and it promises nothing."""
        req_at = str(self.mail["request"].get("received_at") or "")
        return any(str(m.get("id")) == mid and not self._firm(m) and str(m.get("received_at")) > req_at
                   and mid not in self._promises() for m in self.visible())  # fmt: skip

    # -- the writes, into the case folder ---------------------------------------------------------------

    def _keep(self, path: str, name: str) -> tuple[int, str, str]:
        folder = self.folder / "filed"
        folder.mkdir(parents=True, exist_ok=True)
        data = Path(path).read_bytes()
        n = len(list(folder.iterdir())) + 1
        shutil.copyfile(path, folder / f"{n:02d}-{Path(name).name}")
        return len(data), hashlib.sha256(data).hexdigest(), f"{n:02d}-{Path(name).name}"

    def rh_file(
        self, matter_id: str, folder_id: str, folder_name: str, name: str, path: str, begun: str = ""
    ) -> dict[str, Any]:
        size, sha, kept = self._keep(path, name)
        got = {"folder_id": folder_id or str(uuid.uuid4()), "file_id": str(uuid.uuid4()), "name": name, "bytes": size, "sha256": sha}  # fmt: skip
        self._filed({**got, "matter_id": matter_id, "kept": kept, "kind": "new"})
        return {"ok": True, **got}

    def rh_file_version(self, matter_id: str, file_id: str, base_sha256: str, path: str) -> dict[str, Any]:
        now = self.rh_read_sha(matter_id, file_id)
        if not now.get("ok"):
            return {"ok": False, "error": "delivered_file_gone"}
        size, sha, kept = self._keep(path, Path(path).name)
        if now.get("sha256") not in (base_sha256, sha):
            return {"ok": False, "error": "delivered_file_changed"}
        got = {"folder_id": now.get("folder_id"), "file_id": file_id, "name": now.get("name"), "bytes": size, "sha256": sha}  # fmt: skip
        self._filed({**got, "matter_id": matter_id, "kept": kept, "kind": "version"})
        return {"ok": True, **got}

    def _filed(self, receipt: dict[str, Any]) -> None:
        st = self.state()
        st["filings"] = [f for f in st["filings"] if f["file_id"] != receipt["file_id"]] + [receipt]
        self.save(st)

    def rh_read_sha(self, matter_id: str, file_id: str) -> dict[str, Any]:
        mine = [f for f in self.state()["filings"] if f["file_id"] == file_id]
        if mine:
            return {"ok": True, "sha256": mine[-1]["sha256"], "folder_id": mine[-1]["folder_id"], "name": mine[-1]["name"]}  # fmt: skip
        then = (self.case.get("after_as_of") or {}).get(file_id)
        if self._absent(file_id):
            return {"ok": False, "error": "not_readable"}
        got = self.live("read_sha", {"matter_id": matter_id, "file_id": file_id})
        return {**got, "sha256": then} if got.get("ok") and then else got

    def rh_handover_deliver(self, record: dict[str, Any]) -> dict[str, Any]:
        if bad := self._ours(record.get("owed_id")):
            return bad
        if self.state().get("closed"):
            return {"ok": True, "delivered": False, "already": True, "reply": "already_sent"}
        form, files, message = str(record.get("form") or ""), list(record.get("files") or []), record.get("message")
        if form == QUIET:
            if files or message is not None or not self._answered_by(str(record.get("answered_by") or "")):
                return {"ok": False, "error": "unworded" if files or message is not None else "not_answered"}
            self._close("handover_already_answered", QUIET)
            return {"ok": True, "delivered": True, "already": False, "reply": "none"}
        if form == rehearse_quiet.NOTHING_ASKED:
            return rehearse_quiet.close(self, files, message)
        if why := self._unworded(form, files, message) or self._unproven(files):
            return {"ok": False, "error": why}
        return self._record(form, files, message)

    def _unworded(self, form: str, files: list[Any], message: Any) -> str:
        if form not in ("revision", "new_document", "answer") or (form == "answer" and files):
            return "unworded"
        if form != "answer" and not files:
            return "nothing_filed"
        text = message.strip() if isinstance(message, str) else ("" if message is not None else "code's sentence")
        return "empty_message" if not text else "message_has_ssn" if SSN.search(text) else ""

    def _unproven(self, files: list[Any]) -> str:
        matter = self.row()["matter_id"]
        for f in files:
            if not matter or self.rh_read_sha(matter, str(f.get("file_id"))).get("sha256") != f.get("sha256"):
                self._close("could_not:work_not_finished", "")
                return "unproven_on_matter"
        return ""

    def _record(self, form: str, files: list[Any], message: Any) -> dict[str, Any]:
        sent = self.folder / "sent"
        sent.mkdir(parents=True, exist_ok=True)
        (sent / "reply.txt").write_text(
            message if isinstance(message, str) else "(code's fixed sentence)\n", encoding="utf-8"
        )
        (sent / "delivery.json").write_text(json.dumps({"form": form, "files": files}, indent=1), encoding="utf-8")
        st = self.state()
        st["closed"] = {"why": "handover_delivered", "form": form, "files": len(files)}
        n = len(st["sent"]) + 1  # sent after the claim, a second apart, so a later read sees it
        at = (self.as_of + timedelta(seconds=n)).strftime("%Y-%m-%dT%H:%M:%SZ")
        st["sent"].append({"id": f"rh-sent-{n}", "sender": self.mailbox, "received_at": at, "recipients": [
            str(self.mail["request"]["sender"]).lower()], "text": message if isinstance(message, str) else ""})  # fmt: skip
        self.save(st)
        return {"ok": True, "delivered": True, "already": False, "reply": "sent"}

    # -- the matter, as of ------------------------------------------------------------------------------

    def rh_matter_listing(self, matter_id: str) -> dict[str, Any]:
        got = self.live("matter_listing", {"matter_id": matter_id})
        if not got.get("ok"):
            return got
        later = self.case.get("after_as_of") or {}
        kept, unclassified, born = [], [], []
        for f in got.get("files") or []:
            fid, at, made = str(f.get("id")), when(f.get("updated")), when(f.get("created"))
            if later.get(fid) is None and made is not None and made > self.as_of:
                born.append(fid)  # made after the as-of: not on the matter then, as ``absent``
            elif at is not None and at <= self.as_of or later.get(fid) not in (None, "absent"):
                kept.append(f)
            elif later.get(fid) is None:
                unclassified.append(fid)  # there then, changed since, and the case file does not say how
        st = self.state()  # one write for the whole listing: a large matter's files are many
        st[BORN_AFTER] = sorted(set(st.get(BORN_AFTER) or []) | set(born))
        if unclassified:
            shown = [f"changed_after_as_of_unclassified:{fid}" for fid in unclassified[:UNCLASSIFIED_SHOWN]]
            if len(unclassified) > UNCLASSIFIED_SHOWN:
                shown.append(f"changed_after_as_of_unclassified_count:{len(unclassified)}")
            st["cannot_rerun"] = sorted(set(st.get("cannot_rerun") or []) | set(shown))
        self.save(st)
        mine = [{"id": r["file_id"], "name": r["name"], "ext": Path(str(r["name"])).suffix, "size": r["bytes"],
                 "folderId": r["folder_id"], "updated": self.case["as_of"]}
                for r in self.state()["filings"] if r["kind"] == "new" and r["matter_id"] == matter_id]  # fmt: skip
        return {"ok": True, "files": kept + mine}

    def rh_pull_files(self, matter_id: str, files: dict[str, str], dest: str, partial: bool = False) -> dict[str, Any]:
        """The live pull (seat_pull.py), each file as of: one not on the matter then is not held, whether the case, the
        listing or the file's own created time says so, and never left in ``dest``. ``partial``: named, the rest served."""
        absent = {f: "not_held" for f in files if self._absent(f)}
        asked = {f: n for f, n in files.items() if f not in absent}
        if absent and not partial or not asked:
            return self._pulled({"ok": True}, absent, partial)
        more = {"partial": True} if partial else {}
        got = self.live("pull_files", {"matter_id": matter_id, "files": asked, "dest": dest, **more})
        later = self.case.get("after_as_of") or {}
        for fid, at in (got.get("created") or {}).items():
            if later.get(fid) is None and (made := when(at)) is not None and made > self.as_of:
                (Path(dest) / Path(asked[fid]).name).unlink(missing_ok=True)
                absent[fid] = "not_held"
                self._note(BORN_AFTER, fid)
        shas = {f: s for f, s in (got.get("sha256") or {}).items() if f not in absent}
        if got.get("ok"):
            got = {**got, "sha256": shas}
        return self._pulled(self._earlier(got, asked, dest, partial), absent, partial)

    @staticmethod
    def _pulled(got: dict[str, Any], absent: dict[str, str], partial: bool) -> dict[str, Any]:
        """A pull's answer with the files absent as of: named, or, to a caller that needs every file, the refusal."""
        if not got.get("ok") or not (absent or partial):
            return got
        failed = {**(got.get("failed") or {}), **absent}
        if not partial:
            return {"ok": False, "error": "delivered_file_missing", "failed": failed}
        return {**got, "sha256": got.get("sha256") or {}, "failed": failed}

    def _earlier(self, got: dict[str, Any], files: dict[str, str], dest: str, partial: bool) -> dict[str, Any]:
        """The pull with each file the case says changed since in its earlier bytes; ``partial``: file by file, one
        whose earlier bytes are not kept taken out of ``dest`` and named, never served as it is now."""
        from workrunner_adapters import readiness_asof

        later = self.case.get("after_as_of") or {}
        base = {str(f): str(later[f]) for f in files if later.get(f) not in (None, "absent")}
        if not base:
            return got
        where, sizes = self._where(), self._sizes(set(base.values()))

        def as_of(answer: dict[str, Any], these: dict[str, str]) -> dict[str, Any]:
            out = readiness_asof.base_as_of_submit(answer, {"files": these, "dest": dest}, base, where, sizes)
            if not out.get("ok"):
                self._note("cannot_rerun", f"earlier_bytes_not_kept:{out.get('error')}")
            return out

        if not (partial and got.get("ok")):
            return as_of(got, files)
        shas, failed = dict(got["sha256"]), dict(got.get("failed") or {})
        for fid in base:
            now = (
                {"ok": True, "sha256": {fid: shas[fid]}}
                if fid in shas
                else {"ok": False, "error": readiness_asof.MISSING}
            )
            out = as_of(now, {fid: files[fid]})
            if out.get("ok"):
                shas[fid] = out["sha256"][fid]
                failed.pop(fid, None)
            else:
                (Path(dest) / Path(files[fid]).name).unlink(missing_ok=True)
                shas.pop(fid, None)
                failed[fid] = "not_held"
        return {**got, "sha256": shas, "failed": failed}

    def _sizes(self, shas: set[str]) -> dict[str, int]:
        """The size of each earlier version a saved copy in the case folder holds (readiness_asof reads loose
        copies by size first)."""
        out: dict[str, int] = {}
        for root in [self.folder / "saved", *(Path(p) for p in self.case.get("saved_copies") or [])]:
            for path in sorted(root.rglob("*")) if root.is_dir() else []:
                if path.is_file() and not path.is_symlink() and path.stat().st_size <= 64 * 1024 * 1024:
                    sha = hashlib.sha256(path.read_bytes()).hexdigest()
                    if sha in shas:
                        out[sha] = path.stat().st_size
        return out

    def _where(self) -> Any:
        from workrunner_adapters import readiness_asof

        real = Path(str(self.case.get("real_home") or Path.home()))
        saved = [self.folder / "saved", *(Path(p) for p in self.case.get("saved_copies") or [])]
        return readiness_asof.Where(kept=[real / "workrunner"], loose=saved + [real / n for n in ("work", "archive", "cases")],
                                    ledger=real / "ledger")  # fmt: skip


def _live(case: dict[str, Any], repo: Path, log: Any) -> Any:
    """The live seat for the allowlisted reads, its Library and rules cut at the case's as-of time."""
    from workrunner_adapters.seat_calls import RealSeat

    class AsOfReads(RealSeat):
        cutting = False

        def op_library(self, *a: Any, **k: Any) -> dict[str, Any]:
            self.cutting = True
            try:
                return super().op_library(*a, **k)
            finally:
                self.cutting = False

        def op_voice(self, *a: Any, **k: Any) -> dict[str, Any]:  # the voice's finals, cut as the library's are
            self.cutting = True
            try:
                return super().op_voice(*a, **k)
            finally:
                self.cutting = False

        def _payload(self, stdout: bytes) -> dict[str, Any]:  # type: ignore[override]
            got = RealSeat._payload(stdout)
            for key in ("base", "examples", "forms") if self.cutting else ():
                got[key] = [e for e in got.get(key) or [] if not _after(e, case)]
            return got

        def _read_file(self, path: str) -> bytes | None:
            data = super()._read_file(path)
            if data and path.endswith(("/wording.json", "/layout.json")):
                doc = json.loads(data.decode("utf-8"))
                doc["rules"] = [r for r in doc.get("rules") or [] if not _after(r, case)]
                data = json.dumps(doc).encode()
            return data

    seat = object.__new__(AsOfReads)
    seat.__init__(str(case["seat_app"]), repo, log=log)
    return seat


def _after(entry: Any, case: dict[str, Any]) -> bool:
    """Recorded after the case's as-of time: left out. An undated entry is kept (``report`` says the cut is by date)."""
    stamp = next((entry.get(k) for k in DATED if isinstance(entry, dict) and entry.get(k)), None)
    at = when(stamp) if stamp else None
    return stamp is not None and (at is None or at > when(case["as_of"]))  # type: ignore[operator]


__all__ = ["CASE_ID", "ENV", "LIVE_READS", "MARKER", "Refused", "ReplaySeat", "door", "load_case", "when"]
