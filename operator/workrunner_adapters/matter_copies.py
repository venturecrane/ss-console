"""What a staged result may not file because the matter already holds it, or because it is the very staging a
filing cut short (result_check ``run``, given an :class:`Against` by handover_from_worker ``stage_result`` and by
row_tools ``check``).

1. A NEW FILE THE MATTER ALREADY HOLDS is refused (``copy_of_matter_file``), naming the file and the folder it sits
   in, so the reply cites it there and nothing is filed for it (2026-12-23: a lead staged a large PDF the matter's
   own folder held, its upload was cut short, and the row could not end).

   IDENTITY. The matter's listing gives each file's id, name, byte count and folder, never a hash (seat_take
   ``op_matter_listing``). A file is a copy only when its bytes are proven the same as a listed file's: a listed file
   of the same byte count whose sha256, read by id now (seat ``read_sha``), equals the bytes the lead staged or the
   bytes code would file (the filing scrub can rewrite a PDF). The name is never read: a renamed copy is refused,
   and a different file under the same name never is, whatever its size. A listed file whose bytes cannot be read
   now is not refused on a guess; with no seat, only a copy the workspace laid out (``row_tools fetch``, prepare's
   Word files) is compared.

2. AFTER A FILING CUT SHORT (finish_from ``CUT_SHORT``: the finish could not prove one filing landed), the files the
   finish did file are carried (:attr:`Against.carried`): never filed again, never refused as copies, named in the
   reply by their real ids. The same files staged again as the cut-short staging (its own sha256s,
   ``Against.cut``) are refused (``restage_unchanged_after_cut_short``): they would end the same way. Refused a
   second time unchanged, the finding is ``fixable: false`` and bin/ops-monitor hands the row to SMD.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from workrunner_adapters.seat_calls import SeatCall

COPY = "copy_of_matter_file"
UNCHANGED = "restage_unchanged_after_cut_short"
#: Whether the matter holds a new file could not be read (its listing, or the bytes of a file of that size): the
#: result waits whole and is checked again next tick (handover_from_worker ``MATTER_UNREAD``), never filed blind.
UNREAD = "matter_files_unread"
CODES = (COPY, UNCHANGED, UNREAD)
#: Each read of a file's bytes by id, tried this many times before it counts as unread.
READ_TRIES = 2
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
    "Code could not read whether the matter already holds {what}, so nothing was filed or sent. Code reads the "
    "matter again on its next round and files once it can tell."
)
#: The finish's endings when it could not prove a filing landed (finish_from ``file_all``): a new file cut short
#: before its begin was recorded (never searched for by name), and a filing not read back as sent.
CUT_SHORT, UNPROVEN = "help_filing_cut_short", "help_filing_unproven"
CUT_ENDS = (CUT_SHORT, UNPROVEN)
#: The finish's own ending when it could not prove a filing landed (finish_from ``CUT_SHORT``, ``UNPROVEN``), said
#: to the lead by bin/ops-monitor (lead_says ``BY_VERB``, verb ``finish``).
CUT_SAY = (
    "Code began filing your result and could not prove one file reached the matter, so it stopped there: nothing more "
    "was filed, nothing was sent, and every file that did reach the matter stays filed once. End READY TO FILE again "
    "with every document the request asks for: code checks them against the matter as it is now, and names any the "
    "matter already holds, and where, for you to cite there."
)
#: The words beside their codes, spread into lead_says ``SAYS`` and ``BY_VERB`` (verb ``finish``).
SAYS = {COPY: COPY_SAY, UNCHANGED: UNCHANGED_SAY, UNREAD: UNREAD_SAY}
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

    @cached_property
    def listing(self) -> list[dict[str, Any]] | None:
        """The matter's files, or None when the seat could not list them (never a saved copy: absence unproven)."""
        got = self.list_files()
        return None if got is None else [f for f in got if isinstance(f, dict)]


#: Nothing to check against (a replay, a check with no seat): nothing is refused as a copy.
NOTHING = Against(list, lambda _fid: None)


def on_seat(seat: SeatCall | None, row: dict[str, Any], home: Path) -> Against:
    """What a result in ``home`` is checked against: with a seat, the matter now and what a filing cut short left
    (handover_from_worker ``cut_short``); with none (a replay), nothing."""
    from workrunner_adapters.handover_from_worker import cut_short  # it stages through result_check, which reads this

    return against(seat, row, home, cut_short(home)) if seat else NOTHING


def against(seat: SeatCall, row: dict[str, Any], home: Path, cut: dict[str, Any] | None = None) -> Against:
    """The matter as the seat lists it now (None when it cannot), its files' bytes read by id, once each, each read
    tried ``READ_TRIES`` times (None when it never answers)."""
    matter = str(row.get("matter_id") or "")
    read: dict[str, str | None] = {}

    def list_files() -> list[dict[str, Any]] | None:
        got = seat("matter_listing", {"matter_id": matter}) if matter else {"ok": True}
        files = got.get("files")
        return None if not got.get("ok") else files if isinstance(files, list) else []

    def sha_of(fid: str) -> str | None:
        for _ in range(READ_TRIES if fid not in read else 0):
            back = seat("read_sha", {"matter_id": matter, "file_id": fid})
            read[fid] = str(back["sha256"]) if back.get("ok") and back.get("sha256") else None
            if read[fid]:
                break
        return read[fid]

    return Against(list_files, sha_of, dict((cut or {}).get("carried") or {}), cut)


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
        if on.listing is None:
            out.append({"code": UNREAD, "file": name, "what": f'"{name}"'})
            continue
        sizes, unread = {len(raw), len(held)}, False
        for entry in (e for e in on.listing if _size(e) in sizes):
            got = on.sha_of(str(entry.get("id") or ""))
            unread = unread or got is None
            if got in mine:
                fid, there = str(entry.get("id")), str(entry.get("name") or "")
                what = f'"{there}" in {_where(entry)} (file id {fid})'
                out.append({"code": COPY, "file": name, "reference": there, "what": what})
                break
        else:
            out += [{"code": UNREAD, "file": name, "what": f'"{name}"'}] if unread else []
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
    pairs: list[tuple[str, bytes, bytes, bool]], on: Against
) -> tuple[list[dict[str, Any]], list[bool], list[dict[str, Any]]]:
    """``pairs``: each checked file's (name, bytes staged, bytes held, whether it is new). (the findings, for each file
    whether it is held to be filed, the receipts of the files carried as filed already)."""
    shas = [sha256(held).hexdigest() for _n, _r, held, _new in pairs]
    found = copies([(n, raw, held) for n, raw, held, new in pairs if new], on) + unchanged(shas, on)
    return found, [s not in on.carried for s in shas], [on.carried[s] for s in shas if s in on.carried]


def main(argv: list[str] | None = None) -> int:
    """``python -m workrunner_adapters.matter_copies <code>``: the finish's words for its ending ``code`` on one line
    (bin/ops-monitor's resume), or an empty line for any other."""
    import sys

    given = sys.argv[1:] if argv is None else argv
    print(BY_VERB.get(("finish", given[0]), "") if given else "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

__all__ = ["CODES", "COPY", "COPY_SAY", "CUT_ENDS", "CUT_SAY", "CUT_SHORT", "UNPROVEN", "NOTHING", "UNCHANGED", "UNCHANGED_SAY", "UNREAD", "UNREAD_SAY", "Against", "against", "copies", "on_seat",
           "sort_out", "unchanged"]  # fmt: skip
