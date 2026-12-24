"""Work that is not a document: what each act is done to, and that it was done.

One entry of the result's ``acts``:

    {"do": "move_file",   "file_id", "sha256", "to": <folder id>}
    {"do": "rename_file", "file_id", "sha256", "to": <new name>}
    {"do": "make_folder", "parent_id": <folder id, "" for the top>, "to": <its name>}
    {"do": "send_file",   "file_id", "sha256"}      # with the request's one reply

``sha256`` is of the file when the act was decided, so the file acted on is the one that was looked at.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from control.checklist import Property
from control.checklist_run import Ctx, Fault, Found
from control.items import code_inputs as code
from control.ports import FileRow, Folder

Act = Mapping[str, Any]


class _Matter:
    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        self.files: dict[str, FileRow] = code.live(ctx)
        self.folders: dict[str, Folder] = {f.folder_id: f for f in ctx.ports.practice.folders(code.matter_id(ctx))}

    def named(self, act: Act) -> list[Folder]:
        want, up = str(act.get("to") or "").casefold(), str(act.get("parent_id") or "")
        return [f for f in self.folders.values() if f.parent_id == up and f.name.casefold() == want]


def _said(act: Act) -> str:
    """The same act keeps its item from one attempt to the next."""
    return " ".join(str(act.get(k) or "") for k in ("do", "file_id", "parent_id", "to")).strip() or "act"


# -- before ----------------------------------------------------------------------------------------------------


def _file_there(m: _Matter, act: Act) -> str:
    held = m.files.get(str(act.get("file_id") or ""))
    if held is None:
        return "The file it is done to is not on the matter."
    if m.ctx.ports.practice.read_back(held.file_id).sha256 != act.get("sha256"):
        return f"{held.name} is not the file that was looked at: it has changed, or its sha256 was not given."
    return ""


def _may_move(m: _Matter, act: Act) -> str:
    to = str(act.get("to") or "")
    if to not in m.folders:
        return "The folder it goes to is not on the matter."
    held = m.files.get(str(act.get("file_id") or ""))
    return "The file is already in that folder." if held and held.folder_id == to else _file_there(m, act)


def _may_rename(m: _Matter, act: Act) -> str:
    to = str(act.get("to") or "")
    held = m.files.get(str(act.get("file_id") or ""))
    beside = [f for f in m.files.values() if held and f.folder_id == held.folder_id and f is not held]
    if not to.strip():
        return "It gives no new name."
    return f"The folder already has {to}." if any(f.name.casefold() == to.casefold() for f in beside) \
        else _file_there(m, act)  # fmt: skip


def _may_make(m: _Matter, act: Act) -> str:
    up = str(act.get("parent_id") or "")
    if not str(act.get("to") or "").strip():
        return "It gives the folder no name."
    if up and up not in m.folders:
        return "The folder it is made in is not on the matter."
    return "That folder is already there." if m.named(act) else ""


_BEFORE: dict[str, Callable[[_Matter, Act], str]] = {
    "move_file": _may_move,
    "rename_file": _may_rename,
    "make_folder": _may_make,
    "send_file": _file_there,
}


def target_is_one(ctx: Ctx, row: Property) -> list[Found]:
    """Every act is known, is done to one thing that is there, and is listed once."""
    matter, out, seen = _Matter(ctx), [], set[str]()
    for act in ctx.acts:
        may = _BEFORE.get(str(act.get("do"))) if isinstance(act, dict) else None
        item = _said(act) if isinstance(act, dict) else "act"
        why = may(matter, act) if may else f"The acts are: {', '.join(sorted(_BEFORE))}."
        why = why or ("It is listed twice." if item in seen else "")
        seen.add(item)
        if why:
            out.append(Found("broken", item, place="acts", why=why))
    return code.all_of(out)


# -- after -----------------------------------------------------------------------------------------------------


def _is_at(m: _Matter, act: Act) -> str:
    got = m.ctx.ports.practice.read_back(str(act["file_id"]))
    if got.sha256 != act.get("sha256"):
        return "The file's bytes are not the ones it had."
    return "" if got.folder_id == act.get("to") else "The file is not in the folder it was to go to."


def _is_named(m: _Matter, act: Act) -> str:
    held = m.files.get(str(act["file_id"]))
    if held is None or m.ctx.ports.practice.read_back(held.file_id).sha256 != act.get("sha256"):
        return "The file is not there as it was."
    return "" if held.name == act.get("to") else "The file does not have its new name."


def _is_made(m: _Matter, act: Act) -> str:
    found = len(m.named(act))
    return "" if found == 1 else f"The folder is there {found} times."


def _is_sent(m: _Matter, act: Act) -> str:
    """The mailbox gives an attachment's name and size, never its bytes."""
    request = str(m.ctx.row.get("request_id") or "")
    if not request:
        raise Fault("no_request_id")
    sent = m.ctx.ports.mail.sent_lookup(request)
    held = m.files.get(str(act["file_id"]))
    if sent is None or held is None:
        return "No reply with the file was sent."
    letter = next((x for x in m.ctx.ports.mail.incoming() if x.message_id == sent), None)
    carried = {(a.name, a.size) for a in letter.attachments} if letter else set()
    return "" if (held.name, held.size) in carried else "The reply sent does not carry the file."


_AFTER: dict[str, Callable[[_Matter, Act], str]] = {
    "move_file": _is_at,
    "rename_file": _is_named,
    "make_folder": _is_made,
    "send_file": _is_sent,
}


def read_back(ctx: Ctx, row: Property) -> list[Found]:
    """Each act against the matter as it is now. An act not known here was never seen done."""
    matter, out = _Matter(ctx), []
    for act in ctx.acts:
        done = _AFTER.get(str(act.get("do"))) if isinstance(act, dict) else None
        why = done(matter, act) if done else "Nothing reads this act back."
        if why:
            out.append(Found("broken", _said(act) if isinstance(act, dict) else "act", place="acts", why=why))
    return code.all_of(out)


__all__ = ["read_back", "target_is_one"]
