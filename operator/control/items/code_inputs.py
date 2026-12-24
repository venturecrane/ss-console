"""What the code rows read of one request, beside control/items/reasoning_inputs.py (which says where each thing lies).

WHAT THIS ADDS TO THE BUILD RECORD (``build.json``), written by whatever lays the starting copy and builds exhibits:

    {"files": [{"name", "exhibit": false, "starting": <path of the example it was laid from>, "examples", "base"}, ...],
     "cover": {"path": <a PDF in the row's library>, "page": 1, "mark": "A"}}

``starting`` is the one example the document began as. ``cover`` is the firm's own exhibit cover, with the mark it
bears there; absent when the shelf holds none. Paths are under the row home.

WHAT IT READS OF THE RESULT, for each entry of ``files``:

    revises, base_sha256   a new version: the live file's id, and the sha256 of the copy it was made from
    folder                 of a new file: {"id"} | {"path"} | {"same_as": <file id>}, with "asked": <the thread's own
                           words> when the thread names the folder
    copy_asked             the thread's own words asking for a copy, when the file is one
"""

from __future__ import annotations

import json
import re
import unicodedata
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

from control.checklist import Property
from control.checklist_run import Ctx, Fault, Filed, Found
from control.coordinator.limits import CORRECTION
from control.items import reasoning_inputs as given
from control.pack import Pack
from control.ports import FileRow
from records_contract import file_marks, safe_xml

#: The code of an authored file nothing can be read from.
NO_UNITS = "no_readable_units"
#: A finding about the reply has this place and no file (:func:`control.items.code_result.changed_elsewhere`).
IN_REPLY = "reply"
#: Fewer words than this quoted from the thread show nothing.
LEAST_QUOTED = 3


@dataclass(frozen=True)
class Piece:
    """One file of the result: the lead's entry, its bytes' record, and what the build record says of it."""

    entry: Mapping[str, Any]
    filed: Filed
    paper: given.Paper
    pack: Pack

    @property
    def name(self) -> str:
        return self.filed.name

    @property
    def revises(self) -> str:
        return str(self.entry.get("revises") or "")

    def data(self) -> bytes:
        return self.filed.path.read_bytes()


def pieces(ctx: Ctx) -> list[Piece]:
    """Every file that can be read; one that cannot is ``result_form``'s to send back."""
    entries = ctx.result.get("files")
    listed = entries if isinstance(entries, list) else []
    rows = zip(listed, ctx.files, given.papers(ctx), strict=True)
    return [Piece(e if isinstance(e, dict) else {}, f, p, given.pack(ctx)) for e, f, p in rows if f.sha256]


def drafted(ctx: Ctx) -> list[Piece]:
    return [p for p in pieces(ctx) if not p.paper.exhibit]


def record(ctx: Ctx) -> dict[str, Any]:
    """The build record, whole. Read by ``given.papers`` first, which faults on one that is not in form."""
    try:
        said = json.loads((ctx.row_home / "build.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Fault("unreadable:build_record") from None
    return said if isinstance(said, dict) else {}


def built(ctx: Ctx) -> dict[str, dict[str, Any]]:
    return {str(e.get("name")): e for e in record(ctx).get("files") or [] if isinstance(e, dict)}


def under(home: Path, said: Any) -> Path:
    path = (home / str(said)).resolve()
    if not path.is_relative_to(home.resolve()) or not path.is_file():
        raise Fault("build_record_names_no_file")
    return path


def corrects(ctx: Ctx) -> bool:
    """Whether the request is SMD's own word that delivered work is wrong: it is put right and nobody is written to."""
    return ctx.row.get("origin") == CORRECTION


def asks_firm(ctx: Ctx) -> bool:
    """Whether the result is the one question a request may put to the firm: it then ends as asked, with nothing filed
    or done (the coordinator refuses any other). That its money has run out, the row does not say."""
    said = ctx.result.get("asks_firm") is True and bool(ctx.reply.strip())
    return said and not ctx.result.get("files") and not ctx.acts and not corrects(ctx)


def matter_id(ctx: Ctx) -> str:
    return str(ctx.result.get("matter_id") or ctx.row.get("matter_id") or "")


def live(ctx: Ctx) -> dict[str, FileRow]:
    """The matter's files as they are now, by id."""
    return {f.file_id: f for f in ctx.ports.practice.files(matter_id(ctx))}


# -- outcomes --------------------------------------------------------------------------------------------------


def all_of(broken: Iterable[Found]) -> list[Found]:
    """What a row says: each thing that is wrong, or that it holds."""
    return list(broken) or [Found("met")]


def unread(row: Property, name: str) -> Found:
    """An authored file nothing can be read from is never met: not verified where the row may say so, else sent back."""
    why = "Nothing can be read from this file, so it was not checked. Give it as a Word file or a PDF with text."
    if NO_UNITS in row.not_verified_when:
        return Found("not_verified", name, NO_UNITS, name, why=why)
    return Found("broken", name, file=name, why=why)


# -- words -----------------------------------------------------------------------------------------------------


def flat(text: str) -> str:
    """Words as they are compared: letters and digits only, one space between, case and typography aside."""
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold()))


def _cells(data: bytes) -> list[tuple[str, str]]:
    """A workbook's words: its shared strings and what each sheet holds of its own."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            names = sorted(n for n in z.namelist() if re.fullmatch(r"xl/(?:sharedStrings|worksheets/[^/]+)\.xml", n))
            return [(n, " ".join(_leaves(safe_xml.parse(z.read(n))))) for n in names]
    except (zipfile.BadZipFile, safe_xml.Refused, KeyError):
        return []


def _leaves(el: safe_xml.Element) -> Iterable[str]:
    if el.text and el.text.strip():
        yield el.text.strip()
    for child in el:
        yield from _leaves(child)


def words_of(piece: Piece) -> list[tuple[str, str]]:
    """(place, words) of everything a reader sees in the file; [] when nothing can be read from it."""
    if piece.paper.paras:
        return [(p.place, p.text) for p in piece.paper.paras]
    data = piece.data()
    if data[:5] == b"%PDF-":
        read = [(f"page {n}", t) for n, t in enumerate(piece.pack.page_texts(data) or [], 1)]
    elif zipfile.is_zipfile(BytesIO(data)):
        read = _cells(data)
    elif file_marks.is_office(piece.name):
        read = []
    else:
        try:
            read = [(f"line {n}", t) for n, t in enumerate(data.decode("utf-8").splitlines(), 1)]
        except UnicodeDecodeError:
            read = []
    return [(place, text) for place, text in read if given.words_on(text)]


# -- the thread ------------------------------------------------------------------------------------------------


def later(ctx: Ctx) -> list[dict[str, Any]]:
    """The messages the lead was laid after it took the request (``thread/after-claim.json``)."""
    path = ctx.row_home / "thread" / "after-claim.json"
    if not path.is_file():
        return []
    try:
        said = json.loads(path.read_text(encoding="utf-8"))["messages"]
    except (OSError, ValueError, KeyError, TypeError):
        raise Fault("unreadable:thread") from None
    return [m for m in said or [] if isinstance(m, dict)]


def thread_says(ctx: Ctx, quote: Any) -> bool:
    """Whether these are words of the thread, enough of them to mean something."""
    want = flat(quote) if isinstance(quote, str) else ""
    if len(want.split()) < LEAST_QUOTED:
        return False
    said = [m.text for m in given.thread(ctx)] + [str(m.get("text") or "") for m in later(ctx)]
    return any(f" {want} " in f" {flat(t)} " for t in said)


__all__ = [
    "IN_REPLY",
    "NO_UNITS",
    "Piece",
    "all_of",
    "asks_firm",
    "built",
    "corrects",
    "drafted",
    "flat",
    "later",
    "live",
    "matter_id",
    "pieces",
    "record",
    "thread_says",
    "under",
    "unread",
    "words_of",
]
