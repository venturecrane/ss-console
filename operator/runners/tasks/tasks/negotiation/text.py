"""Text from one fetched document, by kind: the negotiation watch's reader.

Moved here from the litigation status task's ``litigation/extract.py`` (only
the readers this kind of work uses), so the watch depends on nothing in that package:

* PDF: the text layer per page; a page with no text layer is a scan and is
  transcribed by the doorway's vision call (``ocr``). On a long document only
  the first ``HEAD`` and last ``TAIL`` scanned pages are transcribed (an offer
  letter's figure and date sit on its first or last page).
* ``.msg``: the demand kind's reader (which retries a body in cp1252); the
  headers, the body, and the text of PDF/DOCX attachments; one with no text
  is still named, so the readers are told of it (``messages.NO_TEXT``).
* ``.eml``: the stdlib MIME parser; plain or HTML body; attachments as above.
  Either's sent time is in the firm's own timezone: one email saved both ways
  has one date, and an evening send is not the next day.
* ``.doc``: antiword (the image installs it). ``.docx``: python-docx, then the
  page headers and footers, where a letterhead often is, after the letter.

A reader that raises, or text that comes out empty, is an ``ExtractFailure``:
never an empty document.
"""

from __future__ import annotations

import datetime as dt
import functools
import io
import re
from email import policy, utils
from email.parser import BytesParser
from pathlib import Path

from ..demand.pull import ATTACH_MIN_BYTES
from ..hand_notify import seat_tz
from ..matter import paid, pdf as matter_pdf, policy as matter_policy, readable
from ..text_rules import (
    OCR_PROMPT,
    PASSWORD,
    ExtractFailure,
    Ocr,
    doc_text,
    docx_text,
    html_text,
    paged as _pages,
    part_text,
    reading,
)

#: This kind's reading rules (``matter/policy``): the floor alone, the 3 + 2
#: scanned pages transcribed, and its own marker for one left unread.
POLICY = matter_policy.NEGOTIATION
HEAD, TAIL = int(POLICY.head or 0), int(POLICY.tail or 0)
DEFERRED = str(POLICY.deferred)
_UNREAD = re.compile(re.escape(DEFERRED).replace(re.escape("{n}"), r"\d+"))
_IMAGE = re.compile(r"(?i)\.(png|jpe?g|gif|bmp)$")


def render_png(pdf_bytes: bytes, page: int, long_side: int = matter_policy.COURT_LONG_SIDE) -> bytes:
    return matter_pdf.render_png(pdf_bytes, page, long_side)


#: The scanned pages to transcribe: all of them on a short document, only those
#: among the first ``HEAD`` and last ``TAIL`` pages on a long one.
ocr_pages = functools.partial(readable.negotiation_ocr_pages, floor=int(POLICY.floor or 0), head=HEAD, tail=TAIL)


def unread(text: str) -> bool:
    """Whether a page in the text was left untranscribed: what it states is not known."""
    return bool(_UNREAD.search(text))


def pdf_text(data: bytes, ocr: Ocr | None) -> tuple[str, int]:
    """(paged text, scanned pages sent to vision)."""
    texts, _picks, images = matter_pdf.court_layers(data, ocr_pages, vision=ocr is not None)
    deferred = readable.plan(texts, POLICY).deferred
    sha = paid.content_sha(data)
    scanned = 0
    for i, png in images:
        assert ocr is not None
        with paid.page(sha, i + 1, POLICY.render):
            texts[i] = ocr(png)
        scanned += 1
    for i in deferred:
        texts[i] = DEFERRED.format(n=i + 1)
    return _pages(texts), scanned


def _edges(data: bytes) -> list[str]:
    """A Word letter's page headers and footers, each distinct line once, those in tables and text boxes
    included; a line break inside a paragraph starts a new line."""
    import docx
    from docx.oxml.ns import qn

    text, tab, breaks = qn("w:t"), qn("w:tab"), (qn("w:br"), qn("w:cr"))
    out: dict[str, None] = {}
    for s in docx.Document(io.BytesIO(data)).sections:
        first = (s.first_page_header, s.first_page_footer) if s.different_first_page_header_footer else ()
        for edge in (*first, s.header, s.even_page_header, s.footer, s.even_page_footer):
            for p in () if edge.is_linked_to_previous else edge._element.iter(qn("w:p")):
                own = (t for t in p.iter(text, tab, *breaks) if next(t.iterancestors(qn("w:p"))) is p)
                said = "".join(t.text or "" if t.tag == text else "\t" if t.tag == tab else "\n" for t in own)
                out |= dict.fromkeys(x.strip() for x in said.splitlines() if x.strip())
    return list(out)


def _with_edges(data: bytes) -> str:
    """The shared reader's words of a Word letter, then its page headers and footers."""
    with reading("docx"):
        return "\n".join([docx_text(data), *_edges(data)])


def _sent(raw: str) -> str:
    """An email's own sent time in the firm's timezone; as written when it names no offset or the seat no zone."""
    tz = seat_tz()
    for read in (utils.parsedate_to_datetime, dt.datetime.fromisoformat):
        try:
            when = read(raw.strip())
        except (TypeError, ValueError, IndexError):
            continue
        return when.astimezone(tz).isoformat(" ") if tz and when.tzinfo else raw
    return raw


def _attachment_text(name: str, blob: bytes, ocr: Ocr | None) -> str:
    low = name.lower()
    try:
        if low.endswith(".pdf"):
            return pdf_text(blob, ocr)[0]
        if low.endswith(".docx"):
            return _with_edges(blob)
    except ExtractFailure as exc:
        return f"[attachment could not be read: {exc.problem.split(':')[0]}]"
    return ""


def _email(head: dict[str, str], body: str, atts: list[tuple[str, bytes]], ocr: Ocr | None) -> str:
    head = {**head, "Date": _sent(head["Date"])}
    out = "\n".join(f"{k}: {v}" for k, v in head.items()) + "\n\n" + body.strip()
    for name, blob in atts:
        out += f"\n\n[ATTACHMENT] {name}"
        text = _attachment_text(name, blob, ocr)
        if text.strip():
            out += "\n" + text
    return out


def msg_text(path: Path, ocr: Ocr | None) -> str:
    from ..demand.pull import _open_msg, head_parties

    m = _open_msg(path)
    if m is None:
        raise ExtractFailure("msg_unreadable: the Outlook container did not open in either encoding")
    sender, to = head_parties(m)
    head = {"From": sender, "To": to, "Date": m["date"], "Subject": m["subject"]}
    # A small picture is a signature's logo, never a letter.
    atts = [(n, b) for n, b in m["attachments"] if not (_IMAGE.search(n) and len(b) < ATTACH_MIN_BYTES)]
    return _email(head, m["body"], atts + [(n, b"") for n in m["unread"]], ocr)


def eml_text(data: bytes, ocr: Ocr | None) -> str:
    msg = BytesParser(policy=policy.default).parsebytes(data)
    body_part = msg.get_body(preferencelist=("plain", "html"))
    body = ""
    if body_part is not None:
        content = part_text(body_part)
        body = html_text(content) if body_part.get_content_type() == "text/html" else content
    atts = []
    for part in msg.iter_attachments():
        payload = part.get_payload(decode=True)
        blob = payload if isinstance(payload, bytes) else b""
        logo = part.get("Content-ID") or len(blob) < ATTACH_MIN_BYTES
        if not (part.get_content_maintype() == "image" and logo):
            atts.append((part.get_filename() or "attachment", blob))
    head = {k: str(msg.get(k) or "") for k in ("From", "To", "Date", "Subject")}
    return _email(head, body, atts, ocr)


def text_of(path: Path, ext: str, ocr: Ocr | None) -> tuple[str, int]:
    """(text, scanned pages); raises ExtractFailure."""
    ext = ext.lower()
    data = path.read_bytes()
    if not data:
        raise ExtractFailure("empty_file: the file has no bytes")
    if ext == ".pdf":
        return pdf_text(data, ocr)
    if ext == ".msg":
        return msg_text(path, ocr), 0
    if ext == ".eml":
        return eml_text(data, ocr), 0
    if ext == ".doc":
        return doc_text(path), 0
    if ext == ".docx":
        return _with_edges(data), 0
    raise ExtractFailure(f"unsupported: no reader for {ext or 'a file without an extension'}")


__all__ = ["OCR_PROMPT", "PASSWORD", "ExtractFailure", "Ocr", "ocr_pages", "pdf_text", "text_of"]
