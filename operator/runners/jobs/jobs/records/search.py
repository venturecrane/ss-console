"""Which file to read for each record, what each read may cost, and what each
(record, file) end state means. Every end state is decided HERE, in
:func:`_try` and :func:`locate`, never by accident of a later stage:

====  ==========================================================  ==============================================
 id   the (record, file) pair ends with                           the record's outcome
====  ==========================================================  ==============================================
 A    every page read, record found                               cut the ranges, attached
 B    every page read, record established absent                  "Not found"; the next candidate is tried
 C    pages declined for good, record found on the read pages     cut, attached; "N pages ... could not be read";
                                                                  that file's declined pages never read again
 D    pages declined for good, record not found on the read ones  "Not established" with the closest sections;
                                                                  the next candidate if one exists
 E    pages a no-progress pass could not reach (``notReached``)   found on the read pages: cut, "N pages ... were
                                                                  not read". Not found: the record holds
                                                                  ``match_unsettled: <file> N pages not read``.
                                                                  The SHARED index is never told they are
                                                                  unreadable: a page this job did not reach is
                                                                  this job's state, not the file's
 F    the file's first read would pass what is left of the cap    nothing is read. If its index already holds
                                                                  read pages, the match is asked once on them:
                                                                  found there, it is an E found (cut, "N pages
                                                                  ... were not read"). Otherwise the next file
                                                                  is tried, and ``per_job_cap_usd: <file> N
                                                                  pages`` holds the record only if no file
                                                                  answers it
 G    the cap trips mid-file, or on a whole file's match          pages already read stay in the index; as F
                                                                  (the match case says "the match was not asked")
 H    the match call itself fails (``matchError``)                the next candidate; with none left, the record
                                                                  holds ``match_unsettled: <file> the match did
                                                                  not answer``. Never the whole job
 I    the same file is a candidate for two records                one index build; the second record only asks
                                                                  its own match
====  ==========================================================  ==============================================

"Cut" in A, C, E and F means the pages the match named. Files named for the
document a record asks for (``rank.names_the_document``) are tried first,
fewest extra name words first (:func:`order`); a find in one goes whole only
when every page of it was read and its name IS the document
(``rank.is_the_document``) or the find covers :data:`WHOLE_SHARE` of its pages
(:func:`whole_or_cut`). Internal papers are never candidates (``rank.internal``).

A record no file on the matter is named for (``rank.py``) holds before
anything is read: ``scope_unresolved: no file on the matter is named for this
record``. The month's budget still holds the whole job.

THE READING LOOP (:func:`read_all`). A page the model declined is never asked
for again (``retry_refused=False``: the second dry run of 2026-11-03 paid 149
requests retrying 23 declined pages). The loop ends when every page is read or
declined, or when a pass reads nothing new, and never past ``ceil(pages / 100)
+ 1`` build calls; the match is then asked once against the index as it stands
(``page_finder.locate_index``), so a (record, file) pair costs at most
``ceil(pages / 100) + 2`` calls.

THE PRICE (``measure.py``). A file's first read is projected at its unread
pages times the higher of the firm's ``usd_per_page`` and this lane's own
measured cost per page attempt, times the attempts a page costs: ``1 +`` the
measured share of declined pages once measured, and 2.0 until then. 2.0 is
the worst case under ``retry_refused=False``: one declined page re-sends its
whole batch a page at a time, so every page of that batch is billed twice. The pre-flight
logs the figure it used, and each candidate's unread pages by file id prefix,
never a name.

Item holds live in ``data/item_holds.json`` ``{n: reason}``; the order each
record tries its files in ``data/order.json``; their scores in
``data/scores.json``. A re-run reads the same files in the same order and pays
for nothing twice.

THE CHECKPOINT (a Machine stop, or a release's pause). ``locate`` stops only
between two (record, file) pairs. A pair's saved result already pays nothing
again, but some pairs end with nothing saved (a free extra not found, a match
that did not answer, a match on a dear file's read pages that did not find),
and the resume would ask their match again. So each pair's end state is kept
in ``data/tried.json`` as it ends, and the resumed pass replays it rather than
asking. The file lives only across a stop: a pass that ends any other way
removes it, and so does reopening ``locate``, so a held job resumed later, or
a re-run, decides every pair afresh exactly as before.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from smokeball_connector import page_finder as pf

from .. import limits as limits_mod, stop_request
from ..litigation.tools import dump
from . import assemble, measure, rank
from .outcome import RecordsHold

ORDER = "order.json"
HOLDS = "item_holds.json"
SCORES = "scores.json"
#: Each (record, file) pair's end state while a stopped ``locate`` waits to resume.
TRIED = "tried.json"
#: Characters of a file id a hold or log line names it by.
ID_PREFIX = 8
NO_FILE = "scope_unresolved: no file on the matter is named for this record"


def unread(meta: dict[str, Any]) -> int:
    """Pages of the file in neither the index's pages nor its unreadable ones.
    The lane never asks for a declined page again (``retry_refused=False``),
    so a declined page costs nothing more and is not priced."""
    index = pf.load_index(meta["sha256"])
    gone = sum(1 for k in index["unreadable"] if k not in index["pages"])
    return max(0, int(meta["page_count"]) - len(index["pages"]) - gone)


def read_none(meta: dict[str, Any]) -> bool:
    """No page of the file is in its index yet."""
    return not pf.load_index(meta["sha256"])["pages"]


def order(
    ids: list[str], files: dict[str, Any], scores: dict[str, int] | None = None, named: dict[str, int] | None = None
) -> list[str]:
    """The files named for the document asked for (``named``: id to its
    ``rank.extra_words``) before any other, free or priced, fewest extra words
    first: a page of another file's text never stands in for the document a
    file is named for (2026-11-24: pages 2-5 of a free file went twice while
    the 17-page document sat unread). Then FREE files (every page already in the index: a match is all they
    cost), best score first among them; then the priced ones, best score first,
    a partly indexed file before an unindexed one of the same score (its read
    pages may answer for a match alone), then fewer pages; the id breaks a tie. On the real A&P request a record's
    top-scored file was a 2,313-page set while a 35-page file with a complete
    index, scoring one less, was never tried (2026-11-03). A free file scored 0
    is a free extra (``free.py``): after the scored free files, most pages
    first, so a whole document is tried before a 2-page scrap."""
    sc = scores or {}

    nm = named or {}

    def key(fid: str) -> tuple[Any, ...]:
        priced, score, pages = unread(files[fid]) > 0, int(sc.get(fid, 0)), int(files[fid]["page_count"])
        return (
            fid not in nm,
            nm.get(fid, 0),
            priced,
            -score,
            read_none(files[fid]),
            pages if priced or score else -pages,
            fid,
        )

    return sorted(ids, key=key)


def named_for(
    rec: dict[str, Any], ids: list[str], files: dict[str, Any], marks: rank.Marks = rank.NO_MARKS
) -> dict[str, int]:
    """The record's candidates named for the document it asks for, each with
    its name's :func:`rank.extra_words`. ``marks``: the firm's internal words."""
    return {
        fid: rank.extra_words(rec, files[fid].get("name"))
        for fid in ids
        if rank.names_the_document(rec, files[fid].get("name"), marks)
    }


#: A find covering this share of a fully read file's pages is the file.
WHOLE_SHARE = 0.8


def whole_or_cut(
    rec: dict[str, Any], meta: dict[str, Any], out: dict[str, Any], marks: rank.Marks = rank.NO_MARKS
) -> dict[str, Any]:
    """A find in a file named for the document: the whole file
    (:func:`assemble.whole`) when every page was read (a partly read file is
    never sent whole) and either its name IS the document
    (``rank.is_the_document``) or the find covers :data:`WHOLE_SHARE` of its
    pages; else the pages the match named. "the MRI report" never sends a
    900-page "MRI records 2024-2026" or an "MRI report request letter" whole.
    A file over the size one email carries is cut too: whole, it would hold
    the job and send nothing."""
    from smokeball_connector import matter_files as mf

    total = int(meta["page_count"])
    if not assemble.found(out) or unread(meta) > 0 or int((out.get("counts") or {}).get("notReached") or 0):
        return out
    if int(meta.get("size") or 0) > mf.MAX_FILE_BYTES:
        return out
    if rank.is_the_document(rec, meta.get("name"), marks) or assemble.covered(out) >= WHOLE_SHARE * total:
        return assemble.whole(rec, meta)
    return out


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def item_holds(data: Path) -> dict[int, str]:
    return {int(k): str(v) for k, v in (_read(data / HOLDS, {}) or {}).items()}


def orders(run: Any) -> dict[str, list[str]]:
    """Each record's candidates in the order it tries them, fixed on first use."""
    saved = _read(run.data / ORDER, None)
    if isinstance(saved, dict):
        return saved
    files, cand = run._json("files.json"), run._json("candidates.json")
    scores = _read(run.data / SCORES, {}) or {}
    recs = {str(r["n"]): r for r in run._records()}
    out = {
        n: order(list(ids), files, scores.get(n), named_for(recs.get(n) or {}, list(ids), files, rank.marks_of(run)))
        for n, ids in cand.items()
    }
    dump(run.data / ORDER, out)
    return out


def price(run: Any) -> measure.Price:
    return measure.price(run.state, float(run.firm.usd_per_page))


def price_per_page(run: Any) -> float:
    return price(run).per_page


def preflight(run: Any) -> None:
    """$0: the month's budget and the cap not already reached; the per-file log."""
    files, cand = run._json("files.json"), run._json("candidates.json")
    wanted = sorted({fid for ids in cand.values() for fid in ids})
    per = {fid: unread(files[fid]) for fid in wanted}
    detail = ", ".join(f"{fid[:ID_PREFIX]} {n}" for fid, n in sorted(per.items(), key=lambda kv: (kv[1], kv[0])))
    run.log(f"[preflight] {len(wanted)} files, {sum(per.values())} unread pages ({detail or 'none'})")
    run.log(f"[preflight] priced at {price(run).describe()}")
    run.limits.check_before_paid(projected_usd=0.0, spent_usd=run.budget.refresh(), stage="preflight")


def read_all(run: Any, source: Path, mid: str, hook: Any) -> int:
    """Read the file until every page is read or declined, or a pass reads
    nothing new; return the build calls made (at most ``ceil(pages / 100) +
    1``). Nothing is written to the index for a page the loop did not reach."""
    calls = 0
    while True:
        with tempfile.TemporaryDirectory(dir=run.data) as tmp:
            built = pf.build_index(source, Path(tmp), window=None, matter_id=mid, hook=hook, retry_refused=False)
        calls += 1
        index = built["index"]
        total = int(index.get("page_count") or 0)
        measure.note_pages(run.data, len(built["read_now"]), len(built["unreadable_now"]))
        left = total - len(index["pages"]) - len(index["unreadable"])
        if left <= 0:
            return calls
        if not (built["read_now"] or built["unreadable_now"]) or calls >= -(-total // pf.PAGES_PER_CALL) + 1:
            run.log(f"[locate] {left} pages not reached after {calls} calls; the file stays open for later jobs")
            return calls


def locate_path(run: Any, n: int, file_id: str) -> Path:
    return run.data / "locate" / str(n) / f"{file_id}.json"


def locate_one(
    run: Any,
    n: int,
    fid: str,
    what: str,
    mid: str,
    meta: dict[str, Any],
    hook: Any,
    extra: bool = False,
    rec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The (record, file) finder result: read back when saved, else the loop
    and ONE match. Saved (never overwritten) unless the match failed, so a
    re-run reads it back and pays nothing, and a failed match can be asked again.
    A free ``extra`` (no word of the record in its name) is saved only when
    found: a not-found one is never named in the reply. ``rec``, given when
    the file is named for the document the record asks for: found, it may go
    whole (:func:`whole_or_cut`)."""
    path = locate_path(run, n, fid)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    try:
        read_all(run, run.data / "files" / f"{fid}.pdf", mid, hook)
        out = pf.locate_index(meta["sha256"], what, hook=hook)
    except pf.FinderRefused as exc:
        raise RecordsHold(f"finder_failed: {exc}") from exc
    if rec is not None:
        out = whole_or_cut(rec, meta, out, rank.marks_of(run))
    return _keep(run, n, fid, mid, meta, out, save=not extra or assemble.found(out))


def _keep(
    run: Any, n: int, fid: str, mid: str, meta: dict[str, Any], out: dict[str, Any], *, save: bool
) -> dict[str, Any]:
    """The finder result in the shape the cut and the facts read, saved (never
    overwritten) when ``save`` and the match answered."""
    out["items"] = [{k: v for k, v in item.items() if not k.startswith("_")} for item in out.get("items") or []]
    out.update(matterId=mid, fileId=fid, name=meta.get("name") or "")
    if save and not out.get("matchError"):
        path = locate_path(run, n, fid)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # never overwritten
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(out, fh, sort_keys=True)
    return out


def _read_part(run: Any, n: int, fid: str, rec: dict[str, Any], meta: dict[str, Any], hook: Any) -> bool:
    """A file too dear to read on (F) whose index already holds read pages:
    the match is asked ONCE on those pages (cents, no page read). Found: that
    result is kept (an E-found: cut, "N pages ... were not read") and True.
    Not found, or no read page: False, and the F hold stands (2026-11-03: the
    answer to a record sat on pages 6-14 of a 2,313-page set whose first 300
    pages were already indexed, while the pre-flight held it unasked)."""
    if not pf.load_index(meta["sha256"])["pages"]:
        return False
    out = pf.locate_index(meta["sha256"], rec["asked"], hook=hook)
    if out.get("matchError") or not assemble.found(out):
        return False
    _keep(run, n, fid, run._matter(), meta, out, save=True)
    return True


def _priced(run: Any, fid: str, meta: dict[str, Any]) -> str | None:
    """F: the record's hold reason when this file's first read would pass the
    job's cap, else None. The month's budget raises (it holds the whole job)."""
    pages = unread(meta)
    if not pages:
        return None
    try:
        run.limits.check_before_paid(
            projected_usd=pages * price_per_page(run), spent_usd=run.budget.refresh(), stage="locate"
        )
    except limits_mod.LimitHold as hold:
        if hold.setting != limits_mod.CAP_SETTING:
            raise
        return f"{limits_mod.CAP_SETTING}: {fid[:ID_PREFIX]} {pages} pages"
    return None


def _try(
    run: Any,
    n: int,
    fid: str,
    rec: dict[str, Any],
    meta: dict[str, Any],
    hook: Any,
    stop_cls: Any,
    extra: bool = False,
    named: bool = False,
) -> tuple[str, str]:
    """One (record, file) pair: ``(state, reason)``. ``found`` ends the record
    (A, C, E found); ``next`` tries the next file (B, D, and any free extra
    that does not answer: it was never named for the record, so it holds
    nothing); ``unsettled`` tries the next file and, with none left, holds the
    record (E not found, H); ``held`` holds it now (F, G)."""
    state, reason = _try_one(run, n, fid, rec, meta, hook, stop_cls, extra, named)
    return ("next", "") if extra and state != "found" else (state, reason)


def _try_one(
    run: Any,
    n: int,
    fid: str,
    rec: dict[str, Any],
    meta: dict[str, Any],
    hook: Any,
    stop_cls: Any,
    extra: bool,
    named: bool,
) -> tuple[str, str]:
    try:
        if not locate_path(run, n, fid).is_file():
            why = _priced(run, fid, meta)
            if why:
                return ("found", "") if _read_part(run, n, fid, rec, meta, hook) else ("held", why)
        out = locate_one(run, n, fid, rec["asked"], run._matter(), meta, hook, extra, rec if named else None)
    except stop_cls as stop:
        reason = str(getattr(stop, "hold").reason)
        if not reason.startswith(limits_mod.CAP_SETTING):
            raise
        left = unread(meta)
        # The cap can trip on the MATCH of a file whose pages are all read: then
        # there is no page count to give, only that the match was not asked.
        what = f"{left} pages" if left else "the match was not asked"
        return "held", f"{limits_mod.CAP_SETTING}: {fid[:ID_PREFIX]} {what}"
    if out.get("matchError"):
        return "unsettled", f"match_unsettled: {fid[:ID_PREFIX]} the match did not answer"
    if assemble.found(out):
        return "found", ""
    left = int(out.get("remainingPages") or 0)
    if left:
        return "unsettled", f"match_unsettled: {fid[:ID_PREFIX]} {left} pages not reached"
    return "next", ""


def forget_tried(data: Path) -> None:
    """No pair is replayed: the next ``locate`` decides every pair afresh."""
    (data / TRIED).unlink(missing_ok=True)


def locate(run: Any, hook: Any, stop_cls: type[BaseException]) -> None:
    """Every record through its candidates, best first, until it is found.
    Stopped between two pairs, the pairs already tried are kept for the
    resume (:data:`TRIED`); any other ending forgets them."""
    try:
        _locate(run, hook, stop_cls)
    except stop_request.StopRequested:
        raise
    except BaseException:
        forget_tried(run.data)
        raise
    forget_tried(run.data)


def _locate(run: Any, hook: Any, stop_cls: type[BaseException]) -> None:
    files = run._json("files.json")
    holds = item_holds(run.data)
    scores = _read(run.data / SCORES, {}) or {}
    tried: dict[str, dict[str, list[str]]] = _read(run.data / TRIED, {}) or {}
    for rec in run._records():
        n = int(rec["n"])
        if n in holds:
            continue
        pending, named, found = "", False, False
        ids = orders(run).get(str(n)) or []
        documents = named_for(rec, ids, files, rank.marks_of(run))
        for fid in ids:
            stop_request.check("records")
            extra = int((scores.get(str(n)) or {}).get(fid, 1)) == 0
            named = named or not extra
            done = tried.get(str(n), {}).get(fid)
            if done is not None:
                state, reason = str(done[0]), str(done[1])
            else:
                state, reason = _try(run, n, fid, rec, files[fid], hook, stop_cls, extra, fid in documents)
                tried.setdefault(str(n), {})[fid] = [state, reason]
                dump(run.data / TRIED, tried)
            if state == "found":
                found = True
                if rec.get("every"):
                    # Every document of a kind: each candidate is looked in, never
                    # only the first that answers, and a candidate left unread
                    # still holds the record: some of a kind is never sent as
                    # all of it (2026-11-24).
                    continue
                pending = ""
                break
            # A hold on one file (its first read would pass the cap) never ends
            # the search: a later file may answer the record. Its reason stands
            # only if none does.
            pending = reason or pending
        # Only free extras tried, none answered: still no file named for it.
        pending = pending or ("" if found or named else NO_FILE)
        if pending:
            holds[n] = pending
        dump(run.data / HOLDS, {str(k): v for k, v in holds.items()})


__all__ = [
    "HOLDS",
    "ID_PREFIX",
    "NO_FILE",
    "ORDER",
    "SCORES",
    "TRIED",
    "forget_tried",
    "item_holds",
    "locate",
    "locate_one",
    "locate_path",
    "named_for",
    "order",
    "orders",
    "preflight",
    "price",
    "price_per_page",
    "read_all",
    "unread",
    "whole_or_cut",
    "WHOLE_SHARE",
]
