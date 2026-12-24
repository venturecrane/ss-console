"""The control's doors, answered from one saved case (control/ports.py): nothing here reaches a client's machine, a
mailbox or a model.

- :class:`CasePractice`: the case's matters as saved, and every filing kept under the run's ``filed/``. A read the
  case did not save raises :class:`NotSaved`, and is named in ``missing``.
- :class:`CaseMail`: ``mail.json``; a later message arrives when the clock reaches it; a send is kept under ``sent/``.
- the clock is ``workrunner.standins.clock.ManualClock``; the reasoner is control/reasoners/scripted.py.

They do what the outside does and no more: a file added twice is two files, and a reply sent twice is two replies.
Doing each thing once is the control's to prove.

Written clean, not over workrunner_adapters/rehearse_seat.py: that replay seat answers the old route's row, settle and
delivery calls, which this control does not have.

WHAT A CASE SAVES. ``matter.json``: ``{"matters": [{"id", "number", "title", "folders": [{"id", "name",
"parent_id"}], "files": [{"id", "name", "folder_id", "path", "created", "updated"}]}]}``; ``path`` is the file's
bytes in the case; a file a request never fetched has instead its ``size``, and its ``sha256`` where that is known.
Asked for bytes it has not, the case answers as for any read it did not save, and so it does for all of a matter that
says ``"listed_whole": false``.

``reads.json``: ``{"<call>": [{"args": {...}, "result": {...}, "lay": {"<argument naming a folder
or file>": ["path in the case", ...]}}]}``; the first entry whose ``args`` are all in the call's own answers it.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bench.case import Case, epoch, read_json, under
from control.ports import Attachment, Clock, FileRow, Folder, Message, PortFailed, ReadBack, Reply


class NotSaved(RuntimeError):
    """The case holds no answer to this read."""


@dataclass(frozen=True)
class Filing:
    """One paper the control really put on the matter."""

    file_id: str
    folder_id: str
    folder_path: str
    name: str
    sha256: str


@dataclass(frozen=True)
class _File:
    matter: str
    row: FileRow
    path: Path | None  # None: listed and never fetched
    sha256: str = ""  # of one never fetched, when it is known


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _iso(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


class CasePractice:
    def __init__(self, folder: Path, clock: Clock, home: Path) -> None:
        self._case, self._clock, self._kept = folder, clock, home / "filed"
        held, reads = folder / "matter.json", folder / "reads.json"
        self._matters: list[dict[str, Any]] = read_json(held)["matters"] if held.is_file() else []
        self._reads = read_json(reads) if reads.is_file() else {}
        self._folders: dict[str, dict[str, Folder]] = {str(m["id"]): self._tree(m) for m in self._matters}
        self._files = {
            str(f["id"]): self._saved_file(str(m["id"]), f) for m in self._matters for f in m.get("files") or []
        }
        self.filed: list[Filing] = []
        self.missing: list[str] = []

    @staticmethod
    def _tree(matter: dict[str, Any]) -> dict[str, Folder]:
        raw = {str(f["id"]): f for f in matter.get("folders") or []}

        def path(fid: str) -> str:
            up = str(raw[fid].get("parent_id") or "")
            return f"{path(up)}/{raw[fid]['name']}" if up else str(raw[fid]["name"])

        return {i: Folder(i, str(f["name"]), str(f.get("parent_id") or ""), path(i)) for i, f in raw.items()}

    def _saved_file(self, matter: str, f: dict[str, Any]) -> _File:
        path = under(self._case, f["path"]) if f.get("path") else None
        size = path.stat().st_size if path else int(f["size"])
        made, changed = str(f.get("created") or ""), str(f.get("updated") or f.get("created") or "")
        row = FileRow(str(f["id"]), str(f.get("folder_id") or ""), f["name"], size, "v1", made, changed)
        return _File(matter, row, path, str(f.get("sha256") or ""))

    # -- the file door ------------------------------------------------------------------------------------

    def folders(self, matter: str) -> list[Folder]:
        return list(self._on(matter).values())

    def files(self, matter: str) -> list[FileRow]:
        self._on(matter)
        return [f.row for f in self._files.values() if f.matter == matter]

    def make_folder(self, matter: str, name: str, parent_id: str) -> str:
        held = self._on(matter)
        if parent_id and parent_id not in held:
            raise PortFailed("no_such_folder")
        new = Folder(f"made-{len(held) + 1}", name, parent_id, f"{held[parent_id].path}/{name}" if parent_id else name)
        held[new.folder_id] = new
        return new.folder_id

    def add_file(self, matter: str, folder_id: str, name: str, path: Path, begun: Callable[[str], None]) -> str:
        if folder_id and folder_id not in self._on(matter):
            raise PortFailed("no_such_folder")
        now = _iso(self._clock.now())
        row = FileRow(f"filed-{len(self.filed) + 1}", folder_id, name, path.stat().st_size, "v1", now, now)
        begun(row.file_id)
        self._keep(matter, row, path)
        return row.file_id

    def add_version(self, file_id: str, base_version: str, path: Path) -> None:
        held = self._file(file_id)
        if held.row.version != base_version:
            raise PortFailed("changed")
        version = f"v{int(held.row.version[1:]) + 1}"
        row = replace(held.row, size=path.stat().st_size, version=version, updated=_iso(self._clock.now()))
        self._keep(held.matter, row, path)

    def read_back(self, file_id: str) -> ReadBack:
        held = self._file(file_id)
        sha = _sha(held.path) if held.path else held.sha256
        if not sha:
            self.missing.append("read_back")
            raise NotSaved("read_back")
        return ReadBack(sha, held.row.size, held.row.folder_id)

    def _on(self, matter: str) -> dict[str, Folder]:
        if matter not in self._folders:
            raise PortFailed("no_such_matter")
        if any(str(m["id"]) == matter and m.get("listed_whole") is False for m in self._matters):
            self.missing.append("listing")
            raise NotSaved("listing")
        return self._folders[matter]

    def _file(self, file_id: str) -> _File:
        if file_id not in self._files:
            raise PortFailed("no_such_file")
        return self._files[file_id]

    def _keep(self, matter: str, row: FileRow, source: Path) -> None:
        self._kept.mkdir(parents=True, exist_ok=True)
        path = self._kept / f"{len(self.filed) + 1:02d}-{Path(row.name).name}"
        shutil.copyfile(source, path)
        self._files[row.file_id] = _File(matter, row, path)
        folder = self._folders[matter].get(row.folder_id)
        self.filed.append(Filing(row.file_id, row.folder_id, folder.path if folder else "", row.name, _sha(path)))

    # -- the reads that lay out the work ------------------------------------------------------------------

    def cases(self, words: str) -> dict[str, Any]:
        want = words.casefold().split()
        found = [
            {k: str(m.get(k) or "") for k in ("number", "id", "title", "caption", "status")}
            for m in self._matters
            if want and all(w in f"{m.get('number')} {m.get('title')}".casefold() for w in want)
        ]
        return {"ok": True, "more": False, "matters": found}

    def pull_files(self, matter_id: str, files: dict[str, str], dest: str, partial: bool = False) -> dict[str, Any]:
        held = {f: self._files[f] for f in files if f in self._files and self._files[f].matter == matter_id}
        if any(f.path is None for f in held.values()):
            self.missing.append("pull_files")
            raise NotSaved("pull_files")
        failed = {f: "not_held" for f in files if f not in held}
        if failed and not partial:
            return {"ok": False, "error": "delivered_file_missing", "failed": failed}
        shas, made = {}, {i: f.row.created for i, f in held.items()}
        for fid, f in held.items():
            if f.path is not None:
                shutil.copyfile(f.path, Path(dest) / Path(files[fid]).name)
                shas[fid] = _sha(f.path)
        return {"ok": True, "sha256": shas, "created": made, "failed": failed}

    def page_readings(self, sha256: str, pages: list[int]) -> dict[str, Any]:
        return self._saved("page_readings", {"sha256": sha256, "pages": pages})

    def client_names(self, matter_id: str) -> dict[str, Any]:
        return self._saved("client_names", {"matter_id": matter_id})

    def lead_attorney(
        self, matter_id: str, request: str, sender: str = "", signer: str = "", thread: str = ""
    ) -> dict[str, Any]:
        args = {"matter_id": matter_id, "request": request, "sender": sender, "signer": signer, "thread": thread}
        return self._saved("lead_attorney", args)

    def library(
        self,
        kind: str,
        base_dir: str,
        examples_dir: str,
        whose: dict[str, Any] | None = None,
        forms_dir: str | None = None,
        others_dir: str | None = None,
    ) -> dict[str, Any]:
        folders = {"base_dir": base_dir, "examples_dir": examples_dir, "forms_dir": forms_dir, "others_dir": others_dir}
        return self._saved("library", {"kind": kind, "whose": whose, **folders})

    def rules(
        self,
        kind: str,
        dest: str,
        requester: str | None = None,
        whose: dict[str, Any] | None = None,
        every: bool = False,
        unread: bool = False,
    ) -> dict[str, Any]:
        args = {"kind": kind, "dest": dest, "requester": requester, "whose": whose, "every": every, "unread": unread}
        return self._saved("rules", args)

    def voice(self, kind: str, whose: dict[str, Any], dest: str) -> dict[str, Any]:
        return self._saved("voice", {"kind": kind, "whose": whose, "dest": dest})

    def _saved(self, call: str, args: dict[str, Any]) -> dict[str, Any]:
        for entry in self._reads.get(call) or []:
            if all(args.get(k) == v for k, v in (entry.get("args") or {}).items()):
                for arg, names in (entry.get("lay") or {}).items():
                    self._lay(args.get(arg), names)
                return dict(entry["result"])
        self.missing.append(call)
        raise NotSaved(call)

    def _lay(self, dest: str | None, names: list[str]) -> None:
        for name in names if dest else []:
            source, target = under(self._case, name), Path(str(dest))
            shutil.copyfile(source, target / source.name if target.is_dir() else target)


class CaseMail:
    def __init__(self, case: Case, clock: Clock, home: Path) -> None:
        self._case, self._clock, self._kept = case, clock, home / "sent"
        self._mailbox = str(case.mail["mailbox"]).casefold()
        rows = [case.mail["request"], *(case.mail.get("thread") or []), *(case.mail.get("later") or [])]
        self._raw = {str(m["id"]): m for m in rows}  # a thread may hold the request again
        self.sent: list[tuple[Reply, Message]] = []
        self.operator_turns: list[str] = []

    def next_arrival(self) -> float | None:
        """When the next message not yet here comes, or None when all are here."""
        now = self._clock.now()
        return min((at for m in self._raw.values() if (at := epoch(m["received_at"])) > now), default=None)

    def incoming(self, conversation_id: str | None = None) -> list[Message]:
        now = self._clock.now()
        here = [self._message(m) for m in self._raw.values() if epoch(m["received_at"]) <= now]
        here += [m for _reply, m in self.sent]
        wanted = [m for m in here if conversation_id in (None, m.conversation_id)]
        return sorted(wanted, key=lambda m: epoch(m.received_at))

    def headers(self, message_id: str) -> dict[str, str]:
        """As the case saved them; a message saved with none is one whose headers could not be read."""
        held = (self._raw.get(message_id) or {}).get("headers")
        if held is None:
            raise PortFailed("headers_not_read")
        return {str(k).casefold(): str(v) for k, v in held.items()}

    def attachment(self, message_id: str, attachment_id: str, dest: str) -> dict[str, Any]:
        here = message_id in {m.message_id for m in self.incoming()}
        files = (self._raw.get(message_id) or {}).get("attachments") or [] if here else []
        if attachment_id not in {str(i) for i in range(len(files))}:
            return {"ok": False, "error": "file_unreadable"}
        source = under(self._case.folder, files[int(attachment_id)]["path"])
        shutil.copyfile(source, dest)
        return {"ok": True, "name": Path(dest).name, "sha256": _sha(source), "bytes": source.stat().st_size}

    def send(self, reply: Reply) -> str:
        to = next((m for m in self.incoming() if m.message_id == reply.in_reply_to), None)
        if to is None or not reply.text.strip():
            raise PortFailed("request_not_found" if to is None else "empty_message")
        n = len(self.sent) + 1
        out = Message(
            message_id=f"sent-{n}",
            internet_message_id=f"sent-{n}",
            conversation_id=to.conversation_id,
            sender=self._mailbox,
            received_at=_iso(self._clock.now()),
            subject=to.subject,
            text=reply.text,
            ours=True,
            recipients=reply.to,
        )
        self._kept.mkdir(parents=True, exist_ok=True)
        (self._kept / f"{n:02d}.json").write_text(json.dumps(asdict(reply), indent=1), encoding="utf-8")
        self.sent.append((reply, out))
        return out.message_id

    def sent_lookup(self, request_id: str) -> str | None:
        return next((m.message_id for reply, m in self.sent if reply.request_id == request_id), None)

    def start_operator_turn(self, email: Message) -> None:
        """Kept, and nothing more: the bench runs no Operator turn."""
        self.operator_turns.append(email.message_id)

    def _message(self, m: dict[str, Any]) -> Message:
        files = []
        for i, a in enumerate(m.get("attachments") or []):
            path = under(self._case.folder, a["path"])
            name = str(a.get("name") or path.name)
            kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
            files.append(Attachment(str(i), name, kind, path.stat().st_size, a.get("inline") is True))
        return Message(
            message_id=str(m["id"]),
            internet_message_id=str(m.get("internet_message_id") or m["id"]),
            conversation_id=str(m.get("conversation_id") or f"conversation-{self._case.id}"),
            sender=str(m["sender"]),
            received_at=str(m["received_at"]),
            subject=str(m.get("subject") or ""),
            text=m["text"],
            ours=str(m["sender"]).casefold() == self._mailbox,
            recipients=tuple(m.get("recipients") or ()),
            attachments=tuple(files),
        )


__all__ = ["CaseMail", "CasePractice", "Filing", "NotSaved"]
