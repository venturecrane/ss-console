"""Each file a records reply attaches, fetched again on the seat by id and checked, then cut through the
connector's one preparation path. Writes only into the run's own scratch folder.

For every file the record attaches, in order:

1. THE MATTER. The file's OWN record (``/matters/<id>/documents/files/<file>``) must name this matter
   (``matter_files._on_matter``): a file id from another matter is refused, nothing is sent.
2. THE BYTES. The file as the matter holds it now hashes to the sha256 the workspace read, or ``Changed``
   (exit 5 "changed": nothing written, the workspace reads again).
3. THE CUT. A PDF goes whole exactly as the matter holds it when it may (``as_stored``), else through
   ``matter_files.prepare_local``, the one preparation path; a saved email (``.msg``) is rendered to a PDF
   with its internal attachments left out (``emails.to_pdf``). The pages the seat read from the item's own
   words (``send_plan.pages_of``, never the record's) are cut, one
   attachment per stated range, each named by ``matter_files.attachment_name`` (which carries "pp. 3-11").
4. THE LIMITS. One attachment within ``MAX_FILE_BYTES``, all within ``MAX_FILES`` and ``MAX_TOTAL_BYTES``
   and the replies one request can carry (``records_contract.batches``); a cut within
   ``MAX_EXTRACT_PAGES``. Past any of them nothing is sent (``Refused``).

The cut bytes are deterministic (the same source and pages give the same sha256), so the dry run's plan
and the confirm's agree, and the review row's attachment hashes are the ones vetted here.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from ..hand_delivery import Refused
from ..workspace_write import Changed, Transient

#: What the records reply attaches: a PDF, and a saved email rendered to one.
SENDABLE = ("pdf", "msg")

#: An active PDF key outside stream data (the broker's wall, workspace_broker/agentmail_attachments.py): a file
#: carrying one cannot go exactly as the matter holds it.
_ACTIVE = re.compile(
    rb"/(?:JS|JavaScript|AA|Launch|EmbeddedFile|EmbeddedFiles|RichMedia|XFA|SubmitForm|ImportData|GoToR|GoToE)"
    rb"(?=[\s()<>\[\]{}/%]|$)"
)
_STREAM = re.compile(rb"stream\r?\n.*?endstream", re.DOTALL)


def as_stored(raw: bytes) -> bool:
    """May a PDF go exactly as the matter holds it (its sha256 the matter
    file's): a PDF, not encrypted, no active key outside stream data."""
    return raw.startswith(b"%PDF-") and b"/Encrypt" not in raw and not _ACTIVE.search(_STREAM.sub(b"", raw))


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def page_count(path: Path) -> int:
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise Refused("a file is locked (encrypted), so it cannot be sent")
        return len(reader.pages)
    except Refused:
        raise
    except Exception as exc:  # an unreadable PDF's pages cannot be counted: nothing is sent
        raise Refused(f"a file's pages could not be counted ({type(exc).__name__})") from exc


def spans(pages: str, count: int) -> list[tuple[int, int]]:
    """The pages the seat read from an item's words (``send_plan.pages_of``: ``"3-11,15"``, ``"12-end"``) as
    first and last page, "end" as the file's last (``count``); ``""`` (the whole file) as ``[]``."""
    from records_contract import pages as pages_mod

    return pages_mod.spans(pages, count) if pages else []


def asked_again(status: Any) -> bool:
    """Whether an answer of the firm's system or its file store says nothing of the file, so the read is asked again:
    no status at all (a timeout, a lost connection), a 408, a 429, a 5xx. Any other 4xx is its refusal."""
    return not isinstance(status, int) or status in (408, 429) or not 400 <= status < 500


def _fetch(seat: Any, mid: str, fid: str, dest: Path, cap: int) -> None:
    from smokeball_connector import matter_files as mf

    try:
        mf._download_to(seat, mid, fid, dest, cap)
    except mf.StageRefused as exc:
        said = re.search(r"\(HTTP (\d{3})\)", str(exc))  # the file store's own answer, as ``_download_to`` words it
        if said and asked_again(int(said.group(1))):
            raise Transient(f"file {fid} could not be fetched now ({exc})") from exc
        raise Refused(f"file {fid} could not be fetched to send ({exc})") from exc
    except Exception as exc:  # a download that failed now is a retry; the same command goes on
        if not asked_again(getattr(exc, "status", None)):
            raise Refused(f"file {fid} could not be fetched to send (the firm's system refused it)") from exc
        raise Transient(f"file {fid} could not be fetched now ({type(exc).__name__})") from exc


def source_pdf(seat: Any, mid: str, f: dict[str, Any], marks: Any, work: Path) -> tuple[Path, bytes | None]:
    """The file as a PDF on the seat, its own record naming this matter and its bytes the workspace's: the
    PDF's path, and the matter's own bytes when they may go exactly as held (else None). ``marks``: the firm's
    internal papers, left out of a saved email's attachments; None leaves out none (``handover_attach``, where
    the workspace's roles judge what goes)."""
    from smokeball_connector import matter_files as mf

    from . import emails

    fid = f["id"]
    try:
        meta = seat.get(f"/matters/{mid}/documents/files/{fid}")
    except Exception as exc:  # a record that cannot be read now is a retry, never a pass
        raise Transient(f"file {fid}'s record could not be read now ({type(exc).__name__})") from exc
    if not mf._on_matter(meta, mid):
        raise Refused(f"file {fid}'s own record does not name this matter, so it is not sent")
    kind = str((meta or {}).get("fileExtension") or "").strip().lower().lstrip(".")
    if kind not in SENDABLE:
        raise Refused(f"file {fid} is not a PDF or a saved email, so it is not sent")
    work.mkdir(parents=True, exist_ok=True)
    raw = work / f"{fid}.{kind}"
    cap = emails.MAX_EMAIL_BYTES if kind == "msg" else (mf.MAX_SOURCE_BYTES if f["pages"] else mf.MAX_FILE_BYTES)
    _fetch(seat, mid, fid, raw, cap)
    if _sha(raw) != f["sha256"]:
        raise Changed(f"file {fid} changed since the workspace read it; read it again")
    if kind == "pdf":
        blob = raw.read_bytes()
        return raw, (blob if not f["pages"] and as_stored(blob) else None)
    pdf = work / f"{fid}.pdf"
    try:
        emails.to_pdf(emails.read(raw), pdf, internal=_internal(marks))
    except emails.EmailUnreadable as exc:
        raise Refused(f"saved email {fid} could not be read to send ({exc})") from exc
    return pdf, None


def _internal(marks: Any) -> Any:
    if marks is None:
        return None
    from . import rank

    return lambda name: rank.internal(name, {}, marks)


def _blob(source: Path, span: tuple[int, int] | None) -> bytes:
    from smokeball_connector import matter_files as mf

    try:
        return mf.prepare_local(source, span)[0]
    except mf.StageRefused as exc:
        raise Refused(f"a file could not be prepared to send ({exc})") from exc


def cuts_of(seat: Any, mid: str, f: dict[str, Any], row: dict[str, Any], marks: Any, out: Path) -> list[dict[str, Any]]:
    """One attached file's attachments (one per stated range, or the whole file), each written under
    ``out/cuts/`` with its name, pages, page count, sha256 and size; ``path`` relative to ``out``."""
    from records_contract.limits import MAX_EXTRACT_PAGES, MAX_FILE_BYTES

    source, as_held = source_pdf(seat, mid, f, marks, out / "sources")
    count = page_count(source)
    parts = spans(f["pages"], count)
    if any(s < 1 or e < s or e > count for s, e in parts):
        raise Refused(f"file {f['id']} has {count} pages; the pages the record cuts are not in it")
    if sum(e - s + 1 for s, e in parts) > MAX_EXTRACT_PAGES:
        raise Refused(f"the pages cut from file {f['id']} are more than {MAX_EXTRACT_PAGES}")
    got = []
    for span in parts or [None]:
        blob = as_held if span is None and as_held is not None else _blob(source, span)
        if len(blob) > MAX_FILE_BYTES:
            raise Refused(f"file {f['id']} is over the {MAX_FILE_BYTES // 1048576} MB one email carries")
        got.append({"file_id": f["id"], "span": span, "blob": blob, "count": count if span is None else span[1] - span[0] + 1,
                    "base": str(row["name"])})  # fmt: skip
    return got


def prepare(seat: Any, mid: str, attach: list[dict[str, Any]], index: dict[str, dict[str, Any]], marks: Any,
            out: Path) -> list[dict[str, Any]]:  # fmt: skip
    """Every attachment, written and described; ``Refused`` past the request's limits."""
    from records_contract import batches as batches_mod
    from records_contract.limits import MAX_FILES, MAX_TOTAL_BYTES
    from smokeball_connector import matter_files as mf

    parts = [p for f in attach for p in cuts_of(seat, mid, f, index[f["id"]], marks, out)]
    if len(parts) > MAX_FILES or sum(len(p["blob"]) for p in parts) > MAX_TOTAL_BYTES:
        raise Refused("the files come to more than one request's replies can carry; nothing is sent")
    (out / "cuts").mkdir(parents=True, exist_ok=True)
    taken: set[str] = set()
    cuts = []
    for k, p in enumerate(parts, 1):
        base = p["base"][:-4] if p["base"].lower().endswith(".msg") else p["base"]
        rel = f"cuts/{k}.pdf"
        (out / rel).write_bytes(p["blob"])
        span = p["span"]
        cuts.append({
            "key": str(k), "file_id": p["file_id"], "name": mf.attachment_name(base, span, taken),
            "pages": f"{span[0]}-{span[1]}" if span else "", "page_count": p["count"],
            "sha256": hashlib.sha256(p["blob"]).hexdigest(), "size": len(p["blob"]), "path": rel,
        })  # fmt: skip
    try:
        batches_mod.batches(cuts)
    except batches_mod.BatchesRefused as exc:
        raise Refused(f"the files will not fit the replies one request can carry ({exc}); nothing is sent") from exc
    return cuts


__all__ = ["SENDABLE", "as_stored", "cuts_of", "page_count", "prepare", "source_pdf", "spans"]
