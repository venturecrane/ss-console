"""One scene per filing kind of work, for the filing goldens (``test_filing_goldens.py``).

A scene is a matter on a ``filing_kit.RecordingSeat`` and the kind's own filing
call, set up for one ENDING. Each kind's call is the entry point the kind of work
itself makes, with the arguments it makes it with:

* ``litigation``: ``litigation.deliver.file_workbook``, the list and then its
  per-case copy under its own record (``litigation/bookstages.py``);
* ``library``: ``library_setup.file.file_library`` through ``WriteLimited``.

(The chronology, update, records-review, demand, drafting and revision filings
were the seat's own runs; they were removed with the seat's closed routes,
2026-12-14.)

What a kind of work does with the result (hold, fail, the next stage) is the kind's,
not the filing's, and is held by the kind endings set instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from filing_kit import LibraryClient, RecordingSeat
from jobs_testkit import doc_row

MATTER = "00000000-0000-4000-8000-000000000001"
LIB = "00000000-0000-4000-8000-00000000a11b"
UPPER, NO_EXT, WHOLE = "shape_upper_ext", "shape_no_ext", "shape_ext_on_name"


@dataclass
class Scene:
    seat: RecordingSeat
    run: Callable[[], Any]
    #: The name the fault and the corrupt bytes target: the first file sent.
    first: str
    root: Path
    #: Rebuilds the first file with other bytes (and its manifest row), as a
    #: kind of work re-run between two attempts would; None where nothing is rebuilt.
    rebuild: Callable[[], None] | None = None
    #: Renders the first file again on a later day (another dated name, other
    #: bytes) and files that instead; None where no kind of work does.
    later: Callable[[], None] | None = None


REBUILT = b" (rebuilt)"


def rebuild_file(path: Path) -> Callable[[], None]:
    return lambda: path.write_bytes(path.read_bytes() + REBUILT)


def shaped(name: str, ending: str) -> str:
    """The first file's name in the ending's shape."""
    stem, _dot, ext = name.rpartition(".")
    if ending == UPPER:
        return f"{stem}.{ext.upper()}"
    if ending == NO_EXT:
        return stem
    return name


def _seat(root: Path, ending: str, watch: list[Path]) -> RecordingSeat:
    seat = RecordingSeat()
    seat.root, seat.watch, seat.whole_names = root, watch, ending == WHOLE
    return seat


def _firm_row(seat: RecordingSeat, fid: str, name: str, folder: str, data: bytes) -> None:
    """A file the firm (not this run) put in ``folder``: other bytes, same size."""
    seat.docs.append(doc_row(fid, name, folder, len(data)))
    seat.blobs[fid] = bytes(b ^ 0x55 for b in data)


# ---- a standing folder ------------------------------------------------------------------
def _standing(root: Path, ending: str, calls: list[tuple[str, str, str, bytes, str]]) -> Scene:
    """``calls``: (matter, folder name, file name, bytes, record) in the kind's order."""
    from tasks.litigation import deliver

    data = root / "job-data"
    data.mkdir(parents=True, exist_ok=True)
    seat = _seat(root, ending, [data / c[4] for c in calls])
    first = shaped(calls[0][2], ending)
    calls = [(calls[0][0], calls[0][1], first, calls[0][3], calls[0][4]), *calls[1:]]
    if ending in ("folder_taken", "name_taken"):
        seat.folders.append({"id": "fold-standing", "name": calls[0][1], "parentId": None, "path": "/x"})
    if ending == "name_taken":
        _firm_row(seat, "firm-3", first, "fold-standing", calls[0][3])
    for _m, _f, name, body, _r in calls:
        (data / "out").mkdir(exist_ok=True)
        (data / "out" / name).write_bytes(body)

    def run() -> list[dict[str, Any]]:
        return [
            deliver.file_workbook(seat, m, f, data / "out" / n, data, seat.log, pause=0, record=r)
            for m, f, n, _b, r in calls
        ]

    return Scene(seat, run, first, root, rebuild_file(data / "out" / first))


def litigation(root: Path, ending: str, _mp: Any) -> Scene:
    return _standing(
        root,
        ending,
        [
            (
                LIB,
                "Litigation Status",
                "Litigation Status 2026-11-13 (Operator 0000c3).xlsx",
                b"PK list",
                "delivery.json",
            ),
            (
                LIB,
                "Litigation Status",
                "Litigation Status 2026-11-13 by case.xlsx",
                b"PK per case",
                "delivery-percase.json",
            ),
        ],
    )


# ---- the library ------------------------------------------------------------------------
def library(root: Path, ending: str, mp: Any) -> Scene:
    import library_setup_testkit as lk
    from tasks.library_setup import file as file_mod

    root.mkdir(parents=True, exist_ok=True)
    lk.customer_yaml(root / "customer.yaml", mp)
    seat = _seat(root, ending, [])
    client = LibraryClient(seat, lk.LIB_MATTER, lk.LIB_NUMBER, lk.FOLDER, "Document Library")
    name = "Template - Memo.docx"
    if ending == "name_taken":
        seat.docs.append(doc_row("lib-7", name, lk.FOLDER, len(b"the old memo")))
        seat.blobs["lib-7"] = b"the old memo"
    made = b"the made memo template"

    def run() -> Any:
        return file_mod.file_library(file_mod.WriteLimited(client), "memo", None, made, pause=lambda _s: None)

    return Scene(seat, run, name, root)


WORK_KINDS: dict[str, Callable[[Path, str, Any], Scene]] = {
    "litigation": litigation,
    "library": library,
}

__all__ = ["WORK_KINDS", "MATTER", "Scene", "shaped"]
