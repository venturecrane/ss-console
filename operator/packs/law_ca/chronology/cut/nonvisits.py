"""Dated pages that are not care, taken back out of the visits after the cut. $0, no model.

A copy of the old route's ``tasks.medchron.visits.nonvisits``, its rules unchanged.

A bill, an EOB, a court filing or a fax cover prints a date, so the cut keys a section to it and it
becomes a "visit". A visit EVERY page of which is one of these is not a visit:

* billing: ``billing.is_billing``, an itemization of medical services (``kinds.itemization``) or an
  insurance or financial statement (an EOB); its pages go back to the residual marked "billing";
* a non-clinical kind (``NON_CLINICAL``); its pages go back marked "nonrecord".

A page with a care heading or sentence (``kinds.CARE``), a drug or a labelled value is clinical, and one
clinical page keeps the whole visit. A visit sharing a page with another visit stays: a page is never
split between a visit and the residual by this step. Every line still ends in exactly one place
(``cut.check``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from packs.law_ca.chronology.cut import billing, kinds as K, switches as SW

if TYPE_CHECKING:
    from packs.law_ca.chronology.cut.cut import Visit
    from packs.law_ca.chronology.cut.sections import FileCut

BILLING, NONRECORD = "billing", "nonrecord"
NON_CLINICAL = frozenset({
    "Court or legal filing", "Lien or payoff notice", "Records custodian certification",
    "Person search or DMV report", "Property or public record", K.INSURER, K.CLAIM_FORM,
    "Records index", K.INDEX_OF_DIAGNOSES, "Fax cover", "Authorization or release",
})  # fmt: skip


def page_class(text: str, classes: Any, sw: SW.Switches = SW.ALL_ON) -> str | None:
    """BILLING or NONRECORD for a page that is not care, else None (clinical)."""
    if K.CARE.search(text or "") or K.blocks(text):
        return None
    kind = K.kind_of(text, classes, sw.listing_titled_kinds, sw.listing_signature_kinds)
    if kind == K.STATEMENT or billing.is_billing(text) or K.itemization(text):
        return BILLING
    return NONRECORD if kind in NON_CLINICAL else None


def demote(visits: list[Visit], fcs: list[FileCut], classes: Any, sw: SW.Switches = SW.ALL_ON) -> list[Visit]:
    """The visits that stay; each other one's lines go back to its files' residual (the module)."""
    by_file = {fc.file_index: fc for fc in fcs}
    owner: dict[tuple[int, int], str] = {}  # (file index, page) -> the one visit on it, or "" for two
    for v in visits:
        for s in v.members:
            for p in s.pages:
                at = (s.file_index, p)
                owner[at] = v.vid if owner.get(at, v.vid) == v.vid else ""
    keep: list[Visit] = []
    for v in visits:
        marks = _marks(v, by_file, owner, classes, sw)
        if marks is None:
            keep.append(v)
            continue
        for s in v.members:
            fc = by_file[s.file_index]
            fc.residual.extend(s.lines)
            fc.residual.sort(key=lambda ln: (ln[0], ln[1]))
            fc.sections = [x for x in fc.sections if x is not s]
        for (fi, p), why in marks.items():
            by_file[fi].residual_pages[p] = why
    return keep


def _marks(
    v: Visit, by_file: dict[int, FileCut], owner: dict[tuple[int, int], str], classes: Any, sw: SW.Switches
) -> dict[Any, str] | None:
    """(file index, page) -> its residual mark when every page of `v` is not care, else None."""
    pages: dict[tuple[int, int], list[tuple[int, str]]] = {}
    for s in v.members:
        for p, i, t in s.lines:
            pages.setdefault((s.file_index, p), []).append((i, t))
    out: dict[Any, str] = {}
    for (fi, p), lines in pages.items():
        if owner.get((fi, p)) != v.vid:
            return None
        lines = lines + [(i, t) for q, i, t in by_file[fi].residual if q == p]
        why = page_class("\n".join(t for _, t in sorted(lines)), classes, sw)
        if why is None:
            return None
        out[(fi, p)] = why
    return out or None
