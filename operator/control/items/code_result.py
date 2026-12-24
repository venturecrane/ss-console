"""The result itself: its form, what it was made from, where it goes, and what its reply names."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from control.checklist import Property
from control.checklist_run import Ctx, Fault, Found
from control.items import code_inputs as code
from control.items import reasoning_inputs as given
from control.ports import FileRow, Folder

#: What a result can be: papers to file (new ones, new versions or both), or an answer or acts with none.
PAPERS, NO_PAPERS = frozenset({"new_document", "revision"}), frozenset({"answer", "acts"})


# -- the thread has not moved ----------------------------------------------------------------------------------


def _when(said: str) -> datetime:
    try:
        at = datetime.fromisoformat(said)
    except ValueError:
        raise Fault("unreadable:message_time") from None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def no_new_message(ctx: Ctx, row: Property) -> list[Found]:
    """Against the newest message the lead was laid, or when the request was taken. The mailbox is asked now."""
    ids = ctx.row.get("conversation_ids") or [ctx.row.get("conversation_id")]
    seen = [str(m.get("received_at") or "") for m in code.later(ctx)] + [str(ctx.row.get("claimed_at") or "")]
    times = [_when(s) for s in seen if s]
    if not all(ids) or not times:
        raise Fault("no_conversation")
    since = max(times)
    new = [m for i in ids for m in ctx.ports.mail.incoming(str(i)) if not m.ours and _when(m.received_at) > since]
    why = "This came in after the thread was last read. Read it, and do what the thread asks now."
    return code.all_of(Found("broken", m.message_id, place="thread", why=why) for m in new)


# -- form ------------------------------------------------------------------------------------------------------


def _form_faults(ctx: Ctx) -> Iterator[tuple[str, str]]:
    form, files = ctx.result.get("form"), ctx.result.get("files")
    if not isinstance(form, str) or form not in PAPERS | NO_PAPERS:
        yield "form", f"The result's form is not one of: {', '.join(sorted(PAPERS | NO_PAPERS))}."
    elif (form in PAPERS) != bool(files):
        yield "files", "Papers to file are named in files, and an answer or an act names none there."
    if files is not None and (not isinstance(files, list) or not all(isinstance(f, dict) for f in files)):
        yield "files", "files is not a list of entries."
    if form == "acts" and not ctx.acts:
        yield "acts", "The result says it is acts and lists none."
    if not code.matter_id(ctx) and form in PAPERS | {"acts"}:
        yield "matter", "The result has no matter."
    if code.corrects(ctx):  # of SMD's own finding: nobody asked, so nobody is written to
        if ctx.reply.strip():
            yield "message", "Nobody is written to about a correction, so the result has no reply."
    elif not ctx.reply.strip():
        yield "message", "The result has no reply."
    if ctx.result.get("asks_firm") and not code.asks_firm(ctx):
        yield "asks_firm", "A question to the firm goes alone: a reply, with no file and no act."


def _file_faults(ctx: Ctx) -> Iterator[tuple[str, str]]:
    names: set[str] = set()
    for f in ctx.files:
        if not f.sha256:
            yield f.name, "This file cannot be read at the path given."
        elif not f.path.resolve().is_relative_to(ctx.row_home.resolve()):
            yield f.name, "This file is outside the request's own folder."
        elif not f.path.stat().st_size:
            yield f.name, "This file is empty."
        if Path(f.name).name != f.name or not Path(f.name).suffix:
            yield f.name, "A file is named without a folder and with its type."
        if f.name.casefold() in names:
            yield f.name, "Two files have this name."
        names.add(f.name.casefold())


def result_form(ctx: Ctx, row: Property) -> list[Found]:
    if not ctx.result:
        return [Found("broken", "result", why="result.json is missing or is not JSON.")]
    out = [Found("broken", item, why=why) for item, why in _form_faults(ctx)]
    return code.all_of(out + [Found("broken", name, file=name, why=why) for name, why in _file_faults(ctx)])


# -- a revision ------------------------------------------------------------------------------------------------


def _revision(ctx: Ctx, p: code.Piece, live: Mapping[str, FileRow]) -> str:
    base = str(p.entry.get("base_sha256") or "")
    held = live.get(p.revises)
    if held is None:
        return "The file it says it revises is not on the matter."
    if Path(held.name).suffix.casefold() != Path(p.name).suffix.casefold():
        return f"A version of {held.name} is the same type of file."
    if not base:
        return "It does not say which copy of the live file it was made from."
    if ctx.ports.practice.read_back(p.revises).sha256 != base:
        return f"{held.name} has changed since this was made from it. Start from the copy that is there now."
    return "It is the live file with nothing changed." if p.filed.sha256 == base else ""


def revision_base(ctx: Ctx, row: Property) -> list[Found]:
    """A new version against the live file read back now; and no new file under a live file's own name."""
    made = code.pieces(ctx)
    live = code.live(ctx) if made else {}
    names = {f.name.casefold(): f.name for f in live.values()}
    out = []
    for p in made:
        why = _revision(ctx, p, live) if p.revises else ""
        if not p.revises and not p.paper.exhibit and p.name.casefold() in names:
            if not code.thread_says(ctx, p.entry.get("copy_asked")):
                why = "The matter has a file of this name. File this as its new version, or say what it is by its name."
        if why:
            out.append(Found("broken", p.name, file=p.name, why=why))
    if ctx.result.get("form") == "revision" and not any(p.revises for p in made):
        out.append(Found("broken", "form", why="The result says it is a revision and no file says what it revises."))
    return code.all_of(out)


# -- only what was sent back changed ---------------------------------------------------------------------------


def _named(finding: Mapping[str, Any], file: str) -> bool:
    return finding.get("file") == file


def _open_wide(findings: Sequence[Mapping[str, Any]]) -> bool:
    """A finding about the work as a whole (something the thread asked for is missing) names no file and no place."""
    return any(not f.get("file") and not f.get("place") and f.get("counted", True) for f in findings)


def _may_change(p: given.Para, findings: Sequence[Mapping[str, Any]]) -> bool:
    """At a place a finding named, or saying the words it quoted: the same wrong words may stand twice."""
    for f in findings:
        quote = code.flat(str(f.get("quote") or ""))
        if f.get("place") == p.place or (quote and f" {quote} " in f" {code.flat(p.text)} "):
            return True
    return False


def _moved(was: Sequence[given.Para], now: Sequence[given.Para], findings: Sequence[Mapping[str, Any]]
           ) -> list[given.Para]:  # fmt: skip
    """Each paragraph changed, taken out or put in that no finding is about. One put in beside a faulted place is
    part of the fix."""
    a, b = [code.flat(p.text) for p in was], [code.flat(p.text) for p in now]
    out: list[given.Para] = []
    for tag, i, i2, j, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        beside = [p for p in was[max(i - 1, 0) : i2 + 1] if _may_change(p, findings)]
        if tag == "insert":
            out += [] if beside else now[j:j2]
        else:
            out += [p for p in was[i:i2] if not _may_change(p, findings)]
    return out


def changed_elsewhere(ctx: Ctx, row: Property) -> list[Found]:
    """The files as they were sent back against the files now, by their words. A file that is no Word file is one
    place."""
    if ctx.sent is None or _open_wide(ctx.sent_back):
        return [Found("met")]
    before = {p.name: p for p in ctx.sent.iterdir()}
    now = {Path(p.name).name: p for p in code.pieces(ctx)}
    whole = {str(f.get("file")) for f in ctx.sent_back if f.get("file") and not f.get("place")}
    same = {hashlib.sha256(b.read_bytes()).hexdigest() for b in before.values()}
    out = []
    for name, p in now.items():
        if name not in before:
            if p.filed.sha256 not in same and not whole:
                out.append(Found("broken", name, file=name, why="This file was not there and nothing asked for it."))
        elif name not in whole:
            out += _changed(p, before[name], [f for f in ctx.sent_back if _named(f, name)])
    kept = {p.filed.sha256 for p in now.values()}
    gone = [n for n in before if n not in now and n not in whole and _sha(before[n]) not in kept]
    out += [Found("broken", n, file=n, why="This file was there and nothing asked for it to go.") for n in gone]
    return code.all_of(out)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _changed(p: code.Piece, before: Path, findings: Sequence[Mapping[str, Any]]) -> list[Found]:
    if p.filed.sha256 == _sha(before):
        return []
    was = given.read_paras(p.pack, p.name, before.read_bytes())
    if not was or not p.paper.paras:
        return [] if findings else [Found("broken", p.name, file=p.name, why="This file changed and nothing asked it.")]
    moved = _moved(was, p.paper.paras, findings)
    if not moved:
        return []
    places = ", ".join(m.place for m in moved[:12])
    why = f"Changed, and nothing sent back was about it: {places}. Put back what was there, or say why it changed."
    return [Found("broken", p.name, file=p.name, place=moved[0].place, quote=moved[0].text, why=why)]


# -- where a new file goes -------------------------------------------------------------------------------------


def _new(ctx: Ctx) -> list[code.Piece]:
    return [p for p in code.pieces(ctx) if not p.revises]


def not_already_held(ctx: Ctx, row: Property) -> list[Found]:
    """By its bytes against every live file of its size, and by its words against every Word file fetched. An exhibit
    is a copy by its nature."""
    made = [p for p in _new(ctx) if not p.paper.exhibit and not code.thread_says(ctx, p.entry.get("copy_asked"))]
    if not made:
        return [Found("met")]
    live = code.live(ctx)
    fetched = {i: path for i, path in _fetched(ctx.row_home) if i in live}
    out = []
    for p in made:
        size = p.filed.path.stat().st_size
        alike = (f for f in live.values() if f.size == size)
        same = next((f.name for f in alike if ctx.ports.practice.read_back(f.file_id).sha256 == p.filed.sha256), "")
        said = [code.flat(x.text) for x in p.paper.paras]
        for i, path in fetched.items() if said and not same else ():
            if [code.flat(x.text) for x in given.read_paras(p.pack, path.name, path.read_bytes())] == said:
                same = live[i].name
        if same:
            why = f"The matter already holds this, as {same}. File what the thread asks for, not a copy."
            out.append(Found("broken", p.name, file=p.name, why=why))
    return code.all_of(out)


def _fetched(home: Path) -> Iterator[tuple[str, Path]]:
    folder = home / "case-files" / "files"
    for path in sorted(folder.glob("* *")) if folder.is_dir() else ():
        yield path.name.partition(" ")[0], path


def _stem(name: str) -> str:
    return code.flat(Path(name).stem)


def _family(name: str) -> str:
    """A name without the version, date or number at its end."""
    words = _stem(name).split()
    while len(words) > 1 and any(c.isdigit() for c in words[-1]):
        words.pop()
    return " ".join(words)


def _earlier(ctx: Ctx, p: code.Piece, live: Mapping[str, FileRow]) -> set[str]:
    """The folders a new file may go in: its earlier copy's, else the thread's earlier delivery's; none when neither
    is there. Copies under a like name count only when they all lie in one folder."""
    copies = {f.folder_id for f in live.values() if _stem(f.name) == _stem(p.name)}
    alike = {f.folder_id for f in live.values() if _family(f.name) == _family(p.name)}
    given_out = ctx.row.get("delivered") or []
    delivered = {live[i].folder_id for d in given_out if isinstance(d, dict) and (i := str(d.get("file_id"))) in live}
    return copies or (alike if len(alike) == 1 else set()) or delivered


def _target(said: Mapping[str, Any], folders: Mapping[str, Folder], live: Mapping[str, FileRow]) -> tuple[str, str]:
    """(the folder's id, "" for one to be made; what is wrong)."""
    if len(keys := {"id", "path", "same_as"} & set(said)) != 1:
        return "", "It does not say which folder it goes in: one of id, path or same_as."
    key = keys.pop()
    value = str(said[key] or "")
    if key == "same_as":
        return (live[value].folder_id, "") if value in live else ("", "The file it should lie beside is not there.")
    if key == "id":
        return (value, "") if value in folders else ("", "The matter has no such folder.")
    parts = [code.flat(x) for x in value.split("/") if x.strip()]
    if not parts:
        return "", "It names no folder."
    for f in folders.values():
        if [code.flat(x) for x in f.path.split("/")] == parts:
            return f.folder_id, ""
    twin = next((f.path for f in folders.values() if code.flat(f.name) == parts[-1]), "")
    return "", f"The matter already has this folder, at {twin}." if twin else ""


def folder(ctx: Ctx, row: Property) -> list[Found]:
    """The folder the thread names (``asked``: its own words, found in the thread, that name it) wins."""
    made = _new(ctx)
    if not made:
        return [Found("met")]
    live = code.live(ctx)
    folders = {f.folder_id: f for f in ctx.ports.practice.folders(code.matter_id(ctx))}
    out = []
    for p in made:
        given_folder = p.entry.get("folder")
        said = given_folder if isinstance(given_folder, dict) else {}
        target, why = _target(said, folders, live)
        wanted = _earlier(ctx, p, live)
        asked = str(said.get("asked") or "")
        leaf = folders[target].name if target in folders else str(said.get("path") or "").rstrip("/").rpartition("/")[2]
        by_thread = bool(leaf) and code.thread_says(ctx, asked) and code.flat(leaf) in code.flat(asked)
        if by_thread and why.startswith("The matter already has"):
            why = ""  # the thread asked for one of this name here
        if not why and wanted and target not in wanted and not by_thread:
            where = ", ".join(sorted(folders[i].path if i in folders else "the top of the matter" for i in wanted))
            why = f"Its earlier copy, or what this thread was given before, is in: {where}. It goes there."
        if why:
            out.append(Found("broken", p.name, file=p.name, why=why))
    return code.all_of(out)


# -- the reply -------------------------------------------------------------------------------------------------

_COUNTED = "no one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen".split()
_COUNTED += ["seventeen", "eighteen", "nineteen", "twenty"]


def reply_names_files(ctx: Ctx, row: Property) -> list[Found]:
    """Each drafted document by its name, its type aside; the exhibits by their number, or each by its own name. A
    correction has no reply to name them in."""
    if code.corrects(ctx):
        return [Found("met")]
    said = f" {code.flat(ctx.reply)} "
    made = code.pieces(ctx)
    named = {p.name for p in made if f" {_stem(p.name)} " in said}
    out = [
        Found("broken", p.name, place=code.IN_REPLY, why=f"The reply does not name {p.name}.")
        for p in made
        if not p.paper.exhibit and p.name not in named
    ]
    exhibits = [p for p in made if p.paper.exhibit]
    if exhibits and not {p.name for p in exhibits} <= named:
        rest = said
        for p in made:  # a number in a file's name is no count of the exhibits
            rest = rest.replace(f" {_stem(p.name)} ", " ")
        n = len(exhibits)
        word = _COUNTED[n] if n < len(_COUNTED) else str(n)
        if not re.search(rf" (?:{n}|{word}) ", rest):
            why = f"The reply does not say how many exhibits there are: {n}."
            out.append(Found("broken", "exhibits", place=code.IN_REPLY, why=why))
    return code.all_of(out)


__all__ = [
    "changed_elsewhere",
    "folder",
    "no_new_message",
    "not_already_held",
    "reply_names_files",
    "result_form",
    "revision_base",
]
