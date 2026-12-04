"""Which of the matter's files and emails a record is looked for in.

Split out of ``run.py`` (its size ceiling). Two cases were added on 2026-11-24,
after an attorney asked for "every parent statement in the file, attached" and
the statements sat in 262 emails the job never looked at:

* **Every document of a kind** (``rec["every"]``, from the parse): a file is a
  candidate only when its name carries every word of the record, never one word
  of it; each candidate is looked in (``search.locate`` does not stop at the
  first found), and a record with more candidates than one request carries
  (:data:`MAX_EVERY_CANDIDATES`) holds at resolve rather than sending some of
  them as if they were all.
* **Emails** (``.msg``) are matter files: found by their subject and body at
  $0 (``rank.text_matches``), read for an ``every`` record always, and for any
  other record only when no file name and no already-read PDF answers for it;
  each email that is a candidate becomes a PDF of its own (``emails.py``).

The cap of :data:`MAX_CANDIDATES` priced candidates for an ordinary record
stays: each is pages the page finder is paid to read.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import emails, free as free_mod, rank, search
from .outcome import RecordsHold

#: Priced candidate files per ordinary record, at most.
MAX_CANDIDATES = 3
#: Candidates for a record asked for as every document of a kind: the files one
#: request carries (records_contract batches: 3 replies of 3).
MAX_EVERY_CANDIDATES = 9
#: Emails one job reads at $0 to find a record by its subject and body. Past it,
#: an ``every`` record holds (a partial search is never reported as complete);
#: any other record is looked for in the matter's files only.
MAX_EMAILS_SEARCHED = 600


def email_raw(run: Any, mid: str, file_id: str) -> Path:
    """The ``.msg`` itself, downloaded once to ``data/emails/``."""
    from smokeball_connector import matter_files as mf

    raw = run.data / "emails" / f"{file_id}.msg"
    raw.parent.mkdir(parents=True, exist_ok=True)
    if not raw.is_file():
        tmp = raw.with_suffix(".part")
        mf._download_to(run.client, mid, file_id, tmp, emails.MAX_EMAIL_BYTES)
        tmp.replace(raw)
    return raw


def email_pdf(run: Any, mid: str, file_id: str, dest: Path) -> None:
    """The email as a PDF at ``dest``, or ``StageRefused`` with the reason."""
    from smokeball_connector import matter_files as mf

    try:
        msg = emails.read(email_raw(run, mid, file_id))
    except emails.EmailUnreadable as exc:
        raise mf.StageRefused(str(exc)) from exc
    # An internal attachment (default words and the firm's) is left out of the
    # copy. The email's PDF is built once for every record, so no request's own
    # words carve one back in.
    marks = rank.marks_of(run)
    emails.to_pdf(msg, dest, internal=lambda name: rank.internal(name, {}, marks))


#: A file whose folder the matter's folder list does not hold, when the firm
#: names internal folders: it cannot be told internal or not, so it holds.
UNKNOWN_FOLDER = "finder_failed: a file's folder is not in the matter's folder list"


def folder_index(run: Any, mid: str) -> tuple[dict[str, str], frozenset[str]]:
    """The matter's folders: each named folder's id -> its path
    ("Medical/Attorney Work"), and every folder id the listing holds, the
    tree's unnamed root included (a file at the top of the matter sits in it).
    Read once, from the same listing ``matter_files._folder_paths`` reads.
    Folders that cannot be listed hold the record: could not look is never
    "not in an internal folder"."""
    from smokeball_connector import matter_files as mf

    try:
        nodes = mf._listing(run.client.get(f"/matters/{mid}/documents/folders", Limit=500, Offset=0))
    except Exception as exc:
        raise RecordsHold("finder_failed: the matter's folders could not be listed") from exc
    paths = {str(node["id"]): "/".join(path) for node, path in mf._walk_folder_paths(nodes)}
    known: set[str] = set()
    stack: list[Any] = list(nodes)
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if node.get("id"):
                known.add(str(node["id"]))
            stack.extend(c for key in ("folders", "children", "subFolders") for c in node.get(key) or [])
    return paths, frozenset(known)


def path_in(row: dict[str, Any], paths: dict[str, str], known: frozenset[str]) -> str | None:
    """The file's folder path: ``""`` for a file in no folder or in the unnamed
    root, ``None`` when its folder id is not in the listing (a folder list cut
    short, or one that changed since): such a file is never passed as "not in
    an internal folder" (:data:`UNKNOWN_FOLDER`)."""
    from smokeball_connector import matter_files as mf

    folder = mf._folder_id(row)
    if not folder:
        return ""
    if folder in paths:
        return paths[folder]
    return "" if folder in known else None


def folder_paths(run: Any, mid: str, rows: list[dict[str, Any]]) -> dict[str, str | None]:
    """File id -> its folder's path (:func:`path_in`), read only when the firm
    names internal folders (``records-firm.yaml``); ``{}`` otherwise."""
    if not rank.marks_of(run).folders:
        return {}
    paths, known = folder_index(run, mid)
    return {str(r["id"]): path_in(r, paths, known) for r in rows if r.get("id")}


def _no_unknown_folder(out: list[tuple[str, int]], where: dict[str, str | None]) -> list[tuple[str, int]]:
    """``out``, or :data:`UNKNOWN_FOLDER` when a candidate's folder is unknown."""
    if any(fid in where and where[fid] is None for fid, _ in out):
        raise RecordsHold(UNKNOWN_FOLDER)
    return out


def email_hits(
    run: Any, mid: str, rows: list[dict[str, Any]], rec: dict[str, Any], where: dict[str, str | None] | None = None
) -> list[tuple[str, int]]:
    """$0: the matter's emails whose subject and body carry every word of the
    record, best first. Over :data:`MAX_EMAILS_SEARCHED` emails an ``every``
    record holds and any other record reads none. ``where`` is each file's
    folder path (:func:`folder_paths`)."""
    from smokeball_connector import matter_files as mf

    marks, where = rank.marks_of(run), where or {}
    msgs = [r for r in rows if rank.extension(r) == "msg" and r.get("id")]
    if len(msgs) > MAX_EMAILS_SEARCHED:
        if rec.get("every"):
            raise RecordsHold(
                f"scope_unresolved: the matter has {len(msgs)} emails, more than the "
                f"{MAX_EMAILS_SEARCHED} one records job reads"
            )
        return []
    hits: list[tuple[str, int]] = []
    for row in msgs:
        fid = str(row["id"])
        try:
            msg = emails.read(email_raw(run, mid, fid))
        except (emails.EmailUnreadable, mf.StageRefused, OSError):
            continue  # an email that cannot be read is not a match; it is never guessed at
        if rank.internal(row.get("name"), rec, marks, where.get(fid) or "") or rank.internal(
            msg.get("subject"), rec, marks
        ):
            continue  # an internal email (attorney notes, SMD's own) is never a record
        sc = rank.text_matches(emails.search_text(msg), rec)
        if sc > 0:
            hits.append((fid, sc))
    return sorted(hits, key=lambda h: (-h[1], h[0]))


def ranked(run: Any, mid: str, rec: dict[str, Any], files: dict[str, Any]) -> list[tuple[str, int]]:
    """The record's candidates, in the order the page finder tries them: free
    files (a complete index), then for an ordinary record the PDFs already read
    whole (``free.py``) and the best :data:`MAX_CANDIDATES` priced ones; for an
    ``every`` record, every candidate. ``[]`` when nothing scores for it."""
    from smokeball_connector import matter_files as mf

    try:
        rows, _complete = mf._all_files(run.client, mid)
    except Exception as exc:  # could not look is never "no file is named for it"
        raise RecordsHold("finder_failed: the matter's files could not be listed") from exc
    every, marks, where = bool(rec.get("every")), rank.marks_of(run), folder_paths(run, mid, rows)
    named = dict(
        rank.rank(
            rows,
            rec,
            top=len(rows) if every else rank.TOP,
            marks=marks,
            folder_of=lambda r: where.get(str(r["id"])) or "",
        )
    )
    if every:
        names = {str(r.get("id")): r.get("name") for r in rows}
        named = {fid: sc for fid, sc in named.items() if rank.text_matches(names.get(fid), rec)}
        named.update({fid: sc for fid, sc in email_hits(run, mid, rows, rec, where) if fid not in named})
    got = [(fid, sc) for fid, sc in named.items() if run._fetch(mid, fid, files)]
    free = [fs for fs in got if search.unread(files[fs[0]]) == 0]
    priced = [fs for fs in got if search.unread(files[fs[0]]) > 0]
    priced.sort(key=lambda fs: (-fs[1], search.read_none(files[fs[0]]), int(files[fs[0]]["page_count"]), fs[0]))
    if every:
        if len(got) > MAX_EVERY_CANDIDATES:
            raise RecordsHold(
                f"cut_refused: record {rec['n']} asks for every document of a kind and {len(got)} files may "
                f"hold one, more than the {MAX_EVERY_CANDIDATES} one request reads and carries"
            )
        return _no_unknown_folder(free + priced, where)
    extras = [
        e
        for e in free_mod.extras(run, mid, rows, files, dict(got))
        if not rank.internal(files[e[0]].get("name"), rec, marks, where.get(e[0]) or "")
    ]
    if not got and not extras:
        # Nothing on the matter is named for it: its emails, by subject and body.
        got = [(fid, sc) for fid, sc in email_hits(run, mid, rows, rec, where) if run._fetch(mid, fid, files)]
        free = [fs for fs in got if search.unread(files[fs[0]]) == 0]
        priced = sorted((fs for fs in got if search.unread(files[fs[0]]) > 0), key=lambda fs: (-fs[1], fs[0]))
    return _no_unknown_folder(free + extras + priced[:MAX_CANDIDATES], where)


def pdf_name(meta: dict[str, Any]) -> str:
    """The attachment's name: the matter file's, an email's without its ``.msg``."""
    name = str(meta.get("name") or "")
    return name[:-4] if meta.get("email") and name.lower().endswith(".msg") else name


__all__ = [
    "MAX_CANDIDATES",
    "MAX_EMAILS_SEARCHED",
    "MAX_EVERY_CANDIDATES",
    "email_hits",
    "email_pdf",
    "email_raw",
    "folder_paths",
    "pdf_name",
    "ranked",
]
