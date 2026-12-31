"""What a request's own folder (``~/workrunner/<row>/``) says of it, read one way by all who ask: the kind of document
it is (:func:`row_kind`), the pages read of its matter (:func:`chronology_record`), a file it saves (:class:`File`).

Its own module so the chronology's accuracy check (result_bar.py), which every save of a chronology runs, loads none of
the older route's code (result_check.py, handed_task.py, seat_task.py); those import these from here. Import nothing of
theirs here: tests/test_result_bar.py fails when the check loads one of them again.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from records_contract import filing_check

#: Where ``list`` and ``fetch`` lay the case's files out, apart from ``run_task``'s ``<home>/matter`` (a file).
CASE_FILES = "case-files"
#: The seat's document class -> the pack's kind that does it. A class whose kind the pack does not
#: hold ends the task ``kind_not_built:<class>``, which the claim holds and the tick mails: never a skip.
KIND_OF = {
    "discovery_response": "discovery_responses",
    "discovery_set": "discovery_set",
    "mediation_brief": "mediation_brief",
    # The pack cannot call a kind "memo": that is one of the runner's own words (test_c_names_nothing.py).
    "memo": "legal_memo",
    "depo_outline": "depo_outline",
    # Asked for by the firm on 2026-12-03; each value it states is checked on its cited page.
    "pleadings_chart": "pleadings_chart",
    "osc_response": "osc_response",
}
#: The pack's kind for a row with a kind of work and no document class (its library slots and runaway stop).
TASK_KINDS = {"medchron": "medical_chronology", "demand": "demand_letter"}
#: The firm's library slot of each demand variant: its base, examples and rules (tasks/library_setup).
DEMAND_SLOT = "demand_letter.{variant}"
DEMAND_VARIANTS = ("pre_suit", "litigation")


@dataclass
class File:
    """One file to file: its bytes, the name and folder code gives it, and for a new version the file it replaces."""

    src: str
    data: bytes
    name: str
    folder: str = ""
    file_id: str = ""
    base_sha256: str = ""
    base: bytes | None = None
    task: str = ""

    def doc(self, matter: str) -> filing_check.Document:
        return filing_check.Document(self.name, self.data, matter, revises=self.file_id)


def row_kind(row: dict[str, Any]) -> str:
    """The pack's kind (packs/law_ca/kinds/<kind>) of a row's document: its document class's, else its kind's, ""
    for neither. What its format check (result_check) reads, and its runaway stop after the kind's own
    (handed_task ``kind_cap_usd``)."""
    klass = str(row.get("document_class") or "")
    work_kind = str((row.get("envelope") or {}).get("work_kind") or "")
    return KIND_OF.get(klass, klass) if klass else TASK_KINDS.get(work_kind, "")


#: A matter prepare read (prepare_matter.py, the half-price reading): a chronology's page debit is made from it.
PREPARED = "prepared"


def matter_records(home: Path) -> Path:
    """Where prepare keeps chron_records' lay-out of the row's matter (its manifest.json): outside the row's home,
    so the worker's task names prepared/ only (prepare_reads ``records_dir``)."""
    from document_deliverables.support.prepare_reads import records_dir

    return records_dir(home)


def chronology_record(home: Path, row: dict[str, Any], *, filed: bool = True) -> dict[str, Any] | str:
    """The chronology's debit for a handed request delivery that files a chronology document: the covered set and the
    pages read of each covered matter file, as the seat records it (handover_return). ``{}`` for a row that is not
    a chronology, or a delivery that files nothing (an answer); ``{"chronology": {...}}`` for one; a code the lead
    can act on when nothing was read.

    Built from what was really read, by either route: the pages ``row_tools read`` saved (``pages/<file id>/``),
    and the pages prepare read (prepared/index.json ``read``, through the lay-out's manifest at
    :func:`matter_records` when prepare made one, chron_delivery.matter_rows unchanged). A file is covered only when
    every page of it was read, by either route or both together; the matter listing
    (``row_tools list``, case-files/listing.json) names the rest as uncovered. The seat drops what an earlier delivery
    on the matter already covered, so the same pages are never paid twice."""
    if not filed or str((row.get("envelope") or {}).get("work_kind") or "") != "medchron":
        return {}
    got = chronology_now(home)
    return got if isinstance(got, str) else {"chronology": got}


def chronology_now(home: Path) -> dict[str, Any] | str:
    """The chronology debit of :func:`chronology_record`, read from the row's home as it is now; or the code.

    Only the matter's own files (``row_tools list``) read cover to cover are debited, each with the pages read of it:
    pages read of a file not covered, or of a file that is not the matter's (a copy of a document the workspace
    filed), are not, so the record never names a read file its covered set leaves out (the seat's
    ``chronology_bad_record``, 2026-12-17). The finish reads it again before each delivery (handover_finish), so a
    record staged before a read was corrected is never sent as it was. A finished recipe run's reading
    (row_recipe.py, its ``record.json``: covered, uncovered and the pages read, by the matter's file ids) is debited
    too: the recipe read the matter, and a lead that checked its output read only what it needed (2026-12-21)."""
    try:
        read, covered = _prepared_reads(home)
        rows = _prepared_rows(home, covered, read)
    except (OSError, ValueError, TypeError, KeyError):
        return "chronology_unread"
    debit = {str(r["file_id"]): set(r["pages"]) for r in rows["read"]}
    done = set(rows["covered"])
    matter = _listed_ids(home)
    for fid, pages in _tool_reads(home).items():
        if fid not in matter:
            continue  # not one of the matter's files: never debited
        debit.setdefault(fid, set()).update(pages)
        if _every_page(_page_count(home, fid), debit[fid]):
            done.add(fid)
    for run in _recipe_records(home):  # what a finished recipe run read: its delivery record's own debit
        for r in run.get("read") or []:
            if isinstance(r, dict) and r.get("file_id"):
                debit.setdefault(str(r["file_id"]), set()).update(int(p) for p in r.get("pages") or [])
        got = run.get("covered")
        cov: dict[str, Any] = got if isinstance(got, dict) else {}
        done |= {str(f) for f in cov.get("covered") or []} | {str(f) for f in run.get("covered_unread") or []}
        matter |= {str(f) for f in cov.get("uncovered") or []}
    listed = matter | set(rows["uncovered"]) | done
    if not done:
        return "chronology_no_file_read_whole"  # a chronology covers what was read cover to cover, nothing less
    record: dict[str, Any] = {
        "covered": {"covered": sorted(done), "uncovered": sorted(listed - done), "pulled": len(listed)},
        "read": [{"file_id": f, "pages": sorted(debit[f])} for f in sorted(done) if debit.get(f)],
    }
    unread = sorted(f for f in done if not debit.get(f))
    if unread:
        record["covered_unread"] = unread
    return record


def _recipe_records(home: Path) -> list[dict[str, Any]]:
    """The delivery record of every recipe run that finished (``recipe/recipe-<n>/``, ending ``done ...``)."""
    from document_deliverables.support.result_bar import endings

    out = []
    for folder, end in endings(home):
        try:
            got = json.loads((folder / "record.json").read_text(encoding="utf-8")) if end.startswith("done ") else None
        except (OSError, ValueError):
            got = None
        if isinstance(got, dict):
            out.append(got)
    return out


def _prepared_reads(home: Path) -> tuple[dict[str, set[int]], set[str]]:
    """(pages prepare read by file id, the files it read every page of), from prepared/index.json."""
    path = home / PREPARED / "index.json"
    if not path.is_file():
        return {}, set()
    index = json.loads(path.read_text(encoding="utf-8"))
    from document_deliverables.support import chron_records

    manifest = matter_records(home) / chron_records.MANIFEST
    laid = json.loads(manifest.read_text(encoding="utf-8")).get("files") or [] if manifest.is_file() else []
    ids = {str(m.get("file")): str(m.get("file_id") or "") for m in laid}  # an index entry's id, by the lay-out
    counts = {str(m.get("file")): m.get("page_count") for m in laid}
    read: dict[str, set[int]] = {}
    covered: set[str] = set()
    for f in index.get("files") or []:
        fid = str(f.get("file_id") or "") or ids.get(str(f.get("name")), "")
        pages = {int(p) for p in f.get("read") or []}
        if fid and pages:
            read[fid] = pages
            if _every_page(f.get("pages") or counts.get(str(f.get("name"))), pages):
                covered.add(fid)
    return read, covered


def _prepared_rows(home: Path, covered: set[str], read: dict[str, set[int]]) -> dict[str, Any]:
    """prepare's reads as chron_delivery.matter_rows groups them, when prepare laid the matter out; else as read."""
    from document_deliverables.support import chron_records

    records = matter_records(home)
    if (records / chron_records.MANIFEST).is_file():
        from document_deliverables.support.chron_delivery import (
            matter_rows,
        )  # it loads seat_task: only where prepare ran

        return matter_rows(records, [], covered, read)
    rows = [{"file_id": f, "pages": sorted(read[f])} for f in sorted(covered)]
    return {"covered": sorted(covered), "read": rows, "covered_unread": [], "uncovered": sorted(set(read) - covered)}


def _every_page(count: Any, read: set[int]) -> bool:
    """Whether every page of a file of ``count`` pages was read: a file whose pages are not known is not."""
    return isinstance(count, int) and count > 0 and set(range(1, count + 1)) <= read


def _page_count(home: Path, fid: str) -> int | None:
    """The pages of the file ``row_tools fetch`` laid out (``case-files/files/<file id> <name>``): the pages a picture
    makes in an exhibit (tasks/drafting/exhibit_image.py; one, where no picture library is installed), else a PDF's by
    its bytes, whatever it is named; else None."""
    from document_deliverables.support.chron_records import IMAGES, is_pdf, pdf_pages
    from document_deliverables.support.exhibit_check import tasks_module

    found = sorted((home / CASE_FILES / "files").glob(f"{fid} *"))
    if not found:
        return None
    if is_pdf(found[0]):
        return pdf_pages(found[0])
    count = tasks_module("drafting/exhibit_image.py").pages(found[0])
    return count or (1 if found[0].suffix.lower() in IMAGES else None)


def _tool_reads(home: Path) -> dict[str, set[int]]:
    """The pages ``row_tools read`` saved, by file id (``pages/<file id>/<n>.txt``)."""
    out: dict[str, set[int]] = {}
    for p in (home / "pages").glob("*/*.txt") if (home / "pages").is_dir() else []:
        if p.stem.isdigit():
            out.setdefault(p.parent.name, set()).add(int(p.stem))
    return out


def _listed_ids(home: Path) -> set[str]:
    """Every file on the matter as ``row_tools list`` read it (case-files/listing.json); none before it was listed."""
    try:
        listed = json.loads((home / CASE_FILES / "listing.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {str(f.get("id")) for f in listed if isinstance(f, dict) and f.get("id") and not f.get("deleted")}
