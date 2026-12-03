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
never one picked.
"""

from __future__ import annotations

import hashlib
from typing import Any, ClassVar

from . import blocks as blocks_mod, letter as letter_mod, letterhead as lh_mod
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
)


class LetterTemplate(Template):
    fields: ClassVar[tuple[str, ...]] = FIELDS


class LetterProfile(StyleProfile):
    template_cls: ClassVar[type[Template]] = LetterTemplate
    schema: ClassVar[int] = SCHEMA


def _in(twips: int) -> float:
    return round(twips / lh_mod.TWIPS, 3)


def _letterhead(doc: Any, out: dict[str, list[Seen]]) -> None:
    lh = lh_mod.find(doc)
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
        r = lt.block(lt.re[0])
        out["re.form"] = [("table" if r.in_table else "label+tab", r.id)]
        out["re.label"] = [(letter_mod.label(r.text.split(" | ", 1)[0], letter_mod.RE_LABEL), r.id)]
        out["re.emphasis"] = [(_emphasis(r), r.id)]
    s = lt.block(lt.salutation)
    out["salutation.punct"] = [(s.text[-1], s.id)]


def _foot(lt: letter_mod.Letter, out: dict[str, list[Seen]]) -> None:
    c = lt.block(lt.closing)
    out["closing.words"] = [(c.text, c.id)]
    out["closing.firm_line"] = [(lt.firm_line is not None, c.id)]
    above = lt.firm_line or lt.closing
    gap = letter_mod.index_of(lt.signer[0]) - letter_mod.index_of(above) - 1
    out["signature.gap_lines"] = [(gap, lt.signer[0])]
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


def measure(doc: Any, lt: letter_mod.Letter) -> dict[str, list[Seen]]:
    """Every style value this letter shows, per field, each with the block it
    was measured on (None for what belongs to the page, not a block)."""
    out: dict[str, list[Seen]] = {"type": [(TYPE, lt.date)]}
    _letterhead(doc, out)
    _margins(doc, out)
    _body(doc, lt, out)
    _head(lt, out)
    _foot(lt, out)
    out["page2.header"] = [(_page2(doc), None)]
    return {k: v for k, v in out.items() if v}


def add(t: Template, seen: dict[str, list[Seen]]) -> None:
    """Add one letter's measures to ``t``: a value not yet seen becomes a variant."""
    t.documents += 1
    for name, obs in seen.items():
        got = t.values.setdefault(name, [])
        for value, _ in obs:
            if not _has(got, value):
                got.append(value)


def core_key(seen: dict[str, list[Seen]]) -> tuple[tuple[str, ...] | None, ...]:
    """The letter's values on ``CORE``: letters sharing it are one layout."""
    return tuple(tuple(sorted({_fmt(v) for v, _ in seen[n]})) if n in seen else None for n in CORE)


__all__ = ["CORE", "FIELDS", "LetterProfile", "LetterTemplate", "add", "core_key", "measure"]
