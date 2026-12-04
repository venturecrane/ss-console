"""The ONE letter reader: a firm's letter as its parts, read from its Word blocks.

A letter is, in order: the letterhead (the page-one header's blocks and a
table opening the body; only with neither, the paragraphs above the date),
any legend over the date, the date, the delivery lines ("Via Email", a line
it runs onto included), the addressee, the re (a "Re:" or "Regarding:" line,
the labelled lines straight above it and the lines under it, or a table whose
first cell is the label), the salutation (a letter may have none: its body
then starts after the re, else after the addressee), the body, the closing,
and the foot (``letter_foot``): the firm's lines under the closing when the
firm signs that way, each signer (name and title lines, after a signature
space of empty paragraphs), initials, enclosure and cc lines in any order,
and any trailing lines that are none of these. Every block belongs to
exactly one part.

``blocks_of`` gives the blocks to read: the page-one header's (ids ``h.p<i>``,
``h.t<i>.r<j>``), then the body's (``blocks.from_document``). ``read`` gives a
``Letter`` or an ``Unread`` naming a reason code (``CODES``) and the block it
stopped at, never words: the learner's report counts letters by code.

A line over the date is decided by what the firm's letters agree on
(``agree``, ``letter_agreement``): with no header letterhead, a line only
some of the firm's letters carry is a legend, never the letterhead. A foot
line is decided by its label, then its shape (``letter_foot``).

Pure code, $0. Nothing routes to it yet; the revise lane's letter-body
selector is pointed at it in a later piece.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import blocks as blocks_mod, letter_foot as foot
from .letter_agreement import Agreed, fold
from .letter_foot import index_of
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
    "name_in_form",
    "starter_derived",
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
#: A delivery line that runs onto the next ("VIA FACSIMILE AND" / "U.S. MAIL").
_OPEN_END = re.compile(r"(?:\band|\bor|&|,|/)$", re.I)
_JOIN_START = re.compile(r"^(?:and|or|&)\b", re.I)
#: A legend: words no letterhead prints ("Confidential Settlement Communication").
_LEGEND = re.compile(
    r"\b(confidential|privileged|settlement|without prejudice|work product|attorney[- ]client|"
    r"(?:in)?admissible|rule 408|evidence code|personal and private)\b",
    re.I,
)
_RE = re.compile(r"^(?:re|in re|subject|regarding)(?=\s*:|\s|$)", re.I)
#: A labelled line ("Your Insured:", "Claim No.:"); the labels a firm puts in
#: the addressee block (attention, contact numbers) are never re-block lines.
_FIELD = re.compile(r"^[A-Za-z][A-Za-z .'#/&()-]{0,39}?\s*:(?!\d)")
_ADDRESS_LABEL = re.compile(r"^(?:attn|attention|phone|tel|telephone|fax|facsimile|e-?mail|cell)\b", re.I)
#: A salutation: ends ":" or ",", or (with no stop) a short "Dear ..." line.
_SALUTATION = re.compile(
    r"^(?:(?:dear|to whom|ladies|gentlemen|greetings|hello|hi)\b.*[:,]|"
    r"(?:dear|to whom it may concern|ladies and gentlemen|gentlemen)\b[^.:,;!?]{0,50})$",
    re.I,
)
_CLOSING = re.compile(
    r"^(?:very truly yours|yours (?:very )?truly|sincerely(?: yours)?|respectfully(?: yours| submitted)?|"
    r"(?:with )?(?:best|kind|warm(?:est)?)? ?regards|best|cordially(?: yours)?|thank you)[,.]?$",
    re.I,
)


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
    #: None for a letter with no salutation (the body follows the re).
    salutation: str | None
    body: list[str]
    closing: str
    #: The firm's name under the closing, when the letter carries one (its
    #: first line; ``firm_more`` holds any line under it, "A Professional
    #: Corporation").
    firm_line: str | None
    #: The signer's name, then each title line under it.
    signer: list[str]
    initials: list[str] = field(default_factory=list)
    cc: list[str] = field(default_factory=list)
    enc: list[str] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    firm_more: list[str] = field(default_factory=list)
    #: Each further signer stacked under the same closing, as ``signer``.
    cosigners: list[list[str]] = field(default_factory=list)
    #: Lines above the date that are not the letterhead and not delivery
    #: words (a confidentiality legend under a header letterhead).
    legend: list[str] = field(default_factory=list)
    #: Lines after the signers that are no part of a letter's foot (a note,
    #: a second page): never read as the signer's.
    trailer: list[str] = field(default_factory=list)

    def block(self, bid: str) -> Block:
        return next(b for b in self.blocks if b.id == bid)

    def signers(self) -> list[list[str]]:
        """Every signer's ids, the first signer first."""
        return [self.signer, *self.cosigners]

    def re_line(self) -> Block | None:
        """The re's labelled line ("Re:", "Regarding:"), under any lines above it."""
        return next((b for b in map(self.block, self.re) if _RE.match(b.text.split(" | ", 1)[0])), None)

    def assignment(self) -> list[tuple[str, str]]:
        """Every (block id, part); each id once when the reader is right."""
        sal = [self.salutation] if self.salutation else []
        one = {"date": [self.date], "salutation": sal, "closing": [self.closing]}
        many = {
            "letterhead": self.letterhead,
            "legend": self.legend,
            "delivery": self.delivery,
            "addressee": self.addressee,
            "re": self.re,
            "body": self.body,
            "firm_line": ([self.firm_line] if self.firm_line else []) + self.firm_more,
            "signer": [i for s in self.signers() for i in s],
            "initials": self.initials,
            "cc": self.cc,
            "enc": self.enc,
            "trailer": self.trailer,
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


def _table(bid: str) -> str:
    return bid.split(".r", 1)[0]


def _re_ids(body: list[Block], at: int, end: int) -> list[str]:
    """The re's blocks: its row's whole table, or its line and the lines under it."""
    b = body[at]
    if b.in_table:
        return [x.id for x in body[at:end] if x.in_table and _table(x.id) == _table(b.id)]
    return [x.id for x in body[at:end]]


def is_delivery(text: str) -> bool:
    return bool(_DELIVERY.match(" ".join(text.split())))


def delivery_lines(texts: list[str]) -> list[int]:
    """Which of these lines are delivery words, by position: a line the
    delivery line above runs onto ("VIA FACSIMILE AND" / "U.S. MAIL") included."""
    out: list[int] = []
    prev: str | None = None
    for k, text in enumerate(texts):
        t = " ".join(text.split())
        joined = prev is not None and (bool(_OPEN_END.search(prev)) or bool(_JOIN_START.match(t)))
        prev = t if (_DELIVERY.match(t) or joined) else None
        out += [k] if prev is not None else []
    return out


def _delivery(lines: list[Block]) -> list[str]:
    return [lines[k].id for k in delivery_lines([b.text for b in lines])]


def _re_start(between: list[Block], re_at: int) -> int:
    """Where the re block starts: its labelled line, or the labelled lines
    straight above it ("Your Insured:", "Claim No.:")."""
    k = re_at
    while k > 0:
        t = between[k - 1].text.strip()
        if not _FIELD.match(t) or _ADDRESS_LABEL.match(t) or is_delivery(t):
            break
        k -= 1
    return k


def _head(body: list[Block], date_at: int, sal_at: int) -> tuple[list[str], list[str], list[str]]:
    """Delivery, addressee and re ids between the date and the salutation."""
    between = body[date_at + 1 : sal_at]
    re_at = next((k for k, b in enumerate(between) if _RE.match(b.text.split(" | ", 1)[0])), None)
    delivery = _delivery(between)
    re_ids: list[str] = []
    if re_at is not None:
        start = _re_start(between, re_at)
        re_ids = [b.id for b in between[start:re_at]] + _re_ids(between, re_at, len(between))
        re_ids = [i for i in re_ids if i not in delivery]
    taken = set(delivery) | set(re_ids)
    addressee = [b.id for b in between if b.id not in taken]
    return delivery, addressee, re_ids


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


def read(blocks: list[Block], agreed: Agreed | None = None) -> Letter | Unread:
    """The letter these blocks are (``blocks_of``), or the code of why not.
    ``agreed`` is what the firm's letters agree on (``agree``); without it
    the letter is read on its own, by shape alone."""
    agreed = agreed or Agreed()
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
    close_at = _find(body, _CLOSING, (date_at if sal_at is None else sal_at) + 1, last=True)
    if close_at is None:
        return Unread("no_closing", body[date_at if sal_at is None else sal_at].id)
    head_end = sal_at if sal_at is not None else _head_end(body, date_at, close_at)
    if head_end is None:
        return Unread("no_salutation", body[date_at].id)
    start_at = head_end + (sal_at is not None)
    delivery, addressee, re_ids = _head(body, date_at, head_end)
    if not addressee:
        return Unread("no_addressee", body[date_at].id)
    if close_at == start_at:
        return Unread("no_body", body[close_at].id)
    after = body[close_at + 1 :]
    start, parts = foot.tail(after)
    signed = foot.signer(body[close_at], after[:start])
    if isinstance(signed, foot.Stop):
        return Unread(signed.code, signed.block_id)
    firm, signers, trail = signed
    letterhead, sent, legend = _above(header, body[:date_at], agreed)
    return Letter(
        letterhead=letterhead,
        date=body[date_at].id,
        delivery=sent + delivery,
        addressee=addressee,
        re=re_ids,
        salutation=None if sal_at is None else body[sal_at].id,
        body=[b.id for b in body[start_at:close_at]],
        closing=body[close_at].id,
        firm_line=firm[0] if firm else None,
        firm_more=firm[1:],
        signer=signers[0],
        cosigners=signers[1:],
        initials=parts["initials"],
        cc=parts["cc"],
        enc=parts["enc"],
        legend=legend,
        trailer=trail + parts["trailer"],
        blocks=list(blocks),
    )


def _head_end(body: list[Block], date_at: int, close_at: int) -> int | None:
    """Where a letter with no salutation's body starts: after the re's lines
    (its table, or its line and the lines straight under it), else after the
    addressee's lines; None when no body would be left before the closing. A
    line that ends a sentence is the body's, straight under them or not."""
    between = body[date_at + 1 : close_at]
    sent = set(delivery_lines([b.text for b in between]))
    re_at = next((k for k, b in enumerate(between) if _RE.match(b.text.split(" | ", 1)[0])), None)
    k = re_at if re_at is not None else next((n for n in range(len(between)) if n not in sent), None)
    if k is None:
        return None
    while (
        k + 1 < len(between)
        and index_of(between[k + 1].id) - index_of(between[k].id) <= 1
        and not foot.ends_sentence(between[k + 1].text)
    ):
        k += 1
    end = date_at + 1 + k + 1
    return end if end < close_at else None


def letterhead_lines(texts: list[str], agreed: Agreed | None = None) -> list[int]:
    """Which lines over the date of a letter with no header letterhead are
    its typed letterhead, by position. Delivery words never are; a legend
    never is (legend words, or a line only some of the firm's letters carry,
    ``Agreed.is_letterhead``)."""
    agreed = agreed or Agreed()
    sent = set(delivery_lines(texts))
    out = []
    for k, t in enumerate(texts):
        if k in sent or _LEGEND.search(t):
            continue
        if agreed.is_letterhead(t) is not False:
            out.append(k)
    return out


def _above(header: list[str], above: list[Block], agreed: Agreed) -> tuple[list[str], list[str], list[str]]:
    """Letterhead, delivery and legend ids over the date, as
    ``letterhead.find`` places the letterhead: the page-one header's blocks
    and a table opening the body; only with neither, the lines over the date
    ``letterhead_lines`` names. The rest are legend."""
    lead = above[0] if above and above[0].in_table else None
    table = [] if lead is None else [b.id for b in above if b.in_table and _table(b.id) == _table(lead.id)]
    rest = [b for b in above if b.id not in table]
    sent = _delivery(rest)
    if header or table:
        return header + table, sent, [b.id for b in rest if b.id not in sent]
    typed = {rest[k].id for k in letterhead_lines([b.text for b in rest], agreed)}
    return [b.id for b in rest if b.id in typed], sent, [b.id for b in rest if b.id not in typed and b.id not in sent]


def _anchors(blocks: list[Block]) -> list[Block] | None:
    """A letter's body lines over its date, without reading it; None with no date."""
    body = [b for b in blocks if not b.id.startswith("h.")]
    date_at = next((k for k, b in enumerate(body) if is_date(b.text)), None)
    return None if date_at is None else body[:date_at]


def agree(letters: list[list[Block]]) -> Agreed:
    """What the firm's letters (each as ``blocks_of``) agree on: of those
    with no header letterhead and no table opening the body, how many carry
    each line over the date."""
    above_n: dict[str, int] = {}
    plain = 0
    for blocks in letters:
        got = _anchors(blocks)
        if got is None:
            continue
        above = got
        if any(b.id.startswith("h.") for b in blocks) or (above and above[0].in_table):
            continue
        plain += 1
        for t in {fold(b.text) for b in above}:
            above_n[t] = above_n.get(t, 0) + 1
    return Agreed(letters=len(letters), plain=plain, above=above_n)


def document(path: Path) -> Any:
    """The open python-docx Document at ``path``."""
    import docx

    return docx.Document(str(path))


def open_letter(path: Path, identity: Any = None) -> tuple[Any, bool]:
    """The open Document at ``path``, and whether it is a file we made
    (``starter_derived``, never a firm's own letter): the one check is
    ``smokeball_connector.letterhead.is_starter_derived``, against
    ``identity`` (the seat's authored ``firm_identity`` when None)."""
    from smokeball_connector import letterhead as ours

    doc = document(path)
    return doc, ours.is_starter_derived(doc, ours.load_firm_identity() if identity is None else identity)


def label(text: str, pat: re.Pattern[str]) -> str:
    """The label a line opens with, as written ("Re:", "cc:", "Enclosures")."""
    m = pat.match(text)
    if m is None:
        return ""
    end = m.end()
    if end < len(text) and text[end] == ":":
        end += 1
    return text[:end].strip()


RE_LABEL, CC_LABEL, ENC_LABEL = _RE, foot.CC_LABEL, foot.ENC_LABEL

__all__ = ["CODES", "DATE_FORMATS", "Letter", "Unread", "blocks_of", "date_format", "index_of", "is_date", "read"]
