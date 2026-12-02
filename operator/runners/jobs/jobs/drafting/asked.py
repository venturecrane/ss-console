"""Every number a served set asks has a response, and nothing else does, by code.

WHY (2026-12-02). Form interrogatory responses went out with one checked
interrogatory unanswered: 63 numbers checked on the served form, 62
responses. The review's numbering check (``review.response_findings``) holds
an Operator draft with a gap, but a document SMD files by hand never passes
through it. This is that check as one function any caller can make, on the
lane's own draft or on a hand-filed file:

* the numbers the served set asks: a form set's checked numbers (the form
  reader's, ``served.review_map``); any other set's served numbers (an
  amended or continued set's own ``numbers``, else 1..count);
* the numbers the document answers: a response heading with text under it,
  by its own number or the number of the request restated just above a bare
  "RESPONSE:" heading (``repair_code.answered``: a heading with nothing under
  it answers nothing); on a form, an interrogatory restated with its response
  label after it (``forms.checks.structure``).

``gaps`` gives both differences. A number asked and not answered is wrong
content, never delivered: the lane writes it into the set's audit as a
MISSING_ITEM finding (``rows``), the item repair drafts that one response,
and a gap left after the repairs holds the set with its numbers in the reason
(``repair_budget``). A response to an unasked number is an UNASKED finding,
and a restatement in other words than the served text a NOT_VERBATIM one,
the same way; a form set's rows name the dotted number in their text. What this cannot see: a checked number the
form reader itself missed (then the asked list is short, and only a second
read of the served form finds it).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from ..demand import draft as d
from . import review

FORM = "form_interrogatories"
#: A finding row's claim names its request the way ``compose.row_item`` reads it.
_ROW_LABEL = {"special_interrogatories": "SI", "requests_for_admission": "RFA", "requests_for_production": "RFP"}
#: The verdict a missing response is written under (``compose.EXTRA_VERDICTS``).
MISSING = "MISSING_ITEM"
#: Code's row for a response to a number the served set does not ask.
UNASKED = "UNASKED"
NOT_VERBATIM = "NOT_VERBATIM"


@dataclass(frozen=True)
class Gaps:
    """Asked and not answered; answered and not asked (both in the set's order)."""

    missing: tuple[str, ...]
    unasked: tuple[str, ...]

    def __bool__(self) -> bool:
        return bool(self.missing or self.unasked)


def _key(x: str) -> tuple[int, ...]:
    try:
        return tuple(int(p) for p in x.split("."))
    except ValueError:
        return (10**9,)


def asked(unit: Mapping[str, Any]) -> list[str] | None:
    """The numbers ``unit`` (a ``served.review_map`` entry) asks, in order;
    None when they cannot be known (a form set with no checked numbers, a set
    with no count)."""
    if unit.get("set_type") == FORM:
        got = [str(x) for x in unit.get("checked") or []]
        return got or None
    if unit.get("numbers"):
        return [str(x) for x in unit["numbers"]]
    try:
        n = int(unit.get("count") or 0)
    except (TypeError, ValueError):
        return None
    return [str(i) for i in range(1, n + 1)] if n > 0 else None


def _form_gaps(text: str, unit: Mapping[str, Any], want: list[str]) -> Gaps:
    from .forms import catalog, checks

    cat = catalog.load(unit.get("form") or catalog.DISC_001, unit.get("form_revision") or catalog.CURRENT)
    found = checks.structure(text, want, cat)
    missing = {f.number for f in found if f.code in ("missing", "no_response") and f.number in want}
    unasked = {f.number for f in found if f.code == "unchecked"}
    return Gaps(tuple(sorted(missing, key=_key)), tuple(sorted(unasked, key=_key)))


def gaps(text: str, unit: Mapping[str, Any]) -> Gaps | None:
    """What ``text`` (a response document, notes cut off or not) answers
    against what ``unit`` asks; None when what it asks cannot be known."""
    want = asked(unit)
    kind = unit.get("set_type")
    if want is None or kind not in review._RESPONSE_LABELS:
        return None
    body = text.split("=== ATTORNEY NOTES ===", 1)[0]
    if kind == FORM:
        return _form_gaps(body, unit, want)
    from . import repair_code

    responses = [str(n) for n in repair_code.answered(body, str(kind))]
    got = set(responses)
    return Gaps(
        tuple(x for x in want if x not in got),
        tuple(sorted({x for x in responses if x not in want}, key=_key)),
    )


def problems(text: str, unit: Mapping[str, Any]) -> list[str]:
    """``gaps`` in words a person filing by hand reads before filing (no
    client text: numbers only). Empty when every asked number is answered and
    nothing else; one line saying so when the asked numbers are unknown."""
    g = gaps(text, unit)
    if g is None:
        return ["the numbers this set asks are not known (a form set with no checked numbers): check it by hand"]
    out = [f"no response to asked number {x}" for x in g.missing]
    out += [f"a response to number {x}, which the served set does not ask" for x in g.unasked]
    return out


def _section(doc: str) -> str | None:
    """The heading of the section that holds the responses (the most response headings)."""
    best, most = None, 0
    for head, body in d.sections(doc):
        n = sum(1 for ln in body.splitlines() if review._heading(ln) is not None)
        if n > most:
            best, most = head, n
    return best


def _restated_off(doc: str, unit: Mapping[str, Any]) -> list[int]:
    """The requests ``doc`` restates in words other than the served text."""
    from . import repair_code

    if not repair_code.applies(unit):
        return []
    want = repair_code._requests(unit)
    out = []
    for r in repair_code.scan(doc, str(unit["set_type"])):
        n = r["n"]
        if r["kind"] == "request" and n in want and " ".join(doc[r["start"] : r["end"]].split()) != want[n]:
            out.append(n)
    return sorted(set(out))


def _named(audit_md: str) -> set[str]:
    """Each finding row already in ``audit_md``, as (verdict, request) text."""
    from . import compose

    out = set()
    for body in d.audit_sections(audit_md).values():
        for ln in body.splitlines():
            v = compose.row_verdict(ln)
            if v:
                out.add(f"{v} {compose.row_item(ln)}")
                out.add(f"{v} {ln.split('`')[1] if ln.count('`') >= 2 else ''}")
    return out


def rows(audit_md: str, doc: str, unit: Mapping[str, Any] | None) -> str:
    """``audit_md`` with a code-written finding row, under the responses' own
    section, for each: asked number ``doc`` does not answer (MISSING_ITEM: the
    item repair drafts that one response), response to a number the set does
    not ask (UNASKED), and request restated in other words than the served
    text (NOT_VERBATIM: code checks it, never only the model's audit, which
    may be shown the restatements as context only). No row a row already
    names; wrong content, so whatever is left after the repairs holds."""
    g = gaps(doc, unit) if unit else None
    head = _section(doc)
    if unit is None or head is None:
        return audit_md
    kind = str(unit.get("set_type"))
    label = _ROW_LABEL.get(kind, "FORM" if kind == FORM else "")
    named = _named(audit_md)
    found = [(MISSING, x, f"no response to served No. {x}") for x in (g.missing if g else ())]
    found += [(UNASKED, x, f"a response to No. {x}, which the served set does not ask") for x in (g.unasked if g else ())]
    found += [(NOT_VERBATIM, str(n), f"No. {n} is not restated as served") for n in _restated_off(doc, unit)]
    new = []
    for verdict, x, why in found:
        claim = f"{label} {x}"
        if f"{verdict} {x}" in named or f"{verdict} {claim}" in named:
            continue
        new.append(f"- `{claim}` | {verdict} | {why} (code: asked numbers)")
    if not new:
        return audit_md
    marker = f"## AUDIT: {head}\n"
    block = "\n".join(new) + "\n"
    if marker in audit_md:
        at = audit_md.index(marker) + len(marker)
        return audit_md[:at] + block + audit_md[at:]
    return audit_md.rstrip("\n") + f"\n\n{marker}\n{block}"


__all__ = ["FORM", "MISSING", "NOT_VERBATIM", "UNASKED", "Gaps", "asked", "gaps", "problems", "rows"]
