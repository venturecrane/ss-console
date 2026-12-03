"""The ONE letter reader: a firm's letter as its parts, read from its Word blocks.

A letter is, in order: the letterhead (the page-one header's blocks, and any
body table or paragraphs above the date), the date, the delivery lines ("Via
Email"), the addressee, the re (a "Re:" line and the lines under it, or a
table whose first cell is the label), the salutation, the body, the closing
(and the firm's name under it when the firm signs that way), the signer (name
and title lines), then initials, enclosure and cc lines in any order. Every
block belongs to exactly one part.

``blocks_of`` gives the blocks to read: the page-one header's (ids ``h.p<i>``,
``h.t<i>.r<j>``), then the body's (``blocks.from_document``). ``read`` gives a
``Letter`` or an ``Unread`` naming a reason code (``CODES``) and the block it
stopped at, never words: the learner's report counts letters by code.

Pure code, $0. Nothing routes to it yet; the revise lane's letter-body
selector is pointed at it in a later piece.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import blocks as blocks_mod
from .model import Block

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

#: Why a letter was not read. Each is a code, never the letter's words.
CODES = (
    "revised",
    "placeholder",
    "empty",
    "no_date",
    "no_salutation",
    "no_addressee",
    "no_closing",
    "no_body",
    "no_signer",
    "signature_unplaced",
    "tail_unread",
)

_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
_MON = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"
#: Date format name to its pattern, the first that matches names the format.
DATE_FORMATS = {
    "month_d_yyyy": re.compile(rf"^(?:{_MONTHS})\s+\d{{1,2}}(?:st|nd|rd|th)?,\s*\d{{4}}$", re.I),
    "mon_d_yyyy": re.compile(rf"^(?:{_MON})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,\s*\d{{4}}$", re.I),
    "d_month_yyyy": re.compile(rf"^\d{{1,2}}\s+(?:{_MONTHS})\s+\d{{4}}$", re.I),
    "m/d/yyyy": re.compile(r"^\d{1,2}/\d{1,2}/\d{2,4}$"),
}
_DELIVERY = re.compile(
    r"^(?:sent\s+)?(?:via|by)\s+(?:e-?mail|electronic|u\.?s\.?|first|certified|regular|facsimile|fax|hand|"
    r"overnight|fed|federal|messenger|personal|courier|mail|ups|dhl)|^(?:certified|registered)\s+mail",
    re.I,
)
_RE = re.compile(r"^(?:re|in re|subject)(?=\s*:|\s|$)", re.I)
_SALUTATION = re.compile(r"^(?:dear|to whom|ladies|gentlemen|greetings|hello|hi)\b.*[:,]$", re.I)
_CLOSING = re.compile(
    r"^(?:very truly yours|yours (?:very )?truly|sincerely(?: yours)?|respectfully(?: yours| submitted)?|"
    r"(?:with )?(?:best|kind|warm(?:est)?)? ?regards|best|cordially(?: yours)?|thank you)[,.]?$",
    re.I,
)
_INITIALS = re.compile(r"^[A-Za-z]{2,4}\s*[/:]\s*[A-Za-z]{2,4}$")
_CC = re.compile(r"^(?:b?cc\s*[:.]?|c\s*:|cop(?:y|ies) to\s*:?)(?=\s|$)", re.I)
_ENC = re.compile(r"^(enclosures?|encl?\.|encls\.|attachments?)(?=\s|:|$|\()", re.I)
_FIRM_WORDS = re.compile(r"\b(llp|llc|pllc|p\.?c\.?|apc|a\.?p\.?c\.?|law|firm|group|associates|attorneys)\b", re.I)
_ID = re.compile(r"^[pt](\d+)")


@dataclass(frozen=True)
class Unread:
    """The letter could not be read: a reason code (``CODES``) and the block
    the reader stopped at."""

    code: str
    block_id: str | None = None


@dataclass
class Letter:
    """A read letter: each part as the ids of its blocks."""

    letterhead: list[str]
    date: str
    delivery: list[str]
    addressee: list[str]
    re: list[str]
    salutation: str
    body: list[str]
    closing: str
    #: The firm's name under the closing, when the letter carries one.
    firm_line: str | None
    #: The signer's name, then each title line under it.
    signer: list[str]
    initials: list[str] = field(default_factory=list)
    cc: list[str] = field(default_factory=list)
    enc: list[str] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)

    def block(self, bid: str) -> Block:
        return next(b for b in self.blocks if b.id == bid)

    def assignment(self) -> list[tuple[str, str]]:
        """Every (block id, part); each id once when the reader is right."""
        one = {"date": [self.date], "salutation": [self.salutation], "closing": [self.closing]}
        many = {
            "letterhead": self.letterhead,
            "delivery": self.delivery,
            "addressee": self.addressee,
            "re": self.re,
            "body": self.body,
            "firm_line": [self.firm_line] if self.firm_line else [],
            "signer": self.signer,
            "initials": self.initials,
            "cc": self.cc,
            "enc": self.enc,
        }
        return [(i, k) for k, ids in {**one, **many}.items() for i in ids]


def date_format(text: str) -> str | None:
    """The name of the date format ``text`` is written in, or None when it is no date."""
    t = " ".join(text.split())
    return next((name for name, pat in DATE_FORMATS.items() if pat.match(t)), None)


def is_date(text: str) -> bool:
    return date_format(text) is not None


def page_one_header(section: Any) -> Any:
    """The header Word prints on the section's first page, or None."""
    hdr = section.first_page_header if section.different_first_page_header_footer else section.header
    return None if hdr.is_linked_to_previous else hdr


def blocks_of(doc: Any) -> list[Block]:
    """The page-one header's blocks, then the body's."""
    out: list[Block] = []
    hdr = page_one_header(doc.sections[0]) if doc.sections else None
    if hdr is not None:
        st = blocks_mod._Styles.of(doc.styles.element)
        nb = blocks_mod._Numbering.of(None)
        for i, el in enumerate(hdr._element.iterchildren()):
            if el.tag == f"{_W}p":
                b = blocks_mod._para_block(f"h.p{i}", el, st, nb)
                out += [b] if b is not None else []
            elif el.tag == f"{_W}tbl":
                rows = [blocks_mod._row_block(f"h.t{i}.r{j}", r) for j, r in enumerate(el.iterchildren(f"{_W}tr"))]
                out += [r for r in rows if r is not None]
    return out + blocks_mod.from_document(doc)


def index_of(bid: str) -> int:
    """The body position of a body block id (``p7``, ``t3.r1``)."""
    m = _ID.match(bid)
    return -1 if m is None else int(m.group(1))


def _table(bid: str) -> str:
    return bid.split(".r", 1)[0]


def _re_ids(body: list[Block], at: int, end: int) -> list[str]:
    """The re's blocks: its row's whole table, or its line and the lines under it."""
    b = body[at]
    if b.in_table:
        return [x.id for x in body[at:end] if x.in_table and _table(x.id) == _table(b.id)]
    return [x.id for x in body[at:end]]


def _head(body: list[Block], date_at: int, sal_at: int) -> tuple[list[str], list[str], list[str]]:
    """Delivery, addressee and re ids between the date and the salutation."""
    between = body[date_at + 1 : sal_at]
    re_at = next((k for k, b in enumerate(between) if _RE.match(b.text.split(" | ", 1)[0])), None)
    delivery = [b.id for b in between if _DELIVERY.match(b.text)]
    re_ids = [] if re_at is None else [i for i in _re_ids(between, re_at, len(between)) if i not in delivery]
    taken = set(delivery) | set(re_ids)
    addressee = [b.id for b in between if b.id not in taken]
    return delivery, addressee, re_ids


def _tail_kind(text: str) -> str | None:
    if _INITIALS.match(text):
        return "initials"
    if _CC.match(text):
        return "cc"
    return "enc" if _ENC.match(text) else None


def _tail(after: list[Block]) -> tuple[int, dict[str, list[str]]] | Unread:
    """Where the initials, cc and enclosure lines start, and their ids by part."""
    start = next((k for k, b in enumerate(after) if _tail_kind(b.text)), len(after))
    parts: dict[str, list[str]] = {"initials": [], "cc": [], "enc": []}
    last = None
    for b in after[start:]:
        kind = _tail_kind(b.text) or last
        if kind is None or (kind == "initials" and not _tail_kind(b.text)):
            return Unread("tail_unread", b.id)
        parts[kind].append(b.id)
        last = kind
    return start, parts


def _signer(closing: Block, sign: list[Block]) -> tuple[str | None, list[str]] | Unread:
    """The firm line (or None) and the signer's ids. The signer follows the
    signature space: the first gap of empty paragraphs after the closing."""
    if not sign:
        return Unread("no_signer", closing.id)
    prev = closing
    for k, b in enumerate(sign):
        if index_of(b.id) - index_of(prev.id) > 1:
            if k == 0:
                return None, [x.id for x in sign]
            firm = sign[0]
            if k > 1 or not (firm.caps or _FIRM_WORDS.search(firm.text)):
                return Unread("signature_unplaced", b.id)
            return firm.id, [x.id for x in sign[1:]]
        prev = b
    return None, [x.id for x in sign]


def _find(body: list[Block], pat: re.Pattern[str], start: int, last: bool = False) -> int | None:
    hits = [k for k in range(start, len(body)) if pat.match(body[k].text)]
    if not hits:
        return None
    return hits[-1] if last else hits[0]


def _unfinished(blocks: list[Block]) -> Unread | None:
    from .read import _PLACEHOLDER

    revised = next((b for b in blocks if b.revised), None)
    if revised is not None:
        return Unread("revised", revised.id)
    unfilled = next((b for b in blocks if _PLACEHOLDER.search(b.text)), None)
    return None if unfilled is None else Unread("placeholder", unfilled.id)


def read(blocks: list[Block]) -> Letter | Unread:
    """The letter these blocks are (``blocks_of``), or the code of why not."""
    if not blocks:
        return Unread("empty")
    stop = _unfinished(blocks)
    if stop is not None:
        return stop
    header = [b.id for b in blocks if b.id.startswith("h.")]
    body = [b for b in blocks if not b.id.startswith("h.")]
    date_at = next((k for k, b in enumerate(body) if is_date(b.text)), None)
    if date_at is None:
        return Unread("no_date", body[0].id if body else None)
    sal_at = _find(body, _SALUTATION, date_at + 1)
    if sal_at is None:
        return Unread("no_salutation", body[date_at].id)
    delivery, addressee, re_ids = _head(body, date_at, sal_at)
    if not addressee:
        return Unread("no_addressee", body[date_at].id)
    close_at = _find(body, _CLOSING, sal_at + 1, last=True)
    if close_at is None:
        return Unread("no_closing", body[sal_at].id)
    if close_at == sal_at + 1:
        return Unread("no_body", body[close_at].id)
    after = body[close_at + 1 :]
    tail = _tail(after)
    if isinstance(tail, Unread):
        return tail
    start, parts = tail
    signed = _signer(body[close_at], after[:start])
    if isinstance(signed, Unread):
        return signed
    firm, signer = signed
    return Letter(
        letterhead=header + [b.id for b in body[:date_at]],
        date=body[date_at].id,
        delivery=delivery,
        addressee=addressee,
        re=re_ids,
        salutation=body[sal_at].id,
        body=[b.id for b in body[sal_at + 1 : close_at]],
        closing=body[close_at].id,
        firm_line=firm,
        signer=signer,
        initials=parts["initials"],
        cc=parts["cc"],
        enc=parts["enc"],
        blocks=list(blocks),
    )


def read_file(path: Path) -> tuple[Any, Letter | Unread]:
    """The open Document at ``path`` and the letter read from it."""
    import docx

    doc = docx.Document(str(path))
    return doc, read(blocks_of(doc))


def label(text: str, pat: re.Pattern[str]) -> str:
    """The label a line opens with, as written ("Re:", "cc:", "Enclosures")."""
    m = pat.match(text)
    if m is None:
        return ""
    end = m.end()
    if end < len(text) and text[end] == ":":
        end += 1
    return text[:end].strip()


RE_LABEL, CC_LABEL, ENC_LABEL = _RE, _CC, _ENC

__all__ = ["CODES", "DATE_FORMATS", "Letter", "Unread", "blocks_of", "date_format", "is_date", "read"]
