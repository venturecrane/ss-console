"""The records as code counts them: every file and page, whether it has a text layer, and what is still to read.

The Doorway's ``records`` read gives a folder holding ``manifest.json`` (laid out by the seat's driver,
which can open a PDF; the pack cannot): per file its name, its id on the matter and its pages, per page
whether it has a text layer, the path of its text and, where it has none, of its image. Nothing here reads
what a page says about whose it is: the manifest's own guesses, if it carries any, are never used. That is
the reader's to report and code's to decide (whose.py).

On an update the ``covered`` read lists the files an earlier delivery covered (by id or by name); only the
files it lacks are planned and read, so only their pages are debited.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: The plain words a firm's yes to going past its allowance is read from. Anything else is not a yes.
YES = frozenset({"yes", "y", "yes please", "approved", "go ahead"})
NO = frozenset({"no", "n", "no thanks", "no thank you", "do not", "don't", "stop"})


class RecordsError(ValueError):
    """The records folder's manifest is missing or not in the shape code reads."""


@dataclass(frozen=True)
class Page:
    file: str
    page: int
    has_text: bool
    text: str | None  # path relative to the records folder
    image: str | None
    #: A text-layer page whose ink its layer does not account for (document_deliverables/support/page_reading.py, a header line
    #: over a scanned body): it is read from its image too, its layer kept, and a value stands on either.
    also_image: bool = False

    @property
    def key(self) -> str:
        return key(self.file, self.page)


def key(file: str, page: int) -> str:
    """One page's name in code's tables: ``file#page``."""
    return f"{file}#{page}"


def _page(file: str, raw: Any) -> Page:
    if not isinstance(raw, dict) or type(raw.get("page")) is not int or raw["page"] < 1:
        raise RecordsError(f"{file}: a page without a page number")
    has_text = raw.get("has_text_layer") is True
    text, image = raw.get("text"), raw.get("image")
    if has_text and not isinstance(text, str):
        raise RecordsError(f"{file} p. {raw['page']}: a text layer with no text file")
    # A page with no text layer has an image path only when its file is itself a picture; any other page's
    # picture is rendered on request (the ``page_image`` read, picture() below).
    also = has_text and raw.get("also_image") is True
    return Page(file, raw["page"], has_text, text if has_text else None, image if isinstance(image, str) else None,
                also)  # fmt: skip


def _manifest(folder: Path) -> dict[str, Any]:
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RecordsError(f"no readable manifest.json: {exc}") from exc
    if not isinstance(manifest, dict):
        raise RecordsError("manifest.json is not an object")
    return manifest


def _paged(f: Any) -> bool:
    """A file with pages to read; a Word file (page_count 0, its text in ``text``) has none."""
    return not (isinstance(f, dict) and f.get("page_count") == 0 and not f.get("pages"))


def _listed(manifest: dict[str, Any], part: str) -> list[Any]:
    listed = manifest.get(part)
    return listed if isinstance(listed, list) else []


def words(folder: Path) -> list[dict[str, Any]]:
    """The Word files of the records: their names and the path of their text. Never paged, never counted; the
    sorter sees their opening text and code lists them in the review notes.

    The seat's driver lists them under ``documents`` (document_deliverables/support/chron_records.py); a file of ``files``
    with page_count 0 and a text is one too. Until 2026-12-12 only the second was read, so every Word file the
    driver laid out was never sorted or listed (accounting() below now holds a job on any file left out)."""
    manifest = _manifest(folder)
    given = [f for f in _listed(manifest, "files") if not _paged(f)] + _listed(manifest, "documents")
    out = []
    for f in given:
        if not isinstance(f, dict) or not isinstance(f.get("file"), str) or not isinstance(f.get("text"), str):
            continue
        file_id = f.get("file_id")
        out.append({"file": f["file"], "file_id": file_id if isinstance(file_id, str) else None, "text": f["text"]})
    return out


#: The help stop of a pulled file in no list code reads (kind.toml [stops]).
UNACCOUNTED = "records_unaccounted"


def unaccounted(folder: Path, files: list[dict[str, Any]], word_files: list[dict[str, Any]]) -> list[str]:
    """Each file the driver laid out as records or Word files that code holds in no list: [] when every one is.

    Every file the manifest names under ``files`` or ``documents`` must be a file of the records (``files``,
    which is then read or set aside with its reason, or covered by the earlier delivery) or a Word file (sorted
    and listed in the notes). One that is neither (an entry in a shape code does not read, or in no shape at all)
    would leave the chronology silently short of it, so the job holds instead (the old route's provenance gate,
    kept on the live route). Files the driver could not open and duplicates are listed by their own lists."""
    manifest = _manifest(folder)
    held = {f["file"] for f in files} | {w["file"] for w in word_files}
    out = []
    for n, f in enumerate(_listed(manifest, "files") + _listed(manifest, "documents")):
        name = f.get("file") if isinstance(f, dict) else None
        shown = name if isinstance(name, str) and name else f"entry {n + 1} with no name"
        if shown not in held:
            out.append(shown)
    return out


def duplicates(folder: Path) -> list[dict[str, Any]]:
    """Files whose bytes another file of the records already holds: ``{file, file_id, duplicate_of}``, the
    last the kept file's id. Laid out once by the driver, so never read twice."""
    listed = _manifest(folder).get("duplicates")
    return [
        {"file": d["file"], "file_id": d.get("file_id"), "duplicate_of": d.get("duplicate_of")}
        for d in (listed if isinstance(listed, list) else [])
        if isinstance(d, dict) and isinstance(d.get("file"), str)
    ]


def own_delivery(folder: Path) -> list[str]:
    """The names of the files of the chronology's own earlier delivery on the matter (an update).

    Not records: never sorted, read, counted, listed as unread or matched as a file the request names.
    Used only to number new exhibits on from the delivered ones.
    """
    listed = _manifest(folder).get("own_delivery")
    names = []
    for item in listed if isinstance(listed, list) else []:
        name = item.get("file") if isinstance(item, dict) else item
        if isinstance(name, str) and name:
            names.append(name)
    return names


#: The words of the seat's refusal of a page it cannot make a picture of (document_deliverables.support chron_pages).
UNRENDERABLE = "page_unrenderable"


def picture(ctx: Any, folder: Path, page: Page) -> tuple[bytes, str] | None:
    """A page's picture and its extension, or None when the seat refuses to render it (``shown``)."""
    got, _why = shown(ctx, folder, page)
    return got


def shown(ctx: Any, folder: Path, page: Page) -> tuple[tuple[bytes, str] | None, str]:
    """A page's picture and its extension: the file itself for a picture, else rendered by the seat on request.

    None when the seat refuses to render it (``page_unrenderable``): the page's own failure, never the
    job's. The caller leaves the page out of what it shows and records it (``unshown``); the review notes
    name it (review, 2026-12-07: the failure set the whole job aside). The second value is the seat's reason
    for the refusal, kept so a note never says a page could not be opened without why ('' when shown).
    """
    if page.image is not None:
        path = folder / page.image
    else:
        query = {"matter": ctx.inputs()["matter"], "file": page.file, "page": page.page}
        try:
            path = Path(str(ctx.read("page_image", query)["path"]))
        except Exception as exc:  # a refused read reaches the step as an error of the pipe's own type
            if UNRENDERABLE not in str(exc):
                raise
            return None, " ".join(str(exc).split())[:300]
    return (path.read_bytes(), path.suffix or ".img"), ""


def where(page: Page) -> dict[str, Any]:
    """A page as the review notes name it."""
    return {"file": page.file, "page": page.page}


def inventory(folder: Path) -> list[dict[str, Any]]:
    """Every file of the records with pages: ``{file, file_id, pages: [Page], ...}`` in the manifest's order.

    A Word file is not here (words()); an attachment of a saved email keeps its ``parent_file_id`` and
    ``page_offset`` and is cited by its own name and page.
    """
    files = _manifest(folder).get("files")
    if not isinstance(files, list):
        raise RecordsError("manifest.json lists no files")
    out = []
    for f in [f for f in files if _paged(f)]:
        name = f.get("file") if isinstance(f, dict) else None
        if not isinstance(name, str) or not name:
            raise RecordsError("a file without a name")
        pages = [_page(name, p) for p in f.get("pages") or []]
        numbers = [p.page for p in pages]
        if not pages or len(set(numbers)) != len(numbers):
            raise RecordsError(f"{name}: no pages, or a page listed twice")
        file_id = f.get("file_id")
        parent = f.get("parent_file_id")  # a PDF that came out of a saved email names the email's file
        entry = {"file": name, "file_id": file_id if isinstance(file_id, str) else None, "pages": pages}
        offset = f.get("page_offset")
        entry |= {"parent_file_id": parent if isinstance(parent, str) else None}
        out.append({**entry, "page_offset": offset if type(offset) is int else None})
    if len({f["file"] for f in out}) != len(out):
        raise RecordsError("a file name listed twice")
    return out


#: Why a file of the matter was not read, as the seat's driver names it (document_deliverables.support chron_records
#: and seat_errors ``why_not_read``). Any other word reads as ``unreadable``. Each has its sentence in the
#: kind's notes.toml (``not_read_<code>``).
NOT_READ = (
    "not_a_record_format",
    "pdf_unreadable",
    "no_pages",
    "no_space",
    "refused",
    "not_held",
    "changed_while_read",
    "not_served",
    "not_downloaded",
    "word_format_not_read",
    "word_unreadable",
    "word_reader_missing",
    "email_unreadable",
    "email_reader_missing",
    "attachment_unreadable",
    "delivered_chronology_folder",
    "unreadable",
)


def not_read(folder: Path) -> list[dict[str, Any]]:
    """The files the driver could not pull or open (manifest.json's ``not_read``), each with its reason code.

    They are never read, counted or covered; the review notes list each one.
    """
    listed = _manifest(folder).get("not_read")
    out = []
    for item in listed if isinstance(listed, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("file"), str) or not item["file"]:
            continue
        why = item.get("why", item.get("reason"))
        file_id = item.get("file_id")
        out.append(
            {
                "file": item["file"],
                "file_id": file_id if isinstance(file_id, str) else None,
                "reason": why if why in NOT_READ else "unreadable",
            }
        )
    return out


def _spaced(text: str) -> str:
    return " ".join(text.lower().replace("_", " ").replace("-", " ").split())


def named_in(ask: str, file: str) -> bool:
    """Whether a request names a file: by its whole name with its extension, or by its name without the
    extension when that is at least two words (underscores and dashes read as spaces), always as whole
    words, case aside. A one-word name ("Records", "Bills") is a word of ordinary requests and never
    names a file by itself."""
    whole = re.compile(rf"(?<![\w.]){re.escape(file.lower())}(?![\w.])")
    if whole.search(ask.lower()):
        return True
    stem = _spaced(Path(file).stem)
    if len(stem.split()) < 2:
        return False
    return re.search(rf"(?<!\w){re.escape(stem)}(?!\w)", _spaced(ask)) is not None


def covered_names(raw: Any) -> set[str]:
    """The ids or names the covered record lists."""
    listed = raw.get("covered") if isinstance(raw, dict) else raw
    if not isinstance(listed, list):
        raise RecordsError("the covered record lists no files")
    return {str(x) for x in listed if isinstance(x, (str, int))}


def to_read(files: list[dict[str, Any]], covered: set[str]) -> list[dict[str, Any]]:
    """The files an earlier delivery did not cover: matched by id where the file has one, else by name."""
    return [f for f in files if f["file"] not in covered and (f["file_id"] is None or f["file_id"] not in covered)]


def page_count(files: list[dict[str, Any]]) -> int:
    return sum(len(f["pages"]) for f in files)


def answer_is(answer: str | None) -> str | None:
    """A firm's answer to the allowance question: "yes", "no", or None for anything else (a person reads it)."""
    if answer is None:
        return None
    said = " ".join(answer.strip().lower().replace(".", " ").replace("!", " ").replace(",", " ").split())
    if said in YES:
        return "yes"
    if said in NO:
        return "no"
    return None


def text(folder: Path, page: Page) -> str:
    """A text-layer page's words."""
    if page.text is None:
        return ""
    return (folder / page.text).read_text(encoding="utf-8", errors="replace")


def as_json(page: Page) -> dict[str, Any]:
    out = {"file": page.file, "page": page.page, "has_text": page.has_text, "text": page.text, "image": page.image}
    return out | ({"also_image": True} if page.also_image else {})


def from_json(raw: dict[str, Any]) -> Page:
    return Page(str(raw["file"]), int(raw["page"]), bool(raw["has_text"]), raw.get("text"), raw.get("image"),
                raw.get("also_image") is True)  # fmt: skip
