"""What a staged result may not file because the matter already holds it, or because it is the very staging a
filing cut short (result_check ``run``, given an :class:`Against` by handed_from_worker ``stage_result`` and by
row_tools ``check``).

1. A NEW FILE THE MATTER ALREADY HOLDS is refused (``copy_of_matter_file``), naming the file and the folder it sits
   in, so the reply cites it there and nothing is filed for it (2026-12-23: a lead staged a large PDF the matter's
   own folder held, its upload was cut short, and the row could not end).

   IDENTITY. The matter's listing gives each file's id, name, byte count and folder, never a hash (seat_take
   ``op_matter_listing``). A file is a copy only when its bytes are proven the same as a listed file's: a listed file
   of the same byte count whose sha256, read by id now (seat ``read_sha``), equals the bytes the lead staged or the
   bytes code would file (the filing scrub can rewrite a PDF). The name is never read: a renamed copy is refused,
   and a different file under the same name never is, whatever its size. Each listed file is read at most once a
   check, and a sha256 read is kept by file id, size and change time (``SHAS``; with no real change time, never kept), so it is not downloaded again. A
   listing, or a same-size file's bytes, that cannot be read holds the result (``UNREAD``) for at most
   verify_wait ``WAIT_S`` from the first such check (``WAITS``); past that the staged file is filed as new with a
   note that its identity was not proven (``IDENTITY_UNPROVEN``): a possible second copy, never an undelivered
   document. A listed file of no bytes, or none listed, is never of a staged file's size.

2. AFTER A FILING CUT SHORT (finish_from ``CUT_SHORT``: the finish could not prove one filing landed), the files the
   finish did file are carried (:attr:`Against.carried`): never filed again, never refused as copies, named in the
   reply by their real ids. The same files staged again as the cut-short staging (its own sha256s,
   ``Against.cut``) are refused (``restage_unchanged_after_cut_short``): they would end the same way. Refused a
   second time unchanged, the finding is ``fixable: false`` and bin/ops-supervisor hands the row to SMD.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from document_deliverables.seat.calls.seat_calls import SeatCall

COPY = "copy_of_matter_file"
UNCHANGED = "restage_unchanged_after_cut_short"
#: Whether the matter holds a new file could not be read (its listing, or the bytes of a file of that size): the
#: result waits whole and is checked again next tick (handed_from_worker ``MATTER_UNREAD``), never filed blind.
UNREAD = "matter_files_unread"
#: A note, never a refusal: a new file filed as new although whether the matter held it could not be read.
IDENTITY_UNPROVEN = "matter_identity_unproven"
CODES = (COPY, UNCHANGED, UNREAD)
#: In the row's home: listed files' sha256s by id, size and change time; when each staged file was first unread.
SHAS, WAITS = "matter-shas.json", "matter-unread.json"
#: The refusal's own words: where the matter holds the file, and what to do instead.
COPY_SAY = (
    "The matter already holds this file, byte for byte, as {what}. Stage nothing for it: take it out of result.json "
    '"files", cite it there by that name and folder in your message, and end READY TO FILE again.'
)
UNCHANGED_SAY = (
    "Your last result was filed in part: the files that reached the matter stay filed once, and {what} was cut "
    "short and may not have reached it. Staged again exactly as before, it would end the same way. Take out only a "
    "file the matter already holds (the check names each, and where it sits) and cite it there in your message; "
    "every document the request asks for stays in. If nothing can change, end READY TO FILE again with the same "
    "files: the row is then handed to SMD, and nothing more is filed or sent."
)
UNREAD_SAY = (
    "Code could not read whether the matter already holds {what}, so nothing was filed or sent yet. Code reads the "
    "matter again on its next rounds, and files it as new if it still cannot tell."
)
IDENTITY_UNPROVEN_SAY = (
    "Whether the matter already held {what} could not be read before the wait ran out, so it was filed as new; a "
    "copy of it may sit on the matter beside it."
)
#: The finish's endings when it could not prove a filing landed (finish_from ``file_all``): a new file cut short
#: before its begin was recorded (never searched for by name), and a filing not read back as sent.
CUT_SHORT, UNPROVEN = "help_filing_cut_short", "help_filing_unproven"
CUT_ENDS = (CUT_SHORT, UNPROVEN)
#: The finish's own ending when it could not prove a filing landed (finish_from ``CUT_SHORT``, ``UNPROVEN``), said
#: to the lead by bin/ops-supervisor (lead_says ``BY_VERB``, verb ``finish``).
CUT_SAY = (
    "Code began filing your result and could not prove one file reached the matter, so it stopped there: nothing more "
    "was filed, nothing was sent, and every file that did reach the matter stays filed once. End READY TO FILE again "
    "with every document the request asks for: code checks them against the matter as it is now, and names any the "
    "matter already holds, and where, for you to cite there."
)
#: The words beside their codes, spread into lead_says ``SAYS`` and ``BY_VERB`` (verb ``finish``).
SAYS = {COPY: COPY_SAY, UNCHANGED: UNCHANGED_SAY, UNREAD: UNREAD_SAY, IDENTITY_UNPROVEN: IDENTITY_UNPROVEN_SAY}
BY_VERB = {("finish", end): CUT_SAY for end in CUT_ENDS}
TOP = "the matter's top folder"


@dataclass
class Against:
    """What a result is checked against: the matter's files now (read once, when a new file needs them), how a
    listed file's bytes are read, and what a filing cut short already filed."""

    list_files: Callable[[], list[dict[str, Any]] | None]
    sha_of: Callable[[str], str | None]
    #: sha256 -> the receipt of a file this row's cut-short finish filed (file_id, name, bytes, sha256, revises?).
    carried: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: The cut-short staging: its sorted sha256s ("staged"), the file it could not prove ("name"), and whether the
    #: last check already refused it unchanged ("again").
    cut: dict[str, Any] | None = None
    #: (a staged file's sha256, whether its match is unread now) -> whether it has been unread past the bound.
    waited: Callable[[str, bool], bool] = lambda _sha, _unread: False
    #: The matter's folders and its files' folders (matter_folders ``read``), read once when a new file names one;
    #: None when unread: no ambiguity is found at check time then, and the filing itself waits for them (``target``).
    list_folders: Callable[[], dict[str, Any] | None] = lambda: None

    @cached_property
    def folders(self) -> dict[str, Any] | None:
        return self.list_folders()

    @cached_property
    def listing(self) -> list[dict[str, Any]] | None:
        """The matter's files, or None when the seat could not list them (never a saved copy: absence unproven)."""
        got = self.list_files()
        return None if got is None else [f for f in got if isinstance(f, dict)]


#: Nothing to check against (a replay, a check with no seat): nothing is refused as a copy.
NOTHING = Against(list, lambda _fid: None)


def on_seat(seat: SeatCall | None, row: dict[str, Any], home: Path) -> Against:
    """What a result in ``home`` is checked against: with a seat, the matter now and what a filing cut short left
    (handed_from_worker ``cut_short``); with none (a replay), nothing."""
    from document_deliverables.support.handed_from_worker import (
        cut_short,
    )  # it stages through result_check, which reads this

    return against(seat, row, home, cut_short(home)) if seat else NOTHING


def against(seat: SeatCall, row: dict[str, Any], home: Path, cut: dict[str, Any] | None = None) -> Against:
    """The matter as the seat lists it now (None when it cannot), its files' bytes read by id at most once a check
    (None when that read fails), a proven read kept by id, size and change time; the bound on an unread match."""
    matter = str(row.get("matter_id") or "")
    read: dict[str, str | None] = {}
    version: dict[str, str] = {}
    kept = _load(home / SHAS)

    def list_files() -> list[dict[str, Any]] | None:
        got = seat("matter_listing", {"matter_id": matter}) if matter else {"ok": True}
        files = got.get("files")
        if not got.get("ok"):
            return None
        files = files if isinstance(files, list) else []
        version.update(
            {
                str(f.get("id")): f"{f.get('size')}|{f['modified']}"
                for f in files
                if isinstance(f, dict) and f.get("modified")
            }
        )  # no change time: none kept
        return files

    def sha_of(fid: str) -> str | None:
        if fid not in read:
            was = kept.get(fid)
            if isinstance(was, dict) and was.get("version") == version.get(fid) and was.get("sha256"):
                read[fid] = str(was["sha256"])  # proven before, unchanged since: not downloaded again
                return read[fid]
            back = seat("read_sha", {"matter_id": matter, "file_id": fid})
            read[fid] = str(back["sha256"]) if back.get("ok") and back.get("sha256") else None
            if read[fid] and fid in version:
                kept[fid] = {"version": version[fid], "sha256": read[fid]}
                _save(home / SHAS, kept)
        return read[fid]

    def waited(sha: str, unread: bool) -> bool:
        from document_deliverables.support.verify_wait import WAIT_S

        waits = _load(home / WAITS)
        if not unread:
            if waits.pop(sha, None) is not None:
                _save(home / WAITS, waits)
            return False
        first = waits.setdefault(sha, time.time())
        _save(home / WAITS, waits)
        return time.time() - float(first) > WAIT_S

    def folders() -> dict[str, Any] | None:
        from document_deliverables.support import matter_folders

        return matter_folders.read(seat, matter) if matter else None

    return Against(list_files, sha_of, dict((cut or {}).get("carried") or {}), cut, waited, folders)


def _load(path: Path) -> dict[str, Any]:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _save(path: Path, data: dict[str, Any]) -> None:
    try:
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    except OSError:
        pass  # a cache and a clock: unsaved, the next check reads again and the bound starts later


def _where(entry: dict[str, Any]) -> str:
    folder = str(entry.get("folder") or "").strip("/")
    return f'the folder "{folder}"' if folder else TOP


def copies(new: list[tuple[str, bytes, bytes]], on: Against) -> list[dict[str, Any]]:
    """``new``: each new file's (name, the bytes staged, the bytes code would file). One finding per file the matter
    holds byte for byte, naming where; per file whose match could not be read (the listing, or the bytes of a file of
    its size), ``UNREAD``; a carried file (filed by this row) is never one."""
    out = []
    for name, raw, held in new:
        mine = {sha256(raw).hexdigest(), sha256(held).hexdigest()}
        if mine & set(on.carried):
            continue
        sizes, unread = {len(raw), len(held)} - {0}, on.listing is None
        for entry in (e for e in on.listing or [] if _size(e) in sizes):
            got = on.sha_of(str(entry.get("id") or ""))
            unread = unread or got is None
            if got in mine:
                fid, there = str(entry.get("id")), str(entry.get("name") or "")
                what = f'"{there}" in {_where(entry)} (file id {fid})'
                out.append({"code": COPY, "file": name, "reference": there, "what": what})
                unread = False
                break
        past = on.waited(sha256(held).hexdigest(), unread)
        if unread:  # held until the bound; past it, filed as new and said so
            out.append({"code": IDENTITY_UNPROVEN if past else UNREAD, "file": name, "what": f'"{name}"'} |
                       ({"note": True} if past else {}))  # fmt: skip
    return out


def _size(entry: dict[str, Any]) -> int | None:
    try:
        return int(entry.get("size"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def unchanged(shas: list[str], on: Against) -> list[dict[str, Any]]:
    """The cut-short staging staged again as it was: refused, ``fixable: false`` the second time."""
    cut = on.cut or {}
    if not cut.get("staged") or sorted(shas) != sorted(map(str, cut["staged"])):
        return []
    name = str(cut.get("name") or "")
    return [{"code": UNCHANGED, "file": name, "what": f'"{name}"', "fixable": not cut.get("again")}]


def sort_out(
    pairs: list[tuple[str, bytes, bytes, str | None]], on: Against
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[bool], list[dict[str, Any]]]:
    """``pairs``: each checked file's (name, bytes staged, bytes held, its folder name, or None for a new version).
    (the findings, the notes (``IDENTITY_UNPROVEN``), for each file whether it is held to be filed, the receipts of
    the files carried as filed already)."""
    from document_deliverables.support import matter_folders

    shas = [sha256(held).hexdigest() for _n, _r, held, _f in pairs]
    new = [
        (n, raw, held, fo)
        for n, raw, held, fo in pairs
        if fo is not None and sha256(held).hexdigest() not in on.carried
    ]
    found = copies([(n, raw, held) for n, raw, held, _fo in new], on) + unchanged(shas, on)
    if new and on is not NOTHING and (held_in := on.folders) is not None:  # unread: the filing waits for it
        found += matter_folders.ambiguous([(n, fo) for n, _r, _h, fo in new], held_in["folders"], held_in["files"])
    notes = [f for f in found if f.pop("note", False)]
    kept = [s not in on.carried for s in shas]
    return [f for f in found if f not in notes], notes, kept, [on.carried[s] for s in shas if s in on.carried]


def keep(raw: list[Any], files: list[Any], on: Against) -> tuple[list[Any], list[dict], list[dict], list[dict]]:
    """result_check ``run``: of the checked ``files`` (each beside its staged ``raw``), those held to be filed, then
    :func:`sort_out`'s findings, notes and receipts carried."""
    pairs = [(h.name, r.data, h.data, None if h.file_id else h.folder) for r, h in zip(raw, files, strict=True)]
    found, notes, kept, carried = sort_out(pairs, on)
    return [f for f, k in zip(files, kept, strict=True) if k], found, notes, carried


def keep_each(raw: list[Any], files: list[Any], seat: SeatCall | None, row: dict[str, Any], home: Path) -> Any:
    """:func:`keep`, each file against the matter of the task it is for: the row's, unless its task has another."""
    on = {t["id"]: t["matter_id"] for t in row.get("tasks") or [] if t["matter_id"]}
    apart: dict[str, list[tuple[Any, Any]]] = {}
    for pair in zip(raw, files, strict=True):
        apart.setdefault(on.get(pair[1].task) or str(row.get("matter_id") or ""), []).append(pair)
    out: tuple[list[Any], list[dict], list[dict], list[dict]] = ([], [], [], [])
    for matter, pairs in apart.items():
        got = keep([r for r, _f in pairs], [f for _r, f in pairs], on_seat(seat, {**row, "matter_id": matter}, home))
        for every, some in zip(out, got, strict=True):
            every.extend(some)
    return out


def main(argv: list[str] | None = None) -> int:
    """``python -m document_deliverables.support.matter_copies <code>``: the finish's words for its ending ``code`` on one line
    (bin/ops-supervisor's resume), or an empty line for any other."""
    import sys

    given = sys.argv[1:] if argv is None else argv
    from document_deliverables.support.lead_says import BY_VERB as WORDS  # every finish ending's words, one home

    print(WORDS.get(("finish", given[0]), "") if given else "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

__all__ = ["CODES", "COPY", "IDENTITY_UNPROVEN", "SHAS", "WAITS", "COPY_SAY", "CUT_ENDS", "CUT_SAY", "CUT_SHORT", "UNPROVEN", "NOTHING", "UNCHANGED", "UNCHANGED_SAY", "UNREAD", "UNREAD_SAY", "Against", "against", "copies", "keep", "keep_each", "on_seat",
           "sort_out", "unchanged"]  # fmt: skip
