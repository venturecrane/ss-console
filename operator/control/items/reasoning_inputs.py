"""What a reasoning row reads of one request, from its row home. The one place that knows where each thing lies.

    inputs/request/*.txt     the request and its thread
    thread/after-claim.json  {"messages": [{"sender", "received_at", "text"}]}, what came in after the request was taken
    inputs/profile.json      the User Profile lines served to this request (corrections ``Line``, a list of objects)
    prepared/index.json      the matter's files; a walled one is never read
    prepared/<text>          a file's page texts, each under its "=== <file> | page <n> ===" head
    prepared/record.json     the matter's typed fields
    pages/<file id>/<n>.txt  a page read later, under the same head. A page headed any other way is the lead's own
                             reading of it and is no evidence
    case-files/files/<file id> <name>   the files as fetched: where the picture of a page with no text is made from
    build.json               the build record:
        {"files": [{"name", "exhibit": false, "base": <path of the blank form>, "examples": [<paths>]},
                   {"name", "exhibit": true, "sha256", "mark", "pages"}]}
                             paths are under the row home. An exhibit is one only while its bytes are those recorded;
                             a file the record does not name is read as drafted, which reads more, never less

The request's row carries ``checker``: {"model_key", "read_usd", "wall_s"}, the first reader and one read's limits.

What must be there and is not is a Fault: the control could not do its part, and the work is never passed for it.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from control.asking import label
from control.checklist_run import Ctx, Fault, Filed
from control.corrections import Line
from control.pack import Pack, load
from control.ports import Limit
from control.supervisor_word import word
from workrunner_adapters.check_questions import Material

REPLY = "the reply"
_HEAD = re.compile(r"^=== (?P<file>.+) \| page (?P<page>\d+) ===[ \t]*$", re.M)
_PICTURES = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".heic"})
#: Fewer letters and digits than this on a page is no text: the page is a picture.
_LEAST = 3


def words_on(text: str) -> bool:
    return sum(c.isalnum() for c in text) >= _LEAST


def _json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Fault(f"unreadable:{what}") from None


def pack(ctx: Ctx) -> Pack:
    """What this request's trade knows (control/pack.py)."""
    return load(ctx.row.get("pack"))


# -- the reader ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Reader:
    model_key: str
    limit: Limit
    pack: str  # its name, for a plant made from the ask alone


def reader(ctx: Ctx) -> Reader:
    said = ctx.row.get("checker")
    try:
        key, usd, wall = said["model_key"], float(said["read_usd"]), float(said["wall_s"])  # type: ignore[index]
    except (TypeError, KeyError, ValueError):
        raise Fault("no_checker_settings") from None
    if not isinstance(key, str) or not key or usd <= 0 or wall <= 0:
        raise Fault("no_checker_settings")
    return Reader(key, Limit(usd=usd, wall_s=wall, rounds=1), str(ctx.row.get("pack") or ""))


# -- papers ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Para:
    """One paragraph, or one table row said with its headings."""

    file: str
    place: str
    text: str

    @property
    def label(self) -> str:
        return label(self.file, self.place)


def paras(name: str, data: bytes) -> tuple[Para, ...]:
    """The words alone of a Word file, where no pack is at hand: a table's cells each stand for themselves."""
    doc = word(data)
    said = doc.words() if doc is not None else []
    return tuple(Para(name, place, " ".join(text.split())) for place, text in said if words_on(text))


def read_paras(by: Pack, name: str, data: bytes) -> tuple[Para, ...]:
    """Every paragraph with words, headers, footers and notes included; none when it is no Word file."""
    read = by.paragraphs(data)
    if read is None:
        return ()
    rows = {n: r for r in by.table_rows(data) for n in r.paragraphs}
    out: list[Para] = []
    done: set[tuple[int, int]] = set()
    for p in read:
        row = rows.get(p.n) if p.part == "body" else None
        if row is not None:
            if (row.table, row.row) in done:
                continue
            done.add((row.table, row.row))
            place, text = f"table {row.table} row {row.row}", row.text
        else:
            place, text = f"P{p.n}" if p.part == "body" else f"{p.part} P{p.n}", p.text
        if words_on(text):
            out.append(Para(name, place, " ".join(text.split())))
    return tuple(out)


@dataclass(frozen=True)
class Paper:
    """One file of the result, with what the build record says of it."""

    name: str
    path: Path
    exhibit: bool = False
    mark: str = ""
    pages: int = 0  # of an exhibit; 0 when not recorded
    base: Path | None = None
    examples: tuple[Path, ...] = ()
    paras: tuple[Para, ...] = ()


def _under(home: Path, said: Any) -> Path:
    path = (home / str(said)).resolve()
    if not path.is_relative_to(home.resolve()) or not path.is_file():
        raise Fault("build_record_names_no_file")
    return path


def _paper(by: Pack, home: Path, filed: Filed, built: Mapping[str, Any]) -> Paper:
    data = filed.path.read_bytes() if filed.sha256 else b""
    read = read_paras(by, filed.name, data)
    if by.exhibit(built, filed.sha256):
        pages = built.get("pages")
        return Paper(filed.name, filed.path, True, str(built.get("mark") or ""), pages if type(pages) is int else 0,
                     paras=read)  # fmt: skip
    base = _under(home, built["base"]) if built.get("base") else None
    shelf = tuple(_under(home, p) for p in built.get("examples") or [])
    return Paper(filed.name, filed.path, base=base, examples=shelf, paras=read)


def papers(ctx: Ctx) -> tuple[Paper, ...]:
    if not ctx.files:
        return ()
    said = _json(ctx.row_home / "build.json", "build_record")
    entries = said.get("files") if isinstance(said, dict) else None
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise Fault("unreadable:build_record")
    built = {str(e.get("name")): e for e in entries}
    by = pack(ctx)
    return tuple(_paper(by, ctx.row_home, f, built.get(f.name, {})) for f in ctx.files)


def drafted(ctx: Ctx) -> list[Paper]:
    return [p for p in papers(ctx) if not p.exhibit]


def reply(ctx: Ctx) -> tuple[Para, ...]:
    return (Para("", REPLY, ctx.reply),) if ctx.reply.strip() else ()


# -- what the work answers -------------------------------------------------------------------------------------


def thread(ctx: Ctx) -> list[Material]:
    """The request and its thread, whole, with what came in after the request was taken."""
    folder = ctx.row_home / "inputs" / "request"
    found = [(p.name, p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.txt"))] if folder.is_dir() else []
    out = [Material("text", label("the request", name), text) for name, text in found if text.strip()]
    if not out:
        raise Fault("no_request_text")
    return [*out, *_later(ctx.row_home / "thread" / "after-claim.json")]


def _later(path: Path) -> list[Material]:
    if not path.is_file():
        return []
    got = _json(path, "thread")
    messages = got.get("messages") if isinstance(got, dict) else None
    if not isinstance(messages, list) or not all(isinstance(m, dict) for m in messages):
        raise Fault("unreadable:thread")
    said = [
        (f"From: {m.get('sender')}\nReceived: {m.get('received_at')}\n\n", str(m.get("text") or "")) for m in messages
    ]
    return [
        Material("text", label("the request", f"later message {n}"), head + text)
        for n, (head, text) in enumerate(said, 1)
        if text.strip()
    ]


def typed(ctx: Ctx) -> list[Material]:
    path = ctx.row_home / "prepared" / "record.json"
    return [Material("text", "the matter's typed fields", path.read_text(encoding="utf-8"))] if path.is_file() else []


def served(ctx: Ctx) -> list[Line]:
    """The profile lines as they were served to this request; a list that was not kept is never "no lines"."""
    said = _json(ctx.row_home / "inputs" / "profile.json", "profile_lines")
    try:
        lines = [Line(int(s["number"]), s["entry_id"], s["text"], s.get("person"), s["stated_on"]) for s in said]
    except (TypeError, KeyError, ValueError):
        raise Fault("unreadable:profile_lines") from None
    ids, numbers = {ln.entry_id for ln in lines}, {ln.number for ln in lines}
    if not len(ids) == len(numbers) == len(lines) or not all(isinstance(i, str) and i for i in ids):
        raise Fault("unreadable:profile_lines")
    return lines


# -- the matter ------------------------------------------------------------------------------------------------

At = tuple[str, int]  # a file's name and a page of it, from 1


@dataclass(frozen=True)
class Matter:
    pages: dict[At, str]  # only pages with text
    names: dict[str, str]  # every name and id a file goes by, to its name
    fetched: dict[str, Path] = field(default_factory=dict)  # by name

    @property
    def readable(self) -> bool:
        """Whether anyone could read a page of it, as text or as a picture."""
        return bool(self.pages) or any(p.suffix.lower() in _PICTURES for p in self.fetched.values())

    def material(self, at: At) -> Material | None:
        """A page as its text; one with none, as its picture; None when there is neither."""
        if at in self.pages:
            return Material("text", label(at[0], f"page {at[1]}"), self.pages[at])
        path = self.fetched.get(at[0])
        return picture(at[0], path, at[1]) if path else None


def picture(name: str, path: Path, page: int) -> Material | None:
    """One page as its picture: ``text`` is ``<path>#page=<n>`` for whoever renders it. Its sha is of the file's own
    bytes, so the same page is the same ask wherever it lies and however it is drawn."""
    if path.suffix.lower() not in _PICTURES:
        return None
    at = label(name, f"page {page}")
    said = f"picture\0{at}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\0{page}"
    return Material("picture", at, f"{path}#page={page}", sha=hashlib.sha256(said.encode()).hexdigest())


def _split(text: str) -> Iterable[tuple[str, int, str]]:
    heads = list(_HEAD.finditer(text))
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        yield h["file"], int(h["page"]), text[h.end() : end].strip("\n")


def matter(ctx: Ctx) -> Matter:
    home, pages, names = ctx.row_home, {}, {}
    walled: set[str] = set()
    index = home / "prepared" / "index.json"
    entries = _json(index, "matter_index").get("files") or [] if index.is_file() else []
    for e in entries:
        name, file_id = str(e.get("name") or ""), str(e.get("file_id") or "")
        if e.get("walled"):
            walled |= {name, file_id} - {""}
            continue
        names |= {k: name for k in (name, file_id) if k}
        path = home / "prepared" / str(e.get("text") or "")
        if e.get("text") and path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            pages |= {(name, n): said for own, n, said in _split(text) if own == name and words_on(said)}
    for path in sorted((home / "pages").glob("*/*.txt")):
        text, file_id = path.read_text(encoding="utf-8", errors="replace"), path.parent.name
        if not (head := _HEAD.match(text)) or {file_id, head["file"]} & walled:
            continue
        name = names.setdefault(file_id, names.get(head["file"], head["file"]))
        names.setdefault(name, name)
        said = text[head.end() :].strip("\n")
        if words_on(said):
            pages.setdefault((name, int(head["page"])), said)
    fetched = {}
    for path in sorted((home / "case-files" / "files").glob("* *")):
        file_id, _, own = path.name.partition(" ")
        if not {file_id, own} & walled:
            name = names.setdefault(file_id, names.get(own, own))
            names.setdefault(name, name)
            fetched[name] = path
    return Matter(pages, names, fetched)


__all__ = [
    "REPLY",
    "At",
    "Matter",
    "Paper",
    "Para",
    "Reader",
    "drafted",
    "matter",
    "pack",
    "papers",
    "paras",
    "picture",
    "read_paras",
    "reader",
    "reply",
    "served",
    "thread",
    "typed",
    "words_on",
]
