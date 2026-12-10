"""A first draft's exhibits for production responses: the agent names the pages, code cuts, joins and indexes.

Why (2026-12-07): the drafter built every exhibit PDF itself with whatever its tools allowed, and nothing
checked one before it was filed. A firm's 54 MB exhibit came out at 362 MB, over what a step may keep, the
run's cost spent and nothing produced; a practice run's Exhibit A held 14 of the 27 files the firm's did.

Now the agent returns VALUES only, in result.json's ``exhibits``: for each exhibit, its letter (or number)
and title as the firm's rules name them, the request numbers that produce from it, and the ordered pages it
read and wants in it, ``[{"file": <a file of matter/>, "pages": [n, ...]}]``. Code:

1. checks every file is one of the matter's PDFs and every page is in it (the Doorway's ``pdf_facts``);
   what does not hold is sent back to the agent once, in a small run that rewrites only the exhibit list
   (``exhibits.json``); what still does not hold leaves that exhibit unmade, so a response that names it is
   held (``exhibit_not_made``), never filed pointing at nothing;
2. estimates each exhibit's size before any cut and splits one past the kept ceiling into parts, then
   cuts and joins the pages through the Doorway's ``cut_pages`` (packs/law_ca/exhibits.py, the pack's one
   cut-and-halve), and names each file "Exhibit B - MEDICAL BILLS.pdf" (a part: "... (part 1 of 2).pdf");
3. writes the index of exhibits from what was cut: under the firm's own "INDEX OF EXHIBITS" heading in
   whichever document carries it, one line per exhibit ("EXHIBIT B: MEDICAL BILLS") and one per document
   in it with its page count and the requests that produce from it, through documents/revise (the lines
   go into the heading's own paragraphs, and the proof refuses any other change to the document).

The rule mirrored is the old route's (runners/jobs/jobs/drafting/exhibit_plan.py, exhibit_index.py, proven
on 149 of 149 documents 2026-12-03): each exhibit is one lettered file holding every document the firm's
rules place in it, in the order the index lists them; the index lists, under each exhibit's letter and
title, each document with the request numbers that produce from it. Which document goes in which exhibit
is the firm's rules' (rules.txt), read by the agent; the pages, the files, the sizes and the index lines
are code's.

An exhibit PDF the agent leaves in its out folder anyway is never filed: it is named in the note.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packs.law_ca import exhibits as cutting
from packs.law_ca.documents import code_checks
from packs.law_ca.documents.revise import apply as revise_apply
from packs.law_ca.documents.revise import prove as revise_prove
from packs.law_ca.documents.revise import units as revise_units
from workrunner.api import MAX_KEPT_BYTES, Done, Outcome

#: Code's note codes for a first draft's exhibits; each has its sentence in the kind's notes.toml.
NOT_FILED = "exhibit_pdf_not_filed"
NO_INDEX = "exhibit_index_missing"
TOO_LARGE = "exhibit_page_too_large"
WORD_SOURCE = "exhibit_word_not_included"
COVER_MISSING = "exhibit_cover_missing"
CODES = (NOT_FILED, NO_INDEX, TOO_LARGE, WORD_SOURCE, COVER_MISSING)
#: Noted for the attorney only: none is anything a redraft would fix, so none sends the draft back.
NOTE_ONLY = (NOT_FILED, WORD_SOURCE, COVER_MISSING)
#: How the index lists a Word file the agent kept naming as an exhibit's document.
WORD_LINE = "{n}. {name} (Word file: not included in this exhibit; attach from the matter)"
_WORD = (".docx", ".doc")
#: What the small second run writes: the exhibit list alone, in result.json's shape.
AGAIN_FILE = "exhibits.json"
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_RANGE = re.compile(r"^\s*(\d+)\s*-\s*(\d+)\s*$")

AGAIN = """\
You listed the exhibits for these discovery responses in earlier/result.json. Code copies the pages you
name into each exhibit, and it could not use some of what you named:
{problems}

Your inputs folder holds matter/ (every file on the matter) and earlier/result.json. Fix every point: name
only files that are in matter/ (as they are named there) and are PDFs, and only pages each file has. Keep
every exhibit's letter and title as they are, so the responses still point at them. Write exhibits.json
into your out folder, and nothing else:
{{"exhibits": [{{"exhibit": "<letter or number>", "title": "<title>", "requests": ["<request numbers>"],
   "documents": [{{"file": "<file in matter/>", "pages": [<page numbers, in order>]}}]}}]}}
"""


@dataclass(frozen=True)
class Exhibit:
    letter: str
    title: str
    requests: tuple[str, ...]
    documents: tuple[tuple[str, tuple[int, ...]], ...]  # (file, pages in order)


#: An exhibit's identifier however a document names it: "B", "Exhibit B", "Exhibit B - MEDICAL BILLS",
#: "Exhibit B - MEDICAL BILLS.pdf" (the file name code gives it), "Exhibit B (part 1 of 2).pdf".
_LABEL = re.compile(r"^\s*(?:exhibits?\s+)?([A-Za-z0-9]{1,4})\b", re.I)


def label(value: Any) -> str:
    """An exhibit's letter or number as a document may name it, upper-cased; "" when it names none.

    Only the identifier: a name with the title or the file's extension after it is the same exhibit (review 2,
    2026-12-07: "Exhibit B - MEDICAL BILLS.pdf" read as an exhibit never made and held a correct draft).
    """
    m = _LABEL.match(str(value))
    return m.group(1).upper() if m else ""


def _pages(raw: Any) -> list[int] | None:
    """Page numbers as given (ints, digit strings, "3-7" ranges), or None when any is not one."""
    if not isinstance(raw, list) or not raw:
        return None
    out: list[int] = []
    for p in raw:
        if isinstance(p, int) and not isinstance(p, bool):
            out.append(p)
        elif isinstance(p, str) and p.strip().isdigit():
            out.append(int(p))
        elif isinstance(p, str) and (m := _RANGE.match(p)) and int(m.group(1)) <= int(m.group(2)):
            out += range(int(m.group(1)), int(m.group(2)) + 1)
        else:
            return None
    return list(dict.fromkeys(out))


def plan_of(listed: Any) -> tuple[list[Exhibit], list[str]]:
    """The exhibits as the agent listed them, and what in the list code cannot use (each one sentence)."""
    raw = listed if isinstance(listed, list) else []
    out: list[Exhibit] = []
    problems: list[str] = []
    for n, entry in enumerate(raw, start=1):
        if not isinstance(entry, dict) or not label(entry.get("exhibit") or ""):
            problems.append(f"exhibit entry {n} has no letter")
            continue
        letter, docs = label(entry["exhibit"]), []
        for d in entry.get("documents") or []:
            pages = _pages(d.get("pages")) if isinstance(d, dict) else None
            if pages is None or not isinstance(d.get("file"), str) or not d["file"]:
                problems.append(f"Exhibit {letter}: a document entry has no file or no page numbers")
                continue
            docs.append((str(d["file"]), tuple(pages)))
        if not docs:
            problems.append(f"Exhibit {letter} names no pages")
        if any(e.letter == letter for e in out):
            problems.append(f"Exhibit {letter} is listed twice")
            continue
        requests = tuple(str(r) for r in entry.get("requests") or [] if str(r).strip())
        out.append(Exhibit(letter, str(entry.get("title") or "").strip(), requests, tuple(docs)))
    return out, problems


def _facts(ctx: Any, matter: str, file: str) -> dict[str, int] | None:
    """A matter PDF's bytes and pages; for a Word file of the matter, ``{"word": 1}``; None for any other."""
    if file.lower().endswith(_WORD):
        try:
            ctx.read("file_text", {"matter": matter, "file": file})  # refused for a file the matter lacks
        except Exception:  # noqa: BLE001 - a file the Doorway refuses (not one of the matter's) is a problem to name
            return None
        return {"word": 1, "bytes": 0, "pages": 0}
    if not file.lower().endswith(".pdf"):
        return None
    try:
        found = ctx.read("pdf_facts", {"matter": matter, "file": file})
        return {"bytes": int(found["bytes"]), "pages": int(found["pages"])}
    except Exception:  # noqa: BLE001 - a file the Doorway refuses (not one of the matter's) is a problem to name
        return None


def check(ctx: Any, matter: str, plan: list[Exhibit]) -> tuple[dict[str, dict[str, int]], list[str], list[str]]:
    """Each named file's facts; every file that is not one of the matter's PDFs or page it lacks; and, apart,
    each Word file of the matter named as a document (sent back once, then listed in the index, not cut)."""
    facts: dict[str, dict[str, int]] = {}
    problems: list[str] = []
    words: list[str] = []
    for ex in plan:
        for file, pages in ex.documents:
            if file not in facts:
                got = _facts(ctx, matter, file)
                if got is None:
                    problems.append(f"Exhibit {ex.letter}: {file} is not a PDF in matter/")
                    continue
                facts[file] = got
            if facts[file].get("word"):
                words.append(f"{file} is a Word file: name the pages of the same document as a PDF of matter/")
                continue
            lacking = [p for p in pages if not 1 <= p <= facts[file]["pages"]]
            if lacking:
                problems.append(
                    f"Exhibit {ex.letter}: {file} has {facts[file]['pages']} pages; it has no page {lacking[0]}"
                )
    return facts, problems, words


def exhibit_name(letter: str, title: str, part: int = 1, parts: int = 1) -> str:
    """An exhibit's file name, the same on a first draft and a revision: "Exhibit B - MEDICAL BILLS.pdf", a
    part "Exhibit B - MEDICAL BILLS (part 1 of 2).pdf"."""
    title = " ".join(_UNSAFE.sub(" ", title).split())
    stem = f"Exhibit {letter} - {title}" if title else f"Exhibit {letter}"
    return f"{stem}.pdf" if parts == 1 else f"{stem} (part {part} of {parts}).pdf"


# -- what a revision shares with a first draft (review 1, finding 6) -------------------------------------
#
# A revision's new exhibit takes the next label in the delivered documents' own scheme, is named and indexed
# exactly as a first draft's, and a changed text that names an exhibit code did not make is found. The revise
# flow (documents/revise/flow.py) calls these; they hold no state of their own.

#: A delivered file's own label: capitals (one or two), one lower-case letter (a firm's hand-named "exhibit
#: b.pdf"), or a number, standing alone: followed by the name's end, " -", "." or " (part", or " (filed copy"
#: (two delivered files of one name laid out apart, seat_revise.py ``laid_names``). "Exhibit to Motion.pdf"
#: carries none (review 1, second read: "to" was read as a label and the next was "TP").
_DELIVERED = re.compile(r"^(?i:exhibit)\s+([A-Z]{1,2}|[a-z]|\d{1,3})(?=$|\s+-|\.|\s+\((?:part|filed copy)\b)")
#: "Exhibit B", "Exhibits A and C", "Exhibits A, B, and D", "Exhibits A through C", "Exhibit A-C", "EXHIBIT 4".
#: The word is read in any case; a label is capitals or digits as written, so "exhibit is attached" names none.
_JOIN = r"(?:\s*,\s*(?i:and\s+)?|\s+(?i:and)\s+|\s*&\s*|\s+(?i:through)\s+|\s*-\s*)"
_REFERENCED = re.compile(
    rf"(?i:\bexhibits?)\s+((?:[A-Z]{{1,2}}|\d{{1,3}})(?:{_JOIN}(?:[A-Z]{{1,2}}|\d{{1,3}}))*)(?![A-Za-z0-9])"
)
_ONE = re.compile(r"\b(?:[A-Z]{1,2}|\d{1,3})\b")
_SPAN = re.compile(r"\b([A-Z]|\d{1,3})(?:\s+(?i:through)\s+|\s*-\s*)([A-Z]|\d{1,3})\b")


def _letters_value(letters: str) -> int:
    """A, B ... Z, AA, AB ... as 1, 2 ... 26, 27, 28 ..."""
    value = 0
    for ch in letters.upper():
        value = value * 26 + (ord(ch) - 64)
    return value


def _letters(value: int) -> str:
    out = ""
    while value:
        value, rest = divmod(value - 1, 26)
        out = chr(65 + rest) + out
    return out


def next_label(delivered: list[str]) -> str:
    """The label a new exhibit takes: one past the highest the delivered files carry, in their scheme (letters
    after letters, a number after numbers); "A" when none is delivered."""
    found = [m.group(1).upper() for name in delivered if (m := _DELIVERED.match(Path(name).name))]
    numbers = [int(x) for x in found if x.isdigit()]
    letters = [_letters_value(x) for x in found if not x.isdigit()]
    if numbers and not letters:
        return str(max(numbers) + 1)
    return _letters(max(letters, default=0) + 1)


def next_labels(delivered: list[str], count: int) -> list[str]:
    """The labels ``count`` new exhibits take, in order: ``next_label`` applied one after another, so a
    revision asking for two new exhibits after A and B gives them C and D."""
    have, out = list(delivered), []
    for _ in range(count):
        out.append(next_label(have))
        have.append(exhibit_name(out[-1], ""))
    return out


def names(text: str, label_: str) -> bool:
    """Whether ``text`` names the exhibit ``label_`` ("See Exhibit C", "Exhibits C and D")."""
    return label(label_) in referenced([text])


def shown(file: str) -> str:
    """A matter file's name as the index shows it: without the "<id> " the seat lays files out under."""
    return _shown(file)


def title_of(file: str) -> str:
    """A title for an exhibit no rule titles: its source file as the index shows it, without the extension."""
    return Path(_shown(file)).stem


def exhibit_lines(label_: str, title: str, requests: list[str], documents: list[tuple[str, list[int]]]) -> list[str]:
    """One exhibit's lines in the index of exhibits, in a first draft's format."""
    ex = Exhibit(label(label_), title, tuple(requests), tuple((f, tuple(p)) for f, p in documents))
    return index_lines([ex])


def referenced(texts: list[str]) -> list[str]:
    """Every exhibit label the texts name, in order, a range given in full ("A through C" is A, B, C)."""
    out: list[str] = []
    for text in texts:
        for m in _REFERENCED.finditer(text):
            group = m.group(1)
            for span in _SPAN.finditer(group):
                a, b = span.group(1).upper(), span.group(2).upper()
                if a.isdigit() and b.isdigit():
                    out += [str(n) for n in range(int(a), int(b) + 1)]
                elif not a.isdigit() and not b.isdigit():
                    out += [chr(c) for c in range(ord(a), ord(b) + 1)]
            out += [x.upper() for x in _ONE.findall(_SPAN.sub(" ", group))]
    ordered = sorted(dict.fromkeys(out), key=lambda x: (x.isdigit(), int(x) if x.isdigit() else _letters_value(x)))
    return ordered


def unreferenced(text: str) -> str:
    """``text`` with every exhibit reference taken out ("Exhibit 3", "Exhibits A and C"): a label is code's,
    checked against the exhibits made (``unmade``), never a figure a text states."""
    return _REFERENCED.sub(" ", text or "")


def unmade(texts: list[str], made: list[str]) -> list[str]:
    """The exhibits the texts name that are not among ``made`` (labels delivered or cut by code)."""
    have = {label(m) for m in made}
    return [x for x in referenced(texts) if x not in have]


def make(ctx: Any, matter: str, ex: Exhibit, facts: dict[str, dict[str, int]]) -> dict[str, Any]:
    """One exhibit cut and kept: ``{"files": [kept refs], "too_large": [(file, page)]}``.

    Weighed before the cut: pages whose estimate passes the ceiling are split into parts, and a part whose
    cut still weighs more is cut again in halves. A single page past the ceiling is not made.
    """
    flat: list[tuple[str, Any]] = [(f, p) for f, pages in ex.documents if not facts[f].get("word") for p in pages]
    cover = _cover(ctx, matter, ex)
    if cover is not None:
        flat.insert(0, (cutting.COVER, ex.letter))  # first in the exhibit, in its first part when split
    if not flat:
        return {"files": [], "too_large": [], "cover": cover is not None}

    def weight(page: tuple[str, Any]) -> float:
        if page[0] == cutting.COVER:
            return float(cover or 0)
        f = facts[page[0]]
        return f["bytes"] / max(f["pages"], 1)

    parts: list[tuple[list[tuple[str, Any]], Path]] = []
    for group in cutting.halves(flat, weight, MAX_KEPT_BYTES):
        parts += cutting.cut_across(ctx, matter, group, MAX_KEPT_BYTES)
    too_large = [pages[0] for pages, path in parts if path.stat().st_size > MAX_KEPT_BYTES]
    if too_large:
        return {"files": [], "too_large": too_large, "cover": cover is not None}
    scratch, kept = Path(str(ctx.scratch())), []
    for k, (pages, path) in enumerate(parts, start=1):
        local = f"exhibit-{len(kept)}-{k}.pdf"  # a plain name in scratch; the exhibit's own may hold any character
        shutil.copyfile(path, scratch / local)
        name = exhibit_name(ex.letter, ex.title, k, len(parts))
        ref = dict(ctx.keep_file(name, local))
        kept.append({**ref, "exhibit": ex.letter, "part": k, "parts": len(parts), "pieces": cutting.pieces_of(pages)})
    return {"files": kept, "too_large": [], "cover": cover is not None}


def _cover(ctx: Any, matter: str, ex: Exhibit) -> int | None:
    return cover_bytes(ctx, matter, ex.letter, ex.title)


def cover_bytes(ctx: Any, matter: str, letter: str, title: str) -> int | None:
    """The bytes of an exhibit's cover page (the Doorway's ``exhibit_cover``), or None when none is served."""
    try:
        found = ctx.read("exhibit_cover", {"matter": matter, "exhibit": letter, "title": title})
        return Path(str(found["path"])).stat().st_size
    except Exception:  # noqa: BLE001 - a Doorway with no cover maker: the exhibit is made and the note says so
        return None


def _shown(file: str) -> str:
    """A matter file's name as the index shows it: without the "<id> " the seat lays files out under. The id
    is the case system's, a GUID or hex (2026-12-09: 15 such ids reached a firm's index, cut only when all
    digits), or digits in a fixture."""
    head, _, rest = Path(file).name.partition(" ")
    is_id = head.isdigit() or code_checks.INTERNAL_ID.fullmatch(head) is not None
    return rest if is_id and rest else Path(file).name


def index_lines(made: list[Exhibit], words: set[str] | None = None) -> list[str]:
    """The index of exhibits from what was cut: each exhibit's heading, then its documents, numbered. A Word
    file in ``words`` is listed as one the attorney attaches, never counted as pages that were cut."""
    lines: list[str] = []
    for ex in made:
        lines.append(f"EXHIBIT {ex.letter}: {ex.title}" if ex.title else f"EXHIBIT {ex.letter}")
        asked = ""
        if ex.requests:
            asked = f"; Request No{'s' if len(ex.requests) > 1 else ''}. {', '.join(ex.requests)}"
        for n, (file, pages) in enumerate(ex.documents, start=1):
            if file in (words or set()):
                lines.append(WORD_LINE.format(n=n, name=_shown(file)))
                continue
            count = f"{len(pages)} page{'s' if len(pages) != 1 else ''}"
            lines.append(f"{n}. {_shown(file)} ({count}{asked})")
    return lines


def write_index(ctx: Any, documents: list[dict[str, Any]], lines: list[str]) -> tuple[list[dict[str, Any]], bool]:
    """Each Word document with an "INDEX OF EXHIBITS" heading, its index lines written by code under it.

    The heading's region is rewritten through documents/revise (its own paragraphs, the firm's formatting)
    and proven: nothing else in the document may move. Returns the documents and whether any had a heading.
    """
    out, found = [], False
    for doc in documents:
        name = str(doc.get("name") or "")
        if not name.lower().endswith(".docx") or int(doc.get("size") or 0) > MAX_KEPT_BYTES:
            out.append(doc)
            continue
        data = ctx.kept({"name": name, "sha256": doc["sha256"], "size": doc["size"]})
        try:
            index = revise_units.read(data).unit("exhibit_index")
        except ValueError:
            index = None
        if index is None:
            out.append(doc)
            continue
        heading = index.parts["whole"].split("\n", 1)[0]
        change = revise_apply.Change("exhibit_index", "whole", "replace", "\n".join([heading, *lines]))
        try:
            written = revise_apply.apply(data, [change])
            revise_prove.prove(data, written, [change])
        except ValueError:  # the heading's region cannot be written exactly: the document stays as drafted
            out.append(doc)
            continue
        out.append({**doc, **dict(ctx.keep(name, written))})
        found = True
    return out, found


def _again(ctx: Any, reply: dict[str, Any]) -> list[Any] | None:
    ref = next((f for f in reply.get("files") or [] if f.get("name") == AGAIN_FILE), None)
    if not reply.get("ok") or ref is None:
        return None
    try:
        value = json.loads(ctx.kept(ref))
    except (ValueError, UnicodeDecodeError):
        return None
    return value.get("exhibits") if isinstance(value, dict) else None


Again = Callable[[str, list[dict[str, Any]]], dict[str, Any]]


def stage(ctx: Any, drafted: dict[str, Any], again: Again | None) -> Outcome:
    """The draft's exhibits made from its values, and its index written; the draft as filed and checked.

    ``drafted``: the draft step's result (``result``, ``documents``). ``again(brief, extra_reads)``: one more
    run, for an exhibit list code cannot use; given once.
    """
    matter = str(ctx.inputs()["matter"])
    listed = drafted["result"].get("exhibits")
    plan, problems = plan_of(listed)
    facts, more, words = check(ctx, matter, plan)
    problems += more
    if (problems or words) and again is not None:
        earlier = dict(ctx.keep("result.json", json.dumps(drafted["result"]).encode("utf-8")))
        brief = AGAIN.format(problems="\n".join(f"- {p}" for p in [*problems, *words]))
        fixed = _again(ctx, again(brief, [{"name": "earlier/result.json", **_ref(earlier)}]))
        if fixed is not None:
            return stage(ctx, {**drafted, "result": {**drafted["result"], "exhibits": fixed}}, None)
    bad = {m.group(1).upper() for p in problems if (m := re.match(r"Exhibit (\S+):", p))}
    usable = [ex for ex in plan if ex.letter not in bad and ex.documents and all(f in facts for f, _ in ex.documents)]
    return Done(_made(ctx, matter, drafted, usable, facts))


def _ref(ref: dict[str, Any]) -> dict[str, Any]:
    return {"sha256": ref["sha256"], "size": ref["size"]}


def _made(
    ctx: Any, matter: str, drafted: dict[str, Any], usable: list[Exhibit], facts: dict[str, dict[str, int]]
) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    made: list[Exhibit] = []
    files: list[dict[str, Any]] = []
    words = {f for ex in usable for f, _ in ex.documents if facts[f].get("word")}
    for file in sorted(words):
        notes.append({"file": file, "request": None, "code": WORD_SOURCE, "rule": None})
    for ex in usable:
        got = make(ctx, matter, ex, facts)
        if not got["cover"]:
            notes.append({"file": None, "request": None, "code": COVER_MISSING, "rule": None})
        for file, page in got["too_large"]:
            say = f"Page {page} of {_shown(file)} is too large to file as an exhibit page; choose other pages."
            findings.append({"file": file, "request": None, "code": TOO_LARGE, "rule": None, "say": say})
        if got["files"]:
            made.append(ex)
            files += got["files"]
    documents = list(drafted["documents"])
    if made:
        documents, indexed = write_index(ctx, documents, index_lines(made, words))
        if not indexed:
            say = 'No document has an "INDEX OF EXHIBITS" heading for code to write the exhibits under.'
            findings.append({"file": None, "request": None, "code": NO_INDEX, "rule": None, "say": say})
    for name in drafted.get("unfiled_pdfs") or []:
        notes.append({"file": name, "request": None, "code": NOT_FILED, "rule": None})
    return {
        **drafted,
        "documents": documents + files,
        "exhibits": [{"exhibit": ex.letter, "title": ex.title, "requests": list(ex.requests)} for ex in made],
        "exhibit_findings": findings,  # code's findings a redraft can fix: they send the draft back once
        "exhibit_notes": notes,  # for the attorney only: written into the note, never a reason to redraft
    }


def missing(drafted: dict[str, Any], named: list[str]) -> list[str]:
    """The exhibits the documents name (``named``, as written) that code did not make."""
    made = {str(e.get("exhibit")) for e in drafted.get("exhibits") or [] if isinstance(e, dict)}
    return [n for n in dict.fromkeys(named) if label(n) not in made]
