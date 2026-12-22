"""The matter as every drafting run reads it: text code prepared once per job, never the raw folder.

Measured 2026-12-11 on the firm's workspace: a discovery-responses job cost a median $15.37 across 4 agent
sessions and 239 turns, because each session was handed the raw matter folder and read it again (PDFs
opened page by page, scans viewed as pictures, the same served papers found again). Code reads the matter
once per job instead, at no model cost, and every run is handed what it prepared:

- ``text/<file>.txt``: each matter file's text, page by page. Each page opens with a line naming its file and
  page (``PAGE_HEAD``). A page with no text layer is read as the seat's page store already holds it (the
  Doorway's ``file_text``, workrunner_adapters/doc_pages.py ``transcribed``); a page the store holds nothing
  for is not in the text at all, only named, with how to see it.
- ``scans/<file>.pdf``: per file, its pages with no text, cut by code (the Doorway's ``cut_pages``), so the
  page tool can point at the one picture asked for.
- ``index.json``: every file, its page count, the pages in text/ and where each page with no text is.
- ``served.txt``: every numbered request code finds in the matter's papers ("SPECIAL INTERROGATORY NO. 3:",
  "REQUEST FOR ADMISSION NO. 3."), verbatim as printed, by file and page: what a response restates.
- ``tools/page.py`` (documents/page_tool.py): the agent's way to ask for a page it was not given, by file and
  page number, served from this job's own matter (its text, or where its picture is).

The library base, the examples and the rules are read as before (they are the firm's, not the matter's).

The check is handed only what the draft cites (``cited_reads``): each page result.json names for a
statement, an exhibit or a value, as ``cited/<file>.txt``, and the cited pages with no text cut as
``cited/scans/<file>.pdf``. It never reads the whole matter again.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from records_contract import page_reading as PR

from packs.law_ca.documents.format_check import CLOSING
from workrunner.api import MAX_KEPT_BYTES, Ctx, KeptRef

#: Where each prepared file is laid out in a run's inputs folder.
TEXT = "text"
SCANS = "scans"
INDEX = "index.json"
SERVED = "served.txt"
TOOL = "tools/page.py"
CITED = "cited"
#: The hand-over's list of the matter's files it could not fetch (discovery/briefs.py NOT_READ).
NOT_READ_NAME = "_files not read.txt"
#: The line each page opens with in text/ and cited/: the file and the page, as a citation names them.
PAGE_HEAD = "=== {file} | page {page} ==="
_PAGE_HEAD = re.compile(r"^=== (?P<file>.+) \| page (?P<page>\d+) ===$", re.M)
#: A page with fewer letters and digits than this has no usable text: it is a picture. A page whose ink lies mostly
#: outside its text layer (a header line over a scan) is a picture too (records_contract.page_reading, the
#: Doorway's ``inked``). The records' floor of 25 letters is not this one: a filed paper's short page (a letter's
#: closing line, an exhibit's cover) is its own words, all its ink in its text.
MIN_TEXT = 3
#: A numbered request as printed: a line that opens "<label> NO. n" (the seat's served reader, jobs/drafting
#: served.py ``_SERVED_ITEM``, with the label named so a numbered list in a letter is not taken for one).
_REQUEST = re.compile(
    r"(?im)^[\W_]*((?:SPECIAL\s+|FORM\s+)?INTERROGATOR(?:Y|IES)|REQUEST\s+FOR\s+(?:PRODUCTION(?:\s+OF\s+DOCUMENTS)?"
    r"|ADMISSION)|DEMAND\s+FOR\s+(?:PRODUCTION|INSPECTION))\s+NO\.?\s*(\d+(?:\.\d+)?)\s*[:.)]?[ \t]*"
)


def _matter(ctx: Ctx) -> str:
    return str(ctx.inputs()["matter"])


def _files(ctx: Ctx) -> tuple[list[str], bytes | None]:
    """The matter's files by their names in its folder, and the hand-over's list of files not read."""
    try:
        folder = Path(str(ctx.read("matter_files", {"matter": _matter(ctx)})["path"]))
        found = sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink())
    except Exception:  # noqa: BLE001 - a refused read or no folder: nothing is prepared, the runs say so
        return [], None
    names = [str(p.relative_to(folder)) for p in found]
    unread = next((p.read_bytes() for p in found if p.name == NOT_READ_NAME), None)
    return [n for n in names if Path(n).name != NOT_READ_NAME], unread


def page_texts(ctx: Ctx, file: str) -> list[str] | None:
    """A matter file's pages as text (the Doorway's ``file_text``, pages at form feeds); None when unreadable."""
    return _file_text(ctx, file)[0]


def _file_text(ctx: Ctx, file: str) -> tuple[list[str] | None, set[int]]:
    """A matter file's pages as text, and the pages read as pictures whatever their layer: those whose ink their
    layer does not account for (the Doorway's ``inked``, records_contract.page_reading) that no page store filled
    with a reading (``filled``)."""
    try:
        found = ctx.read("file_text", {"matter": _matter(ctx), "file": file})
        text = str(found["text"]) if "text" in found else Path(str(found["path"])).read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001 - a kind of file code reads no text from: every page is a picture
        return None, set()
    inked = found.get("inked") if isinstance(found, dict) else None
    filled = found.get("filled") if isinstance(found, dict) else None
    pictures = {int(n) for n in inked or []} - {int(n) for n in filled or []}
    return text.split("\f"), pictures


def has_text(text: str) -> bool:
    return PR.letters(text) >= MIN_TEXT


def page_block(file: str, page: int, text: str) -> str:
    return PAGE_HEAD.format(file=file, page=page) + "\n" + text.strip("\n") + "\n"


def split_pages(text: str) -> dict[tuple[str, int], str]:
    """A prepared text file back into its pages: (file, page) -> the page's text."""
    marks = list(_PAGE_HEAD.finditer(text))
    out: dict[tuple[str, int], str] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out[(m["file"], int(m["page"]))] = text[m.end() + 1 : end].rstrip("\n")
    return out


#: A line that is only a page number or a pleading paper's line number: "12", "- 3 -", "Page 2 of 9".
_PAGE_NUMBER = re.compile(r"(?i)^\s*[-\u2013\u2014]?\s*(?:page\s+)?\d{1,3}(?:\s+of\s+\d{1,3})?\s*[-\u2013\u2014]?\s*$")
#: A signature line: where the set's closing begins when it carries no "Dated:" first.
_SIGNED = re.compile(r"^\s*By:")
#: How many lines with words at a page's top and bottom are searched for a running head or footer.
EDGE = 3


def _shape(line: str) -> str:
    """A line as a running head or footer repeats it: its words, every number the same."""
    return re.sub(r"\d+", "#", " ".join(line.split()).upper())


def _edges(text: str) -> set[str]:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return {_shape(ln) for ln in lines[:EDGE] + lines[-EDGE:]}


def clean_pages(pages: dict[int, str]) -> dict[int, str]:
    """Each page's text without what the paper prints on every page and is no word of a request: the running
    head or footer (a line at a page's top or bottom that is at the top or bottom of another page of the same
    file too, numbers aside) and a line that is only a page or pleading line number. A request label is never
    dropped."""
    seen: dict[str, int] = {}
    for text in pages.values():
        for shape in _edges(text):
            seen[shape] = seen.get(shape, 0) + 1
    running = {shape for shape, n in seen.items() if n > 1}
    out = {}
    for n, text in pages.items():
        edges = _edges(text) & running
        kept = [
            ln
            for ln in text.splitlines()
            if _REQUEST.match(ln) or not (_PAGE_NUMBER.match(ln) or (ln.strip() and _shape(ln) in edges))
        ]
        out[n] = "\n".join(kept)
    return out


def _closed(words: str) -> str:
    """A request's text up to the set's closing ("Dated:", a "By:" signature, a verification, a proof of
    service: format_check.CLOSING), which is the paper's, not the request's."""
    lines = words.splitlines()
    end = next((i for i, ln in enumerate(lines) if CLOSING.match(ln) or _SIGNED.match(ln)), len(lines))
    return "\n".join(lines[:end])


def requests_in(text: str) -> list[tuple[str, str]]:
    """Each numbered request printed in ``text``: (its label and number as printed, its text verbatim).

    Verbatim: the words exactly as the page has them, lines joined with one space (a line break in a PDF's
    text is where the paper wrapped, not a word of the request). A request runs to the next label or to the
    set's closing. A file's pages are read through ``served_in``, which drops each page's footer first."""
    marks = list(_REQUEST.finditer(text or ""))
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        label = " ".join(f"{m.group(1)} NO. {m.group(2)}".upper().split())
        out.append((label, " ".join(_closed(text[m.end() : end]).split())))
    return out


def served_in(pages: dict[int, str], only: Iterable[int] = ()) -> list[tuple[int, str, str]]:
    """Each numbered request on a file's pages (all of them, or ``only`` those): (the page its label is on, its
    label, its text verbatim). The pages are cleaned as one file and joined, so a request that runs over a page
    is whole and carries neither page's footer. served.txt and every filled [[SERVED n]] mark read it here."""
    wanted = set(only)
    cleaned = clean_pages(pages)
    joined, starts = "", []
    for n in sorted(cleaned):
        if not wanted or n in wanted:
            starts.append((len(joined), n))
            joined += cleaned[n] + "\n"
    out = []
    for (label, words), m in zip(requests_in(joined), _REQUEST.finditer(joined), strict=True):
        page = next(n for at, n in reversed(starts) if at <= m.start())
        out.append((page, label, words))
    return out


def _cut(ctx: Ctx, file: str, pages: list[int], name: str) -> KeptRef | None:
    """``pages`` of ``file`` as one kept PDF, by the Doorway's own cut; None when it cannot be cut or kept."""
    if not pages:
        return None
    try:
        found = ctx.read("cut_pages", {"matter": _matter(ctx), "file": file, "pages": pages})
        data = Path(str(found["path"])).read_bytes()
    except Exception:  # noqa: BLE001 - not cut: the page tool says the picture is not available
        return None
    return dict(ctx.keep(name, data)) if len(data) <= MAX_KEPT_BYTES else None  # type: ignore[return-value]


def _kept(ctx: Ctx, name: str, data: bytes) -> KeptRef | None:
    if len(data) > MAX_KEPT_BYTES:
        return None
    return dict(ctx.keep(name, data))  # type: ignore[return-value]


def _tool_source() -> bytes:
    return (Path(__file__).resolve().parent / "page_tool.py").read_bytes()


def build(ctx: Ctx) -> dict[str, Any]:
    """The job's prepared set, read once: ``{"refs": [kept references, laid out by name], "index": {...}}``.

    Code only: no model is called. A matter code cannot read is an empty set, never a crash: the runs are
    told what is there."""
    files, unread = _files(ctx)
    refs: list[KeptRef] = []
    index: list[dict[str, Any]] = []
    served: list[str] = []
    for file in files:
        pages, pictures = _file_text(ctx, file)
        entry: dict[str, Any] = {"file": file, "pages": len(pages or []), "text": [], "scans": {}}
        if pages is None:
            entry["unreadable"] = True
            index.append(entry)
            continue
        blocks, blank, texts = [], [], {}
        for n, text in enumerate(pages, 1):
            if has_text(text) and n not in pictures:
                entry["text"].append(n)
                blocks.append(page_block(file, n, text))
                texts[n] = split_pages(blocks[-1])[(file, n)]  # the page as text/ holds it, as fill reads it
            else:
                blank.append(n)
        served += [f"{file} | page {n} | {label}: {words}" for n, label, words in served_in(texts)]
        text_ref = _kept(ctx, f"{TEXT}/{file}.txt", "".join(blocks).encode()) if blocks else None
        if blocks and text_ref is None:
            entry["text"], entry["too_large"] = [], True
        refs += [text_ref] if text_ref is not None else []
        scan = _cut(ctx, file, blank, f"{SCANS}/{file}.pdf")
        if scan is not None:
            refs.append(scan)
            entry["scans"] = {str(p): [f"{SCANS}/{file}.pdf", k] for k, p in enumerate(blank, 1)}
        index.append(entry)
    shape = {"files": index}
    refs.append(_kept(ctx, INDEX, json.dumps(shape, indent=1).encode()) or {})  # type: ignore[arg-type]
    refs.append(_kept(ctx, SERVED, ("\n".join(served) + "\n").encode()) or {})  # type: ignore[arg-type]
    refs.append(_kept(ctx, TOOL, _tool_source()) or {})  # type: ignore[arg-type]
    if unread is not None:
        refs += [r for r in [_kept(ctx, f"{TEXT}/{NOT_READ_NAME}", unread)] if r]
    return {"refs": [r for r in refs if r], "index": shape}


def of_job(ctx: Ctx, held: Any) -> dict[str, Any]:
    """The prepared set a step's earlier result carries (``held``), or prepared now when it carries none (a
    draft from before the set existed)."""
    if isinstance(held, dict) and isinstance(held.get("prepared"), dict):
        return dict(held["prepared"])
    return build(ctx)


def reads(prepared: dict[str, Any]) -> list[KeptRef]:
    """What a drafting run is handed of the matter: every prepared file, by its name."""
    return [dict(r) for r in prepared.get("refs") or []]  # type: ignore[misc]


def _pairs(entries: Any, pages_key: str) -> Iterable[tuple[str, int]]:
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict) or not isinstance(e.get("file"), str):
            continue
        raw = e.get(pages_key)
        for p in raw if isinstance(raw, list) else [raw]:
            if isinstance(p, int) and not isinstance(p, bool):
                yield e["file"], p


def cited(result: dict[str, Any]) -> dict[str, list[int]]:
    """Every page result.json cites, by file: each document's ``cites`` (a statement's pages), ``values`` (a
    value's page, documents/cited.py), ``served`` (the served paper a response restates) and each exhibit's
    pages."""
    found: set[tuple[str, int]] = set()
    docs = result.get("documents")
    for d in docs if isinstance(docs, list) else []:
        if not isinstance(d, dict):
            continue
        found.update(_pairs(d.get("cites"), "pages"))
        found.update(_pairs(d.get("values"), "page"))
        found.update(_pairs([d.get("served")], "pages"))
    exhibits = result.get("exhibits")
    for x in exhibits if isinstance(exhibits, list) else []:
        if isinstance(x, dict):
            found.update(_pairs(x.get("documents"), "pages"))
    out: dict[str, list[int]] = {}
    for file, page in sorted(found):
        out.setdefault(file, []).append(page)
    return out


def text_of(ctx: Ctx, prepared: dict[str, Any], file: str) -> dict[tuple[str, int], str]:
    """One matter file's pages as prepared: (file, page) -> text; {} when the set holds no text for it."""
    ref = next((r for r in prepared.get("refs") or [] if r.get("name") == f"{TEXT}/{file}.txt"), None)
    if ref is None:
        return {}
    try:
        return split_pages(ctx.kept(ref).decode("utf-8"))
    except Exception:  # noqa: BLE001 - a kept text code cannot read back: its pages are not shown
        return {}


def cited_reads(ctx: Ctx, prepared: dict[str, Any], result: dict[str, Any]) -> list[KeptRef]:
    """What the check is handed of the matter: only the pages the draft cites, and what served.txt holds.

    Each cited file's cited pages as ``cited/<file>.txt``; its cited pages with no text cut as
    ``cited/scans/<file>.pdf`` and named in the text where they fall. A page the matter does not have is
    named as missing, so the checker can say a citation points nowhere."""
    known = {e["file"]: e for e in (prepared.get("index") or {}).get("files") or []}
    out: list[KeptRef] = []
    for file, pages in cited(result).items():
        entry = known.get(file)
        texts = text_of(ctx, prepared, file)
        blocks, pictures = [], []
        for p in pages:
            if entry is None or not 1 <= p <= int(entry.get("pages") or 0):
                blocks.append(page_block(file, p, "[the matter has no such page]"))
            elif (file, p) in texts:
                blocks.append(page_block(file, p, texts[(file, p)]))
            else:
                pictures.append(p)
                said = f"[no text on this page: its picture is page {len(pictures)} of {CITED}/{SCANS}/{file}.pdf]"
                blocks.append(page_block(file, p, said))
        ref = _kept(ctx, f"{CITED}/{file}.txt", "".join(blocks).encode())
        out += [ref] if ref is not None else []
        scan = _cut(ctx, file, pictures, f"{CITED}/{SCANS}/{file}.pdf")
        out += [scan] if scan is not None else []
    served = next((r for r in prepared.get("refs") or [] if r.get("name") == SERVED), None)
    return [*out, *([dict(served)] if served else [])]  # type: ignore[list-item]


#: What every drafter adds to each document in result.json, so the check reads only those pages.
CITES = (
    'In result.json give each document "cites": for every statement of fact it makes from the matter, '
    '{"part": "<the request number or the heading it is under>", "file": "<the matter file, as named in '
    'index.json>", "pages": [<the page numbers that say it>]}. The checker is shown only the pages you cite: a '
    "statement whose pages are not cited, or do not say it, is sent back."
)

#: What every drafter is told about words that already exist (documents/fill.py): code types them, verbatim.
MARKS = (
    "Never type words that already exist. Where a paragraph restates a served request, write [[SERVED <n>]] in "
    "its place (n as served; after its label if the label is in the same paragraph) and give the document "
    '"served": {"file", "pages"} in result.json: code copies the request from the served paper verbatim. Where '
    "a paragraph is the firm's own form text or phrase word for word (an objection, a definition, a closing), "
    "write [[COPY <file> | <n>]], paragraph n of that base or example file as library.txt numbers it: code "
    "copies it. Write yourself only the sentences that are new. A mark code cannot fill keeps the document from "
    "being filed."
)

#: The paragraphs a [[COPY]] mark may name (documents/fill.py), laid out as library.txt.
LIBRARY_LINE = (
    '- library.txt: every paragraph of the firm\'s base and examples, numbered per file ("<file> | <n>: <words>").'
)
#: How a response restates each served request: a mark code fills, or (``fill_marks: off``) the drafter's copy.
SERVED_MARKED = (
    "its text written as the mark\n   [[SERVED <n>]] (code copies the served words in, verbatim; never type them)"
)
SERVED_TYPED = "with its text COPIED from the served\n   paper by a program (extract it, never retype it)"

#: What every drafter is told of the matter in place of a raw folder (the briefs put it where matter/ was).
DRAFT_INPUTS = f"""\
- text/: the matter's files as text, one file per matter file (its name on the matter with .txt added),
  page by page: each page opens with a line "=== <file> | page <n> ===". Code read every page once for this
  job; read these, never anything else, for what the matter says. index.json lists every file and page, and
  which pages have no text. served.txt lists every numbered request code found printed in the matter's
  papers, verbatim, by file and page.
- tools/page.py: to see a page that is not in text/ (a picture), run it with python3 as HOW TO WORK HERE
  says: `python3 tools/page.py "<file>" <page>` prints the page's text or where its picture is.
{LIBRARY_LINE}
{MARKS}
{CITES}"""


def unmarked(brief: str) -> str:
    """A drafter's brief for a firm whose switch says ``fill_marks: off`` (documents/levers.py): no marks and no
    library.txt; a served request is copied by the drafter's own program, as before 2026-12-11."""
    out = brief.replace(f"{LIBRARY_LINE}\n", "").replace(f"{MARKS}\n", "")
    return out.replace(SERVED_MARKED, SERVED_TYPED)


#: What every checker is told of the matter: only the cited pages.
CHECK_INPUTS = """\
- cited/: only the pages of the matter the draft cites (each page opens "=== <file> | page <n> ==="), and
  cited/scans/ for a cited page with no text. Check each statement against the pages its document cites for
  it in the draft's cites; a statement that cites no page, or whose pages do not say it, is
  states_something_not_in_file. served.txt lists the numbered requests printed in the matter's papers."""

#: What a checker is told when the firm's switch says ``check_scope: full`` (documents/levers.py): the whole
#: prepared set, as the drafter is handed it.
CHECK_FULL_INPUTS = """\
- text/: the matter's files as text, page by page (each page opens "=== <file> | page <n> ==="), index.json
  (every file and page) and served.txt (the numbered requests printed in the matter's papers). To see a page
  that is not in text/, run `python3 tools/page.py "<file>" <page>` as HOW TO WORK HERE says."""


def check_brief(brief: str, full: bool) -> str:
    """A check's brief for the firm's switch: as written (the cited pages) or for the whole prepared set."""
    return brief.replace(CHECK_INPUTS, CHECK_FULL_INPUTS) if full else brief
