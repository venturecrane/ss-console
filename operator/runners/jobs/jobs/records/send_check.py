"""What the seat checks, fetches, cuts and says for a records reply the firm's workspace chose.

The workspace (``packs/law_ca/records``) decides which of this matter's files
answer each item the request asked for, and passes VALUES only: file ids, page
ranges, a reason per item and the request's own words for it
(``send_by_workspace``). Everything a person reads, and every byte attached, is
the seat's own, from its own listing of the envelope's matter and the files it
fetches by id here. The rules are the ones the workspace's kind holds, from one
home (``records_contract``: ``asked``, ``internal``, ``limits``, ``replies``):

* :func:`parse_record`: the record's shape, each ``asked`` (and an
  ``other_matter``'s ``matter``) a run of the request's own words.
* :class:`Seat`: the matter's listing; each file fetched by id, its own record
  naming this matter, a PDF, at the size and sha256 the workspace read (else
  :class:`Changed`: the workspace selects again); never an internal paper the
  request does not name; a range inside its page count and at most 200 pages;
  cut by the connector's one preparation path (``matter_files.prepare_local``); a
  file or cut over 25 MiB is named, not attached; an item of more than nine files
  attaches nothing and names them; a request past nine attachments, 75 MiB or
  three replies attaches nothing and names every file.
* :func:`reply`: ``records_contract.replies``' sentences with the seat's own names
  and counts and the request's own words. No sentence a model wrote reaches the firm.
"""

from __future__ import annotations

import hashlib
import html as html_lib
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..hand_delivery import Refused
from . import rank

#: An item's reason, as the workspace gives it.
REASONS = (
    "found",
    "not_found",
    "ambiguous",
    "other_matter",
    "other_recipient",
    "internal",
)
#: The reasons whose item carries files to send.
SENDING = ("found", "other_recipient")
#: Why a file of a found item was not searched for the pages asked: the workspace could not pull,
#: open or render it (``cannot_cut``), or the search would not fit what is left of the job's cap
#: (``too_long_to_search``). It rides in the item's files as ``{file_id, unsearched}``, by its id
#: alone, never fetched and never sent whole; the reply says why in ``records_contract.replies``'
#: words for that reason (``REFUSED``).
UNSEARCHED = ("cannot_cut", "too_long_to_search")
#: An ambiguous item names this many candidates, at least and at most.
CANDIDATES = (2, 5)
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
#: The listing's word for a file in no folder (``matter_files._row_view``); the reply names no folder for it.
ROOT = "(matter root)"


def send_in_progress(st: dict[str, Any]) -> str:
    """Why a taken records job may be neither released nor ended (the take's ``Binding.busy``):
    its send was cut short after its first write (``send_by_workspace.apply`` saves ``sending``
    before it spools), so a reply row may already be written, and approved; releasing the job
    would let a second take send again, ending it would leave that row sending. "" otherwise."""
    if not st.get("sending") or st.get("sent_digest"):
        return ""
    return (
        "this job's send was cut short after its first write (its reply may already be approved); "
        "repeat the same --confirm to finish it; it is neither released nor ended"
    )


class Changed(Exception):
    """A selected file is not, on the matter now, the file the workspace read."""


def _words(text: Any, request_text: str, what: str) -> str:
    from records_contract.asked import own_words

    said = " ".join(str(text or "").split())
    if not own_words(said, request_text):
        raise Refused(f"{what} is not a run of the request's own words")
    return said


def _file(raw: Any, n: int) -> dict[str, Any]:
    from smokeball_connector import matter_files as mf

    if isinstance(raw, dict) and "unsearched" in raw:
        # A file of a found item whose pages were not searched for (``UNSEARCHED``): by its id alone.
        if set(raw) != {"file_id", "unsearched"} or raw["unsearched"] not in UNSEARCHED:
            raise Refused(f"item {n}: an unsearched file is {{file_id, unsearched: one of {list(UNSEARCHED)}}}")
        if not _UUID.match(str(raw.get("file_id") or "")):
            raise Refused(f"item {n}: an unsearched file needs its id")
        return {"file_id": str(raw["file_id"]).lower(), "unsearched": raw["unsearched"]}
    if not isinstance(raw, dict) or not set(raw) <= {"file_id", "pages", "sha256", "size"}:
        raise Refused(f"item {n}: each file is {{file_id, pages?, sha256?, size?}} or {{file_id, unsearched}}")
    fid, sha, size = str(raw.get("file_id") or ""), str(raw.get("sha256") or ""), raw.get("size")
    if not _UUID.match(fid) or (sha and not _SHA256.match(sha)):
        raise Refused(f"item {n}: a file needs its id, and the sha256 the workspace read when it read it")
    # A file the workspace could not read (past the fetch limit) comes with neither: the seat measures
    # it itself (``Seat.measured``) and sends it only if it is a file the workspace read.
    if sha and (not isinstance(size, int) or isinstance(size, bool) or size <= 0):
        raise Refused(f"item {n}: a file read by the workspace needs the size in bytes it read")
    if not sha and size is not None:
        raise Refused(f"item {n}: a size comes with the sha256 the workspace read, never alone")
    try:
        span = mf.parse_pages(raw.get("pages"))
    except mf.StageRefused as exc:
        raise Refused(f"item {n}: {exc}") from exc
    return {"file_id": fid.lower(), "pages": f"{span[0]}-{span[1]}" if span else "", "sha256": sha, "size": size}


def _item(raw: Any, request_text: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise Refused("each item is an object")
    known = {"n", "asked", "reason", "files", "candidates", "matter", "for_another_person"}
    n = raw.get("n")
    if not set(raw) <= known or not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise Refused(f"each item is an object of {sorted(known)} with its number n from 1")
    reason = raw.get("reason")
    if reason not in REASONS:
        raise Refused(f"item {n}: reason is one of {list(REASONS)}")
    out: dict[str, Any] = {"n": n, "asked": _words(raw.get("asked"), request_text, f"item {n}'s asked"),
                           "reason": reason, "for_another_person": raw.get("for_another_person") is True}  # fmt: skip
    files, cands = raw.get("files") or [], raw.get("candidates") or []
    if not isinstance(files, list) or not isinstance(cands, list):
        raise Refused(f"item {n}: files and candidates are lists")
    names_files = reason in SENDING
    if names_files != bool(files):
        raise Refused(f"item {n}: a {reason} item " + ("names its files" if names_files else "sends no file"))
    out["files"] = [_file(f, n) for f in files]
    if reason == "ambiguous":
        ids = [str(c).lower() for c in cands]
        if not CANDIDATES[0] <= len(set(ids)) == len(ids) <= CANDIDATES[1] or not all(_UUID.match(c) for c in ids):
            raise Refused(f"item {n}: an ambiguous item names {CANDIDATES[0]} to {CANDIDATES[1]} different file ids")
        out["candidates"] = ids
    elif cands:
        raise Refused(f"item {n}: only an ambiguous item names candidates")
    if raw.get("matter") is not None:
        out["matter"] = _words(raw.get("matter"), request_text, f"item {n}'s matter")
    return out


def parse_record(rec: Any, job_id: str, request_text: str) -> dict[str, Any]:
    """The record, checked; raises :class:`Refused`. Nothing in it is read as words to send."""
    from records_contract.asked import MAX_ITEMS

    known = {"job_id", "matter_id", "cents", "items", "held"}
    if not isinstance(rec, dict) or not set(rec) <= known:
        raise Refused(f"the record is an object of {sorted(known)}")
    if rec.get("job_id") != job_id:
        raise Refused("record.job_id is not this job")
    mid = str(rec.get("matter_id") or "")
    if not _UUID.match(mid):
        raise Refused("record.matter_id is the matter's id the workspace read")
    cents = rec.get("cents", 0)
    if not isinstance(cents, int) or isinstance(cents, bool) or cents < 0:
        raise Refused("record.cents is a whole number of cents, 0 or more")
    raw = rec.get("items")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_ITEMS:
        raise Refused(f"record.items lists 1 to {MAX_ITEMS} items")
    items = sorted((_item(i, request_text) for i in raw), key=lambda i: i["n"])
    if len({i["n"] for i in items}) != len(items):
        raise Refused("two items have one number")
    held = _held(rec.get("held"), {i["n"] for i in items})
    return {"job_id": job_id, "matter_id": mid.lower(), "cents": cents, "items": items, "held": held}


#: What the workspace's check may hold an item for (``packs/law_ca/records``' check step, agreed
#: with it): a hold only ever ADDS one; any entry holds the whole reply for SMD.
HELD_CODES = (
    "wrong_file",
    "another_matter",
    "internal_paper",
    "about_another_person",
    "check_missing",
    "unrelated_name",
)


def _held(raw: Any, numbers: set[int]) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise Refused("record.held lists {n, code}")
    out = []
    for h in raw:
        shaped = isinstance(h, dict) and set(h) == {"n", "code"} and h.get("code") in HELD_CODES
        n = h.get("n") if shaped else None
        # ``check_missing`` is about the whole check (``n`` null); every other code names one item.
        whole = shaped and n is None and h["code"] == JOB_WIDE
        if not (whole or (shaped and type(n) is int and n in numbers)):
            raise Refused(
                f"record.held entries are {{n, code}}: an item's number (null only for {JOB_WIDE}) "
                f"and one of {list(HELD_CODES)}"
            )
        out.append({"n": n, "code": h["code"]})
    return sorted(out, key=lambda h: (h["n"] or 0, h["code"]))


#: The one held code about the whole check rather than one item.
JOB_WIDE = "check_missing"


def hold_reason(fields: dict[str, Any]) -> str:
    """Why the reply waits for SMD, or "": a record about someone other than the client (the
    request's own words, as the old route's parse decides it), or the check's first hold. Each
    reason is one the records lane already pages for (``proof/holds._RECORDS``)."""
    if any(i["for_another_person"] for i in fields["items"]) or any(
        h["code"] == "about_another_person" for h in fields["held"]
    ):
        return "for_another_person: a record asked for is about someone other than the matter's client"
    if fields["held"]:
        h = fields["held"][0]
        what = "the request" if h["n"] is None else f"item {h['n']}"
        return f"match_unsettled: the check held {what} ({h['code']})"
    return ""


@dataclass
class Seat:
    """The envelope's matter as the seat reads it now, and the job's own working folder."""

    client: Any
    matter_id: str
    data: Path
    marks: rank.Marks = rank.NO_MARKS
    listing: dict[str, dict[str, Any]] = field(default_factory=dict)
    taken: set[str] = field(default_factory=set)
    cuts: list[dict[str, Any]] = field(default_factory=list)

    def read_listing(self) -> None:
        from smokeball_connector import matter_files as mf

        try:
            rows, _whole = mf._all_files(self.client, self.matter_id)
            folders = mf._folder_paths(self.client, self.matter_id)
        except Exception as exc:
            raise failure("listing", exc) from exc
        self.listing = {str(r.get("id") or "").lower(): mf._row_view(r, folders) for r in rows}

    def view(self, fid: str) -> dict[str, Any]:
        """The file's row in this matter's listing. An id it does not hold now was deleted or
        moved since the workspace read the matter: :class:`Changed`, and the workspace selects again."""
        row = self.listing.get(fid)
        if row is None:
            raise Changed(f"file {fid[:8]} is no longer on this matter's listing")
        return row

    def candidates(self, item: dict[str, Any]) -> list[dict[str, str]]:
        """An ambiguous item's candidates as the reply names them, never an internal paper the
        request does not name (the rule the attach path holds: :meth:`checked`)."""
        rows = [(c, self.view(c)) for c in item["candidates"]]
        return [self.named(c) for c, r in rows if not self.internal(r, item["asked"])]

    def internal(self, row: dict[str, Any], asked: str) -> bool:
        return rank.internal(row.get("name"), {"asked": asked}, self.marks, row.get("folder") or "")

    def named(self, fid: str) -> dict[str, str]:
        """The file as the reply names it (``replies.label``): its name and its folder, none at the root."""
        row = self.view(fid)
        folder = str(row.get("folder") or "")
        return {"name": str(row.get("name") or "document"), "folder": "" if folder == ROOT else folder}

    def checked(self, f: dict[str, Any], asked: str) -> dict[str, Any]:
        """A selected file of this matter, never an internal paper the request does not name."""
        row = self.view(f["file_id"])
        if self.internal(row, asked):
            raise Refused(
                f"file {f['file_id'][:8]} is an internal paper the request does not name; nothing was written"
            )
        return row

    def measured(self, fid: str, meta: Any) -> int | None:
        """The file's size as the seat reads it: its own record's ``sizeBytes``, else the
        listing's; None when neither says. Never the record's."""
        for raw in ((meta or {}).get("sizeBytes") if isinstance(meta, dict) else None, self.view(fid).get("sizeBytes")):
            if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
                return raw
        return None

    def fetched(self, f: dict[str, Any]) -> tuple[Path, int]:
        """The file as the matter holds it now (its own record naming this matter), at the
        size and sha256 the workspace read, and its page count. Fetched once per job."""
        from records_contract.limits import MAX_SOURCE_BYTES
        from smokeball_connector import matter_files as mf
        from smokeball_connector.page_split import split

        dest = self.data / "files" / f"{f['file_id']}.pdf"
        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            meta = self.client.get(f"/matters/{self.matter_id}/documents/files/{f['file_id']}")
        except Exception as exc:
            raise failure(f["file_id"], exc) from exc
        if not mf._on_matter(meta, self.matter_id):
            raise Refused(f"file {f['file_id'][:8]}'s own record does not name this matter; nothing was written")
        size = self.measured(f["file_id"], meta)
        if size is not None and size > MAX_SOURCE_BYTES:
            raise _Unsent("too_large_source")  # never fetched, whatever the record says of it
        if not f["sha256"]:
            raise Refused(
                f"file {f['file_id'][:8]} was not read by the workspace and is not past the fetch limit on the "
                "matter; nothing was written"
            )
        if not dest.is_file() or _sha256(dest) != f["sha256"]:
            tmp = dest.with_suffix(".part")
            try:
                mf._download_to(self.client, self.matter_id, f["file_id"], tmp, MAX_SOURCE_BYTES)
            except Exception as exc:
                tmp.unlink(missing_ok=True)
                raise failure(f["file_id"], exc) from exc
            tmp.replace(dest)
        if dest.stat().st_size != f["size"] or _sha256(dest) != f["sha256"]:
            raise Changed(f"file {f['file_id'][:8]} changed on the matter since the workspace read it")
        with open(dest, "rb") as fh:
            if fh.read(5) != b"%PDF-":
                raise _Unsent("not_pdf")
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmpdir:
            total, _ = split(dest, 1, 0, Path(tmpdir))
        return dest, int(total)

    def cut(self, n: int, f: dict[str, Any]) -> dict[str, Any]:
        """One attachment; raises :class:`_Unsent` with why it cannot go."""
        from records_contract.limits import MAX_FILE_BYTES
        from smokeball_connector import matter_files as mf

        row = self.view(f["file_id"])
        if str(row.get("fileExtension") or "").strip().lower().lstrip(".") != "pdf":
            raise _Unsent("not_pdf")
        source, total = self.fetched(f)
        span = mf.parse_pages(f["pages"])
        if span and span[1] > total:
            raise Refused(f"pages {f['pages']} of file {f['file_id'][:8]} pass its {total} pages; nothing was written")
        try:
            blob, _removed = mf.prepare_local(source, span)
        except mf.StageRefused as exc:
            raise _Unsent("could_not") from exc
        if len(blob) > MAX_FILE_BYTES:
            raise _Unsent("too_large")
        k = sum(1 for c in self.cuts if c["n"] == n) + 1
        out = self.data / "cuts" / f"{n}-{k}.pdf"
        out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        out.write_bytes(blob)
        cut = {"n": n, "k": k, "file_id": f["file_id"], "pages": f["pages"],
               "page_count": span[1] - span[0] + 1 if span else total, "sha256": hashlib.sha256(blob).hexdigest(),
               "size": len(blob), "name": mf.attachment_name(row.get("name"), span, self.taken),
               "path": str(out.relative_to(self.data))}  # fmt: skip
        self.cuts.append(cut)
        return cut


class Transient(Exception):
    """A read the seat could not make just now (a 5xx, a 429, a timeout, a dropped connection):
    nothing is decided; the same command is run again."""


_HTTP = re.compile(r"\(HTTP (\d{3})\)")
#: What ``matter_files._download_to`` says when the bytes grew past what the seat measured.
_GREW = "too large to fetch here"


def failure(fid: str, exc: BaseException) -> Exception:
    """What a failed read of a selected file means. Gone (404, or bytes past the limit the
    seat measured): :class:`Changed`, the workspace selects again. A 5xx, a 429 or a broken
    connection: :class:`Transient`, the same command again. Anything else (no download
    offered, a 401 or 403): :class:`Refused`, held for SMD. Never a new paid selection for a blip."""
    import httpx
    from smokeball_connector.client import SmokeballApiError

    if isinstance(exc, SmokeballApiError):
        status: int | None = int(getattr(exc, "status", 0)) or None
    elif isinstance(exc, httpx.TransportError):
        return Transient(f"file {fid[:8]} could not be read just now ({type(exc).__name__})")
    else:
        m = _HTTP.search(str(exc))
        status = int(m.group(1)) if m else None
        if status is None and _GREW in str(exc):
            return Changed(f"file {fid[:8]} grew past the fetch limit since it was measured")
    if status == 404:
        return Changed(f"file {fid[:8]} is gone from the matter")
    if status is not None and (status >= 500 or status == 429):
        return Transient(f"file {fid[:8]} could not be read just now (HTTP {status})")
    return Refused(f"file {fid[:8]} could not be read ({str(exc)[:160]}); nothing was written")


class _Unsent(Exception):
    """One file that cannot go, by its ``why`` (``records_contract.replies.REFUSED``)."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sending(seat: Seat, item: dict[str, Any]) -> dict[str, Any]:
    """A found (or other-recipient) item: its files checked, fetched and cut, or named. A file whose
    pages were not searched for (``unsearched``) is named with that reason and never fetched; an
    internal one is never named."""
    from records_contract.limits import MAX_FILES

    searched = [f for f in item["files"] if "unsearched" not in f]
    unsearched = [
        {**seat.named(f["file_id"]), "pages": "", "why": f["unsearched"]}
        for f in item["files"]
        if "unsearched" in f and not seat.internal(seat.view(f["file_id"]), item["asked"])
    ]
    for f in searched:
        seat.checked(f, item["asked"])
    named = [seat.named(f["file_id"]) for f in searched]
    if len(searched) > MAX_FILES:
        return {"outcome": "too_many", "count": len(named), "refused": named}
    attached, refused = [], list(unsearched)
    for f, name in zip(searched, named):
        try:
            attached.append(seat.cut(item["n"], f))
        except _Unsent as why:
            refused.append({**name, "pages": f["pages"], "why": why.why})
    if attached:
        outcome = "attached"
    elif not refused:
        outcome = "internal"  # its only files were internal papers left unsearched: none is named
    else:
        outcome = refused[0]["why"] if len({r["why"] for r in refused}) == 1 else "not_attached"
    return {"outcome": outcome, "attached": attached, "refused": refused}


def outcomes(seat: Seat, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each item's outcome on the seat, in ``records_contract.replies``' shape, every attachment
    cut into ``seat.data``. A request past nine attachments, 75 MiB or three replies attaches
    nothing: each of its sending items names its files instead (``over_limit``)."""
    from records_contract import batches as batches_mod
    from records_contract.limits import MAX_TOTAL_BYTES

    out: list[dict[str, Any]] = []
    for item in items:
        base = {"n": item["n"], "asked": item["asked"], "to_requester_only": item["reason"] == "other_recipient"}
        if item["reason"] in SENDING:
            out.append({**base, **_sending(seat, item)})
        elif item["reason"] == "ambiguous":
            out.append({**base, **_ambiguous(seat, item)})
        else:
            out.append({**base, "outcome": item["reason"]})
    over = _over(batches_mod, MAX_TOTAL_BYTES, [c for o in out for c in o.get("attached") or []])
    if over:
        for o in out:
            if o.get("attached"):
                # Each file's own refusal stays on the item; only what would have gone is named instead.
                o.update(
                    outcome="over_limit",
                    over=over,  # replies.reply_lines reads the true reason here
                    attached=[],
                    files=[seat.named(c["file_id"]) for c in o["attached"]],
                )
        seat.cuts.clear()
    return out


#: Why a request carries nothing (``replies.over_limit_line``): too many files, too many bytes,
#: or files that cannot be packed into the replies one request may take. Checked in that order.
OVER = ("count", "size", "replies")


def _over(batches_mod: Any, max_total: int, cuts: list[dict[str, Any]]) -> str:
    from records_contract.limits import MAX_FILES

    if len(cuts) > MAX_FILES:
        return "count"
    if sum(int(c["size"]) for c in cuts) > max_total:
        return "size"
    try:
        batches_mod.batches(cuts)
    except batches_mod.BatchesRefused:
        return "replies"
    return ""


def _ambiguous(seat: Seat, item: dict[str, Any]) -> dict[str, Any]:
    """The candidates the reply may name: an internal paper is never named. None left: the
    item is ``internal``. One left is no choice to offer: the record is refused for SMD."""
    named = seat.candidates(item)
    if not named:
        return {"outcome": "internal"}
    if len(named) < CANDIDATES[0]:
        raise Refused(f"item {item['n']}: only one of its candidates is not an internal paper; nothing was written")
    return {"outcome": "ambiguous", "candidates": named}


def reply(results: list[dict[str, Any]]) -> dict[str, str]:
    """The reply's text and html: ``records_contract.replies``' sentences, in item order after the attachments."""
    from records_contract.replies import reply_lines

    attach = [{k: c[k] for k in ("name", "pages", "page_count")} for r in results for c in r.get("attached") or []]
    lines = reply_lines(results, attach)
    return {
        "reply_text": "\n\n".join(lines),
        "reply_html": "".join(f"<p>{html_lib.escape(x)}</p>" for x in lines),
    }


__all__ = [
    "HELD_CODES",
    "JOB_WIDE",
    "OVER",
    "REASONS",
    "ROOT",
    "SENDING",
    "Changed",
    "Seat",
    "Transient",
    "failure",
    "hold_reason",
    "outcomes",
    "parse_record",
    "reply",
    "send_in_progress",
]
