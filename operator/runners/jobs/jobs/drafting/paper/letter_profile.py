"""A firm's letter profile: the ``profile.py`` Template/StyleProfile machinery
with the letter's own ``FIELDS`` and ``CORE``, learned from the firm's own
finished letters (``learn.py --type letter``).

The ``CORE`` fields say which layout a letter is: where its letterhead sits
(``letterhead.place``: ``header``, ``body_table``, ``body_paragraphs`` or
``none``), what the letterhead prints (``letterhead.print``, the sha256 of
``letterhead.print_of``, never its words) and how the re is set
(``re.form``: ``label+tab`` a "Re:" line, ``table`` a re table, ``none``).
Letters sharing them are one template.

Every other field is measured off the Word file: the page margins in inches;
the body's font, size, alignment, first-line indent, line spacing and space
after, as Word resolves them (the paragraph, then its style chain, then the
document defaults); how the date is aligned and written; whether delivery
lines are present; the re label and its emphasis; the salutation's
punctuation; the closing words and whether the firm's name follows them; the
empty lines left for the signature; whether a title line follows the signer;
the cc and enclosure labels; and whether pages after the first carry a
header of their own (``own``), the same one (``same``) or none. Per template:
the letter count and ``letterhead.anchor_in`` (inches from the page edge).

Values are kept as seen: where letters disagree a field holds every value,
never one picked, with how many letters showed each (``counts``); ``settle``
orders them most letters first, first seen on a tie, so a 9:1 choice reads
apart from a 1:1. ``signatures`` holds each signer's signature blocks under a
hash of the name line, never the name.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, ClassVar

from . import blocks as blocks_mod, letter as letter_mod, letter_forms as forms, letterhead as lh_mod
from .profile import Seen, StyleProfile, Template, _fmt, _has

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SCHEMA = 1
TYPE = "letter"
CORE = ("letterhead.place", "letterhead.print", "re.form")
FIELDS = (
    "type",
    *CORE,
    "letterhead.anchor_in",
    "margin.top_in",
    "margin.right_in",
    "margin.bottom_in",
    "margin.left_in",
    "font.family",
    "font.size_pt",
    "body.align",
    "body.first_line_indent_in",
    "body.line_spacing",
    "body.space_after_pt",
    "date.align",
    "date.format",
    "delivery.present",
    "re.label",
    "re.emphasis",
    "salutation.punct",
    "closing.words",
    "closing.firm_line",
    "signature.gap_lines",
    "signer.title_line",
    "cc.label",
    "enc.label",
    "page2.header",
    "salutation.form",
    *(f"re.fields.{r}" for r in forms.ROLES),
    "delivery.words",
    "initials.form",
)
#: Measured per letter but kept per signer, not as a template field.
_SIGNER, _BLOCK = "signer.name", "signature.block"


@dataclass
class LetterTemplate(Template):
    """A letter layout: ``counts`` says how many of its letters showed each
    value of each field; ``signatures`` holds, per signer (``signer_key``),
    each signature block (line patterns) and how many letters carried it."""

    fields: ClassVar[tuple[str, ...]] = FIELDS
    counts: dict[str, dict[str, int]] = field(default_factory=dict)
    signatures: dict[str, dict[str, int]] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {**super().to_json(), "counts": self.counts, "signatures": self.signatures}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> LetterTemplate:
        t = super().from_json(data)
        assert isinstance(t, LetterTemplate)
        t.counts = {k: dict(v) for k, v in data.get("counts", {}).items()}
        t.signatures = {k: dict(v) for k, v in data.get("signatures", {}).items()}
        return t


@dataclass
class LetterProfile(StyleProfile):
    """``sources``: every letter learned, as ``{file_id, sha256, template}``
    (ids and hashes only, never a file name); ``unread``: how many letters
    the learn left out, by reason code (``letter.CODES``)."""

    template_cls: ClassVar[type[Template]] = LetterTemplate
    schema: ClassVar[int] = SCHEMA
    sources: list[dict[str, str]] = field(default_factory=list)
    unread: dict[str, int] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {**super().to_json(), "sources": self.sources, "unread": self.unread}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> LetterProfile:
        base = super().from_json(data)
        assert isinstance(base, LetterProfile)
        base.sources = [dict(s) for s in data.get("sources", [])]
        base.unread = {str(k): int(v) for k, v in data.get("unread", {}).items()}
        return base


def _in(twips: int) -> float:
    return round(twips / lh_mod.TWIPS, 3)


def _letterhead(doc: Any, out: dict[str, list[Seen]], agreed: Any) -> None:
    lh = lh_mod.find(doc, agreed)
    out["letterhead.place"] = [(lh.place, None)]
    if lh.place == "none":
        return
    out["letterhead.print"] = [(hashlib.sha256(lh_mod.print_of(lh)).hexdigest(), None)]
    try:
        at = lh_mod.anchor_in(doc, lh)
    except lh_mod.Unplaced:
        at = None
    if at is not None:
        out["letterhead.anchor_in"] = [(_in(at), None)]


def _margins(doc: Any, out: dict[str, list[Seen]]) -> None:
    m = lh_mod.margins_of(doc)
    for k in ("top", "right", "bottom", "left"):
        out[f"margin.{k}_in"] = [(_in(getattr(m, k)), None)]


class _Look:
    """How Word resolves a body paragraph's look: direct, style chain, defaults."""

    def __init__(self, doc: Any) -> None:
        self.st = blocks_mod._Styles.of(doc.styles.element)
        dd = doc.styles.element.find(f"{_W}docDefaults")
        self.rpr = None if dd is None else dd.find(f"{_W}rPrDefault/{_W}rPr")
        self.ppr = None if dd is None else dd.find(f"{_W}pPrDefault/{_W}pPr")

    def _sid(self, p: Any) -> str | None:
        ps = p.find(f"{_W}pPr/{_W}pStyle")
        return self.st.default_para if ps is None else ps.get(f"{_W}val")

    def para(self, p: Any, tag: str, attr: str) -> str | None:
        for pr in [p.find(f"{_W}pPr"), *(s.find(f"{_W}pPr") for s in self.st.chain(self._sid(p))), self.ppr]:
            el = None if pr is None else pr.find(f"{_W}{tag}")
            if el is not None and el.get(f"{_W}{attr}") is not None:
                return el.get(f"{_W}{attr}")
        return None

    def run(self, p: Any, r: Any, tag: str, attrs: tuple[str, ...]) -> str | None:
        rpr = r.find(f"{_W}rPr")
        rs = None if rpr is None else rpr.find(f"{_W}rStyle")
        chain = [rpr, *(s.find(f"{_W}rPr") for s in self.st.chain(None if rs is None else rs.get(f"{_W}val")))]
        chain += [*(s.find(f"{_W}rPr") for s in self.st.chain(self._sid(p))), self.rpr]
        for pr in chain:
            el = None if pr is None else pr.find(f"{_W}{tag}")
            for a in attrs:
                if el is not None and el.get(f"{_W}{a}") is not None:
                    return ("theme:" if a.endswith("Theme") else "") + str(el.get(f"{_W}{a}"))
        return None


def _spacing(look: _Look, p: Any) -> str | float | None:
    line, rule = look.para(p, "spacing", "line"), look.para(p, "spacing", "lineRule")
    if line is None:
        return None
    if rule in (None, "auto"):
        return round(int(line) / 240, 2)
    return f"{int(line) / 20:g}pt {rule}"


def _indent(look: _Look, p: Any) -> float:
    first, hang = look.para(p, "ind", "firstLine"), look.para(p, "ind", "hanging")
    return _in(-int(hang)) if hang is not None else _in(int(first or 0))


def _add(out: dict[str, list[Seen]], name: str, value: Any, bid: str) -> None:
    if value is None:
        return
    got = out.setdefault(name, [])
    if not any(_has([v], value) for v, _ in got):
        got.append((value, bid))


def _body(doc: Any, lt: letter_mod.Letter, out: dict[str, list[Seen]]) -> None:
    look, body = _Look(doc), list(doc.element.body.iterchildren())
    for bid in lt.body:
        b = lt.block(bid)
        if b.in_table or b.in_textbox:
            continue
        p = body[letter_mod.index_of(bid)]
        _add(out, "body.align", b.align, bid)
        _add(out, "body.first_line_indent_in", _indent(look, p), bid)
        _add(out, "body.line_spacing", _spacing(look, p), bid)
        after = look.para(p, "spacing", "after")
        _add(out, "body.space_after_pt", None if after is None else int(after) / 20, bid)
        for r in blocks_mod._runs(p):
            _add(out, "font.family", look.run(p, r, "rFonts", ("ascii", "asciiTheme")), bid)
            sz = look.run(p, r, "sz", ("val",))
            _add(out, "font.size_pt", None if sz is None else int(sz) / 2, bid)


def _emphasis(b: Any) -> str:
    return "bold" if b.bold else "caps" if b.caps else "plain"


def _head(lt: letter_mod.Letter, out: dict[str, list[Seen]]) -> None:
    d = lt.block(lt.date)
    out["date.align"] = [(d.align, d.id)]
    out["date.format"] = [(letter_mod.date_format(d.text) or "", d.id)]
    out["delivery.present"] = [(bool(lt.delivery), lt.date)]
    if not lt.re:
        out["re.form"] = [("none", lt.salutation)]
    else:
        r = lt.re_line() or lt.block(lt.re[0])
        out["re.form"] = [("table" if r.in_table else "label+tab", r.id)]
        out["re.label"] = [(letter_mod.label(r.text.split(" | ", 1)[0], letter_mod.RE_LABEL), r.id)]
        out["re.emphasis"] = [(_emphasis(r), r.id)]
    if lt.salutation is None:
        out["salutation.punct"] = [("none", lt.date)]
    else:
        s = lt.block(lt.salutation)
        out["salutation.punct"] = [(s.text[-1] if s.text[-1] in ":,;" else "none", s.id)]


def gap_lines(doc: Any, above: str, below: str) -> int:
    """The empty paragraphs Word holds between two body blocks: paragraphs
    counted, not body children (a content control holding blank lines is its
    lines)."""
    body = list(doc.element.body.iterchildren())
    between = body[letter_mod.index_of(above) + 1 : letter_mod.index_of(below)]
    return sum(1 for el in between for _ in el.iter(f"{_W}p"))


def _gaps(doc: Any, lt: letter_mod.Letter) -> list[int]:
    """Each signer's signature space: from the firm's last line (else the
    closing) to the first signer, then from each signer to the next."""
    above = ([lt.closing, lt.firm_line, *lt.firm_more] if lt.firm_line else [lt.closing])[-1]
    out = []
    for ids in lt.signers():
        out.append(gap_lines(doc, above, ids[0]))
        above = ids[-1]
    return out


def _foot(doc: Any, lt: letter_mod.Letter, out: dict[str, list[Seen]]) -> None:
    c = lt.block(lt.closing)
    out["closing.words"] = [(c.text, c.id)]
    out["closing.firm_line"] = [(lt.firm_line is not None, c.id)]
    out["signature.gap_lines"] = [(_gaps(doc, lt)[0], lt.signer[0])]
    out["signer.title_line"] = [(len(lt.signer) > 1, lt.signer[0])]
    for part, pat in (("cc", letter_mod.CC_LABEL), ("enc", letter_mod.ENC_LABEL)):
        ids = getattr(lt, part)
        if ids:
            out[f"{part}.label"] = [(letter_mod.label(lt.block(ids[0]).text, pat), ids[0])]


def _page2(doc: Any) -> str:
    sec = doc.sections[0]
    hdr = sec.header
    has = not hdr.is_linked_to_previous and lh_mod._has_content(hdr._element)
    if not has:
        return "none"
    return "own" if sec.different_first_page_header_footer else "same"


def measure(doc: Any, lt: letter_mod.Letter, agreed: Any = None) -> dict[str, list[Seen]]:
    """Every style value this letter shows, per field, each with the block it
    was measured on (None for what belongs to the page, not a block).
    ``agreed`` is what the firm's letters agree on (``letter.agree``), as the
    letter was read with."""
    out: dict[str, list[Seen]] = {"type": [(TYPE, lt.date)]}
    _letterhead(doc, out, agreed)
    _margins(doc, out)
    _body(doc, lt, out)
    _head(lt, out)
    _foot(doc, lt, out)
    _forms(doc, lt, out)
    out["page2.header"] = [(_page2(doc), None)]
    return {k: v for k, v in out.items() if v}


def _forms(doc: Any, lt: letter_mod.Letter, out: dict[str, list[Seen]]) -> None:
    """The patterns of the variable lines (``letter_forms``)."""
    if lt.salutation is None:
        out["salutation.form"] = [(forms.NO_SALUTATION, lt.date)]
    else:
        out["salutation.form"] = [(forms.salutation_form(lt.block(lt.salutation).text), lt.salutation)]
    if lt.re:
        out[f"re.fields.{forms.role(lt)}"] = [(forms.re_fields(lt), lt.re[0])]
    out["delivery.words"] = [(forms.pattern(lt.block(i).text), i) for i in lt.delivery]
    out["initials.form"] = [(forms.initials_form(lt.block(i).text), i) for i in lt.initials]
    signed = [forms.signature(lt, ids, gap) for ids, gap in zip(lt.signers(), _gaps(doc, lt), strict=True)]
    out[_SIGNER] = [(key, ids[0]) for (key, _), ids in zip(signed, lt.signers(), strict=True)]
    out[_BLOCK] = [(block, ids[0]) for (_, block), ids in zip(signed, lt.signers(), strict=True)]


def add(t: LetterTemplate, seen: dict[str, list[Seen]]) -> None:
    """Add one letter's measures to ``t``: a value not yet seen becomes a
    variant, and every value's letter count goes up by one; the signature
    block is counted under the signer's name line."""
    t.documents += 1
    for name, obs in seen.items():
        if name in (_SIGNER, _BLOCK):
            continue
        got, counted = t.values.setdefault(name, []), t.counts.setdefault(name, {})
        for value in dict.fromkeys(_fmt(v) for v, _ in obs):
            counted[value] = counted.get(value, 0) + 1
        for value, _ in obs:
            if not _has(got, value):
                got.append(value)
    for (key, _), (block, _) in zip(seen.get(_SIGNER, []), seen.get(_BLOCK, []), strict=True):
        blocks = t.signatures.setdefault(str(key), {})
        blocks[str(block)] = blocks.get(str(block), 0) + 1


def settle(t: LetterTemplate) -> None:
    """Order every field's values, and its counts, by how many letters showed
    each, the most first; values on a tie stay in the order first seen."""
    for name, vals in t.values.items():
        counted = t.counts.get(name, {})
        vals.sort(key=lambda v: -counted.get(_fmt(v), 0))
        t.counts[name] = {_fmt(v): counted.get(_fmt(v), 0) for v in vals}
    for name, blocks in t.signatures.items():
        t.signatures[name] = dict(sorted(blocks.items(), key=lambda kv: -kv[1]))


def core_key(seen: dict[str, list[Seen]]) -> tuple[tuple[str, ...] | None, ...]:
    """The letter's values on ``CORE``: letters sharing it are one layout."""
    return tuple(tuple(sorted({_fmt(v) for v, _ in seen[n]})) if n in seen else None for n in CORE)


__all__ = ["CORE", "FIELDS", "LetterProfile", "LetterTemplate", "add", "core_key", "gap_lines", "measure", "settle"]
