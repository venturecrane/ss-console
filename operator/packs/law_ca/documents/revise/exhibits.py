"""A revision's exhibits: untouched unless a change asks for one, then cut by code from the pages named.

On a revision the delivered exhibits are not laid into the agent's out folder and not filed again. Only a
change of kind ``exhibit_add``, or a change that names a delivered exhibit, touches one, and touches only
that one. The agent never builds the PDF: it returns, with the change, the source file and the pages
(``source: {"file", "pages"}``) and, for a delivered exhibit, ``exhibit`` (its file name) and ``mode``
(``append`` its pages after the exhibit's own, or ``replace`` it). Code has the pages copied by the
Doorway's ``cut_pages`` (the pages as they are, never rendered) and keeps the PDF by path.

BEFORE any cut, code estimates the size from the Doorway's ``pdf_facts``: the source's bytes times the
pages asked over its page count, plus the delivered exhibit's bytes for an append. A new exhibit whose
estimate passes the kept ceiling is split into halves, as the chronology's exhibits are
(packs/law_ca/chronology/exhibits.py: one cut-and-halve, shared), each half an exhibit part; an append or
a replace of a delivered exhibit cannot be split without renaming it, so it is held with the declared stop
``revise_exhibit_too_large`` and nothing is cut. A single page past the ceiling is held the same way.

The change contract (one entry of the propose run's changes.json, builder RB's changes.py):
``{"kind": "exhibit_add" | ..., "exhibit": "<delivered exhibit file name>" | absent, "mode": "append" |
"replace" (with ``exhibit``; append when absent), "source": {"file": "<a matter file as the inputs name it>",
"pages": [n, ...]}}``, or ``"source": "<file>"`` with ``"pages"`` beside it.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from packs.law_ca import exhibits as cutting
from packs.law_ca.discovery import companion
from packs.law_ca.discovery import exhibits as labelling
from packs.law_ca.documents.revise import units as units_mod
from packs.law_ca.exhibits import estimate
from workrunner.api import MAX_KEPT_BYTES

STOP_TOO_LARGE = "revise_exhibit_too_large"
STOP_NO_SOURCE = "revise_exhibit_no_source"
#: The label a new exhibit would take in its own delivery is already an exhibit's elsewhere on the matter.
STOP_LABEL_TAKEN = "revise_exhibit_label_taken"
#: The Doorway's read of which delivery each delivered file came from, and its role (the seat's, from the
#: broker's revise block): laid-out name -> {"delivery": job id, "role": ...}. A Doorway that serves none (a
#: rehearsal's folder) has one delivery.
DELIVERIES = "deliveries"
#: The Doorway's codes for a cut it refused (chron_pages ``cut_pieces``): the declared stop each holds under.
REFUSED_CUTS = {"cut_oversize": STOP_TOO_LARGE, "cut_unreadable": STOP_NO_SOURCE}
#: A delivered exhibit's name: "Exhibit 3.pdf", "Exhibit 3 - Records.pdf".
_EXHIBIT = re.compile(r"^exhibit\b", re.IGNORECASE)
_RANGE = re.compile(r"^(\d+)\s*(?:-|–|to|through)\s*(\d+)$", re.IGNORECASE)


def touches(change: dict[str, Any]) -> bool:
    """Whether a change concerns an exhibit at all: every other change leaves every exhibit as delivered."""
    return change.get("kind") == "exhibit_add" or bool(change.get("exhibit"))


def delivered_exhibits(delivered: Path) -> dict[str, int]:
    """The delivered exhibits by file name, with their sizes, as the revision's ``delivered`` read lays them:
    every delivered PDF whose name carries an exhibit label anywhere ("Exhibit C - Records.pdf", "Responses
    SI 1 - Exhibit C.pdf"), and, when the delivery filed an index of exhibits, every delivered PDF beside it
    (``roles``: decided from the files, never from the role a delivery recorded)."""
    if not delivered.is_dir():
        return {}
    pdfs = {p.name: p.stat().st_size for p in delivered.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"}
    labelled = {n: s for n, s in pdfs.items() if _EXHIBIT.match(n) or file_label(n)}
    return pdfs if pdfs and index_files(delivered) else labelled


# ---- a delivered file's role, decided from the file itself -----------------------------------------------
#
# The role a delivery recorded for each file (the broker's revise block) was wrong on the oldest deliveries:
# three of the seven that filed exhibits recorded the exhibit PDFs and the index of exhibits as "draft"
# (2026-12-14, a revision naming an exhibit that exists was refused as naming one no exhibit is). So every
# reader of a delivered file's role reads it from here, decided by one rule from the files themselves; the
# recorded role is kept only where the file does not contradict it.

EXHIBIT_ROLE = "exhibit"
INDEX_ROLE = "exhibit_index"
#: An exhibit label anywhere in a file's name: "... - Exhibit C.pdf", "Exhibit 3 (part 1 of 2).pdf".
_NAMED = re.compile(r"(?i:\bexhibit)[\s_-]+([A-Z]{1,2}|[a-z]|\d{1,3})(?=$|[\s._()-])")
#: An index of exhibits named in its own words, its heading in any form ("PLAINTIFF'S INDEX OF EXHIBITS").
_INDEX_WORDS = re.compile(r"(?i)\bindex\s+of\s+exhibits\b")
#: A numbered line of an index's listing: "1. Mesa records.pdf (3 pages)".
_LISTING = re.compile(r"^\d{1,3}[.)]\s+\S")
#: A line that starts with an exhibit's label: "EXHIBIT A: RECORDS", "Exhibit 2 - Photos", "Exhibit C".
_LABELLED = re.compile(r"^(?i:exhibit)\s+([A-Z]{1,2}|\d{1,3})(?=$|\s*[-:.–—,(]|\s)")
#: Roles a file's own content never overrides: the firm's note and a court form are what they say they are.
_KEPT_ROLES = ("attorney_notes", "form")


def file_label(name: str) -> str:
    """The exhibit label a delivered file's name carries anywhere in it, upper-cased; "" when none."""
    stem = Path(name).stem
    m = _NAMED.search(stem)
    return m.group(1).upper() if m else ""


def _units_of(path: Path) -> Any:
    try:
        return units_mod.read(path.read_bytes())
    except (units_mod.UnitsError, OSError):
        return None


def index_listing(units: Any) -> list[str] | None:
    """The labels a Word document lists when the document IS an index of exhibits; None when it is any other
    document. Read from the document's structure alone, never its name or its recorded role: it has no
    numbered items, it holds an index unit or names itself an index of exhibits, and it has NO prose: every
    line past the caption is a heading (in capitals, or naming itself an index of exhibits in a few words), a
    line that starts with an exhibit's label ("EXHIBIT A: RECORDS", "Exhibit 2 - Photos"), or, under such a
    line, a numbered line of the files in that exhibit ("1. Clinic records.pdf (2 pages)"). A document that
    cites exhibits in its own sentences (a brief, a declaration, a set) is never one."""
    if units is None or units.items():
        return None
    body = [u for u in units.units if u.kind not in ("caption", "signature")]
    lines = [ln.strip() for u in body for v in u.parts.values() for ln in str(v).splitlines() if ln.strip()]
    if not lines or (units.unit("exhibit_index") is None and not any(_INDEX_WORDS.search(ln) for ln in lines)):
        return None
    labelled, listed = False, []
    for ln in lines:
        m = _LABELLED.match(ln)
        if m:
            labelled = True
            listed.append(m.group(1).upper())
        elif labelled and _LISTING.match(ln) and not labelling.referenced([ln]):
            continue  # a file of the exhibit above it
        elif not _heading(ln):
            return None  # prose: this document is not an index
    return list(dict.fromkeys(listed)) or None


def _heading(line: str) -> bool:
    """A heading line of an index: in capitals ("SUPERIOR COURT OF CALIFORNIA", "INDEX OF EXHIBITS"), or a few
    words naming itself an index of exhibits ("Index of Exhibits to the Responses"), never a sentence."""
    letters = [c for c in line if c.isalpha()]
    if letters and all(c.isupper() for c in letters):
        return True
    return bool(_INDEX_WORDS.search(line)) and len(line.split()) <= 8 and not re.search(r"[;:.!?]\s*\S", line)


def index_files(folder: Path) -> dict[str, list[str]]:
    """Each delivered Word file that is an index of exhibits, with the labels it lists."""
    if not folder.is_dir():
        return {}
    out: dict[str, list[str]] = {}
    for p in sorted(folder.iterdir()):
        if p.is_file() and p.suffix.lower() == ".docx":
            listed = index_listing(_units_of(p))
            if listed is not None:
                out[p.name] = listed
    return out


def listed_labels(folder: Path) -> list[tuple[str, str]]:
    """(file, label) for every exhibit label the delivery's own files say it filed: each index of exhibits's
    listing (an index file's, or the index at the end of a delivered document) and each delivered exhibit
    PDF's name. The index is the primary record; a PDF's name corroborates it."""
    if not folder.is_dir():
        return []
    out: list[tuple[str, str]] = []
    for p in sorted(folder.iterdir()):
        if not p.is_file():
            continue
        if p.suffix.lower() == ".docx":
            units = _units_of(p)
            listed = index_listing(units)
            if listed is None and units is not None and units.unit("exhibit_index") is not None:
                listed = labelling.referenced([str(units.unit("exhibit_index").parts.get("whole", ""))])
            out += [(p.name, x) for x in listed or []]
        elif p.suffix.lower() == ".pdf" and file_label(p.name):
            out.append((p.name, file_label(p.name)))
    return out


def decided_roles(came: dict[str, dict[str, str]], folder: Path) -> dict[str, dict[str, str]]:
    """``came`` with each laid-out file's role decided from the file: an index of exhibits (``index_listing``)
    is ``exhibit_index``; a delivered PDF is an ``exhibit`` when its name carries a label or its delivery filed
    an index of exhibits; a Word file with numbered items or headed sections recorded as an exhibit or an
    index is a ``draft``. Every other file keeps the role its delivery recorded."""
    out = {k: dict(v) for k, v in came.items()}
    indexes = index_files(folder)
    with_index = {delivery_of(came, n) for n in indexes}
    for p in sorted(folder.iterdir()) if folder.is_dir() else []:
        if not p.is_file():
            continue
        row = out.setdefault(p.name, {"delivery": "", "role": ""})
        if row.get("role") in _KEPT_ROLES or p.name == companion.NAME:
            continue
        if p.name in indexes:
            row["role"] = INDEX_ROLE
        elif p.suffix.lower() == ".pdf" and (file_label(p.name) or row.get("delivery", "") in with_index):
            row["role"] = EXHIBIT_ROLE
        elif p.suffix.lower() == ".docx" and row.get("role") in (EXHIBIT_ROLE, INDEX_ROLE):
            units = _units_of(p)
            if units is not None and (units.items() or units.sections()):
                row["role"] = "draft"
    return out


def deliveries(ctx: Any, matter: str) -> dict[str, dict[str, str]]:
    """Each delivered file's delivery and role, by its laid-out name ({} when the Doorway does not say); each
    role decided from the file itself where the recorded one is missing or contradicts it (``decided_roles``)."""
    try:
        raw = ctx.read(DELIVERIES, {"matter": matter})
    except Exception:  # noqa: BLE001 - a Doorway with no such read: every delivered file is of one delivery
        return {}
    if not isinstance(raw, dict):
        return {}
    came = {str(k): {"delivery": str(v.get("delivery") or ""), "role": str(v.get("role") or ""),
                     **({"elsewhere": "1"} if v.get("elsewhere") else {})}
            for k, v in raw.items() if isinstance(v, dict)}  # fmt: skip
    try:
        folder = Path(str(ctx.read("delivered", {"matter": matter})["path"]))
    except Exception:  # noqa: BLE001 - no delivered folder to read: the recorded roles are all there is
        return came
    return decided_roles(came, folder)


def delivery_of(came: dict[str, dict[str, str]], name: str) -> str:
    """The job id of the delivery that filed ``name`` (``came``: ``deliveries``); "" when unknown."""
    return came.get(name, {}).get("delivery", "")


def refused(exc: Exception) -> str | None:
    """The declared stop for a cut the Doorway refused, or None for any other failure: a refusal reaches the
    step as an error of the pipe's own type (its text names the code), a page a file lacks as a KeyError."""
    text = str(exc)
    found = next((stop for code, stop in REFUSED_CUTS.items() if code in text), None)
    return found or (STOP_NO_SOURCE if isinstance(exc, KeyError) or text.startswith("KeyError") else None)


def _keep(ctx: Any, path: Path, name: str, local: str) -> dict[str, Any]:
    shutil.copyfile(path, Path(str(ctx.scratch())) / local)
    return dict(ctx.keep_file(name, local))


def pages_of(raw: Any, total: int) -> list[int] | None:
    """The pages a change names, in order, once each: whole numbers and ranges ("3-5", "3 to 5"), every one a
    page of a source of ``total`` pages; None when any is not (review 2026-12-07: "3-5" raised ValueError, and
    a page past the end was cut)."""
    out: set[int] = set()
    for p in raw if isinstance(raw, list) else [raw]:
        text = str(p).strip()
        m = _RANGE.match(text)
        if m:
            lo, hi = int(m.group(1)), int(m.group(2))
            if lo > hi:
                return None
            out |= set(range(lo, hi + 1))
        elif text.isdigit():
            out.add(int(text))
        else:
            return None
    if not out or min(out) < 1 or max(out) > total:
        return None
    return sorted(out)


def _source(change: dict[str, Any]) -> tuple[str, Any]:
    source = change.get("source") or {}
    if isinstance(source, str):  # the flat form: ``source`` the file's name, ``pages`` beside it
        return source, change.get("pages")
    return str(source.get("file") or ""), source.get("pages")


def _facts(ctx: Any, matter: str, file: str) -> dict[str, int] | None:
    """The Doorway's ``pdf_facts`` for a matter file, or None when it is not one the Doorway can cut."""
    try:
        facts = ctx.read("pdf_facts", {"matter": matter, "file": file})
        return {"bytes": int(facts["bytes"]), "pages": int(facts["pages"])}
    except Exception:  # noqa: BLE001 - a file not on the matter, not a PDF, or unreadable: never cut, held
        return None


def make(ctx: Any, matter: str, change: dict[str, Any], delivered: Path, label: str = "") -> dict[str, Any]:
    """The exhibit one change asks for, kept: ``{"exhibits": [{name, sha256, size, pages, file, label, title,
    revises?}], "stop": None | code, "touched": [delivered exhibit names]}``. A new exhibit is named
    ``label`` (discovery/exhibits.py ``exhibit_name``, the first draft's names), titled by the change's own
    ``title`` or its source file."""
    file, asked = _source(change)
    facts = _facts(ctx, matter, file) if file else None
    pages = pages_of(asked, facts["pages"]) if facts is not None else None
    if facts is None or pages is None:
        return {"exhibits": [], "stop": STOP_NO_SOURCE, "touched": []}
    named = str(change.get("exhibit") or "")
    if named:
        return _one_delivered(ctx, matter, change, delivered, named, file, pages, facts)
    per_page = facts["bytes"] / max(facts["pages"], 1)
    if per_page > MAX_KEPT_BYTES or not label:
        return {"exhibits": [], "stop": STOP_TOO_LARGE if label else STOP_NO_SOURCE, "touched": []}
    title = str(change.get("title") or "").strip() or labelling.title_of(file)
    try:
        parts = _new_parts(ctx, matter, file, pages, per_page, label, title)
    except Exception as exc:  # a refused cut holds under its declared stop; any other failure is raised
        stop = refused(exc)
        if stop is None:
            raise
        return {"exhibits": [], "stop": stop, "touched": []}
    if any(path.stat().st_size > MAX_KEPT_BYTES for _p, path in parts):
        return {"exhibits": [], "stop": STOP_TOO_LARGE, "touched": []}
    made = []
    for k, (part_pages, path) in enumerate(parts, start=1):
        name = labelling.exhibit_name(label, title, k, len(parts))
        kept = _keep(ctx, path, name, f"exhibit-{label}-{k}.pdf")
        made.append({**kept, "file": file, "pages": part_pages, "label": label, "title": title})
    return {"exhibits": made, "stop": None, "touched": []}


def _new_parts(
    ctx: Any, matter: str, file: str, pages: list[int], per_page: float, label: str, title: str
) -> list[tuple[list[int], Path]]:
    """A new exhibit's PDF parts: its cover first, as a first draft's exhibits open (discovery/exhibits.py
    ``make``), then the pages, halved by the estimate before any cut and again by what each cut weighs. A
    Doorway that serves no cover (a rehearsal's folder) cuts the pages alone."""
    cover = labelling.cover_bytes(ctx, matter, label, title)
    flat: list[tuple[str, Any]] = [(file, p) for p in pages]
    if cover is not None:
        flat.insert(0, (cutting.COVER, label))

    def weight(page: tuple[str, Any]) -> float:
        return float(cover or 0) if page[0] == cutting.COVER else per_page

    parts: list[tuple[list[int], Path]] = []
    for group in cutting.halves(flat, weight, MAX_KEPT_BYTES):
        for cut_pages, path in cutting.cut_across(ctx, matter, group, MAX_KEPT_BYTES):
            parts.append(([p for f, p in cut_pages if f != cutting.COVER], path))
    return parts


def _one_delivered(
    ctx: Any,
    matter: str,
    change: dict[str, Any],
    delivered: Path,
    named: str,
    file: str,
    pages: list[int],
    facts: dict[str, Any],
) -> dict[str, Any]:
    """A delivered exhibit with the pages appended after its own, or replaced by them; one exhibit, never
    split: past the ceiling (by the estimate, or by what the cut weighs) it is held."""
    have = delivered_exhibits(delivered)
    if named not in have:
        return {"exhibits": [], "stop": STOP_NO_SOURCE, "touched": []}
    append = change.get("mode") != "replace"
    guess = estimate(int(facts["bytes"]), int(facts["pages"]), len(pages), have[named] if append else 0)
    if guess > MAX_KEPT_BYTES:
        return {"exhibits": [], "stop": STOP_TOO_LARGE, "touched": [named]}  # nothing cut
    if append:
        own_facts = _facts(ctx, matter, named)
        if own_facts is None:
            return {"exhibits": [], "stop": STOP_NO_SOURCE, "touched": [named]}
        own = own_facts["pages"]
        query: dict[str, Any] = {
            "pieces": [{"file": named, "pages": list(range(1, own + 1))}, {"file": file, "pages": pages}]
        }
    else:
        query = {"file": file, "pages": pages}
    try:
        got = Path(str(ctx.read("cut_pages", {"matter": matter, **query})["path"]))
    except Exception as exc:  # a refused cut holds under its declared stop; any other failure is raised
        stop = refused(exc)
        if stop is None:
            raise
        return {"exhibits": [], "stop": stop, "touched": [named]}
    if got.stat().st_size > MAX_KEPT_BYTES:
        return {"exhibits": [], "stop": STOP_TOO_LARGE, "touched": [named]}
    kept = _keep(ctx, got, named, "exhibit-revised.pdf")
    return {"exhibits": [{**kept, "file": file, "pages": pages, "revises": named}], "stop": None, "touched": [named]}


def make_all(ctx: Any, matter: str, changes: list[dict[str, Any]], delivered: Path) -> dict[str, Any]:
    """Every exhibit the changes ask for, new ones labelled on from the delivered in their own scheme
    (``next_label``: letters after letters, numbers after numbers), in the changes' order:
    ``{"exhibits": [...], "stop": None | code, "touched": [...]}``. The first change held stops the rest:
    a revision files all its changes or none. Changes that touch no exhibit leave every exhibit as it is."""
    out: dict[str, Any] = {"exhibits": [], "stop": None, "touched": []}
    names = list(delivered_exhibits(delivered))
    for change in (c for c in changes if touches(c)):
        label = "" if change.get("exhibit") else labelling.next_label(names)
        got = make(ctx, matter, change, delivered, label)
        out["touched"] += got["touched"]
        if got["stop"]:
            return {**out, "exhibits": [], "stop": got["stop"]}
        out["exhibits"] += got["exhibits"]
        names += [e["name"] for e in got["exhibits"] if not e.get("revises")]
    return out
