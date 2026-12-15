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
from packs.law_ca.discovery import exhibits as labelling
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
    """The delivered exhibits by file name, with their sizes, as the revision's ``delivered`` read lays them."""
    if not delivered.is_dir():
        return {}
    return {p.name: p.stat().st_size for p in delivered.iterdir() if p.is_file() and _EXHIBIT.match(p.name)}


def deliveries(ctx: Any, matter: str) -> dict[str, dict[str, str]]:
    """Each delivered file's delivery and role, by its laid-out name ({} when the Doorway does not say)."""
    try:
        raw = ctx.read(DELIVERIES, {"matter": matter})
    except Exception:  # noqa: BLE001 - a Doorway with no such read: every delivered file is of one delivery
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): {"delivery": str(v.get("delivery") or ""), "role": str(v.get("role") or "")}
            for k, v in raw.items() if isinstance(v, dict)}  # fmt: skip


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
