"""The gate: proposed edit rows applied to the filed Word file and proven, or
refused with named reasons. Code decides; the model only proposed.

``accept`` refuses, each by name (``edits.Reason.code``):

* the row's shape (``edit_malformed``) or place (``region_unknown``,
  ``old_not_found``, ``old_not_unique``, ``old_outside_region``,
  ``edits_overlap``): ``edits.locate``; an insert's or a delete's
  (``delete_text_mismatch``, ``block_holds_section``,
  ``template_not_paragraph``): ``structure.locate``;
* an ask of the request no row serves and no ``{"ask": N, "none": ...}``
  declares (``ask_uncovered``), an ask number the request does not have
  (``ask_unknown``), an ask both edited and declared or declared twice
  (``ask_conflict``), a row naming no ask (``ask_missing``), a request of more
  asks than are finished (``asks_too_many``), no row serving an undeclared ask
  (``nothing_to_file``), or a declaration on a job with no attorney notes to
  show it (``none_without_notes``): ``asks.py``;
* a delete of a table, the caption or the signature block
  (``delete_protected``), or of a block stating a fact its ask does not ask to
  remove (``delete_states_facts``): ``structure.protect``;
* a new date, figure or number not in the request's own lines, or a new name
  or quotation found nowhere in the base document, the request or a source
  file, when the row cites no source
  (``unsourced_fact``), cites a file not supplied (``source_file_unknown``), a
  quote too short to place (``source_quote_short``) or not word for word in
  that file (``source_quote_not_in_file``), or a quote that does not carry the
  fact (``fact_not_in_quote``): ``facts.py``;
* any change beyond the text of the runs the rows edit (``outside_edit``): the
  edit is made in the filed runs themselves (the first run of ``old`` takes the
  new words, so they wear its formatting; the runs after it give up theirs; no
  run is added or removed) and ``firmbase.xmlproof`` holds every element and
  every other part of the package to exactly those ``w:t`` leaves;
* a saved file that does not read back as the base with the rows' words
  replaced, the inserted paragraphs in and the deleted blocks out
  (``text_mismatch``).

Which blocks a request may touch is the model's choice and is not judged here:
the report lists every block touched, for whoever reads it.

``newest`` / ``still_newest`` pick the base among a file's versions and
re-check it at filing time; pure functions over version dicts.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from ..revise import inplace, xmlproof
from . import asks as asks_mod, edits as ed_mod, facts, structure
from .edits import Edit, Reason, Spot

_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


@dataclass
class Accepted:
    docx_bytes: bytes = field(repr=False)
    report: dict[str, Any] = field(default_factory=dict)


@dataclass
class Refused:
    reasons: list[Reason]

    @property
    def codes(self) -> list[str]:
        return sorted({r.code for r in self.reasons})


def _with(spot: Spot, new: str) -> str:
    t = spot.para.text
    return t[: spot.start] + new + t[spot.end :]


def check_facts(
    edits: list[Edit],
    spots: list[Spot],
    paras: list[ed_mod.Para],
    sources: Mapping[str, str],
    *,
    places: list[structure.Place] = (),  # type: ignore[assignment]
    request_text: str = "",
) -> tuple[list[Reason], list[dict[str, Any]]]:
    """(refusals, the sourced facts with where each was found) for each row's
    new facts against its block (``facts.py``)."""
    why: list[Reason] = []
    sourced: list[dict[str, Any]] = []
    corpus = facts.Corpus("\n".join(x.text for x in paras), request_text, sources)
    todo = [(s.edit, _with(s, edits[s.edit].new), s.para.block) for s in spots]
    todo += [(p.edit, edits[p.edit].new, p.block) for p in places if p.op == "insert"]
    for i, text, block in sorted(todo, key=lambda t: t[0]):
        bad, got = facts.check(i, edits[i], text, ed_mod.block_text(paras, block), corpus, sources)
        why += bad
        if got is not None:
            sourced.append(got)
    return why, sourced


def _path(t: Any, top: Any) -> str:
    """``t``'s leaf path under its top-level element, as ``xmlproof`` names it."""
    parts = []
    el = t
    while el is not top:
        up = el.getparent()
        tag = el.tag.rsplit("}", 1)[-1]
        n = [c for c in up if isinstance(c.tag, str) and c.tag == el.tag].index(el)
        parts.append(f"{tag}[{n}]")
        el = up
    return top.tag.rsplit("}", 1)[-1] + "/" + "/".join(reversed(parts))


def _apply_one(s: Spot, new: str) -> list[Any]:
    """``new`` in place of ``old`` in the filed runs; the ``w:t`` changed."""
    covered: list[Any] = []
    for el, _k in s.para.chars[s.start : s.end]:  # type: ignore[misc] - old holds no tab or break
        if not covered or covered[-1] is not el:
            covered.append(el)
    first, off0 = s.para.chars[s.start]  # type: ignore[misc]
    last, offl = s.para.chars[s.end - 1]  # type: ignore[misc]
    if first is last:
        first.text = (first.text or "")[:off0] + new + (first.text or "")[offl + 1 :]
    else:
        first.text = (first.text or "")[:off0] + new
        for mid in covered[1:-1]:
            mid.text = ""
        last.text = (last.text or "")[offl + 1 :]
    for el in covered:
        el.set(_XML_SPACE, "preserve")
    return covered


def apply_rows(ed: inplace.Edit, edits: list[Edit], spots: list[Spot]) -> list[Any]:
    """Every row made, latest first within a paragraph so earlier offsets hold;
    each changed ``w:t`` marked as the one leaf its block may change."""
    changed: list[Any] = []
    paths: dict[Any, str] = {}
    for s in spots:
        for el, _k in s.para.chars[s.start : s.end]:  # type: ignore[misc]
            paths.setdefault(el, _path(el, ed.top(el)))
    for s in sorted(spots, key=lambda x: (id(x.para.p), -x.start)):
        changed += _apply_one(s, edits[s.edit].new)
    for el in dict.fromkeys(changed):
        ed.mark(el, re.compile("^" + re.escape(paths[el]) + "@$"))
    return list(dict.fromkeys(changed))


def _expected(
    paras: list[ed_mod.Para],
    edits: list[Edit],
    spots: list[Spot],
    places: list[structure.Place] = (),  # type: ignore[assignment]
) -> list[str]:
    return structure.expected(paras, edits, spots, list(places))


@dataclass
class _Opened:
    doc: Any
    rows: list[Edit]
    tops: list[Any]
    paras: list[ed_mod.Para]
    spots: list[Spot]
    places: list[structure.Place]


def _open(base: bytes, edits: list[Any]) -> tuple[_Opened | None, list[Reason]]:
    import docx

    try:
        rows = edits if edits and all(isinstance(e, Edit) for e in edits) else ed_mod.parse(edits)
    except ed_mod.Malformed as exc:
        return None, exc.reasons
    doc = docx.Document(io.BytesIO(base))
    tops, paras = ed_mod.paragraphs(doc)
    spots, why = ed_mod.locate(rows, tops, paras)
    places, more = structure.locate(rows, tops, paras, spots)
    return _Opened(doc, rows, tops, paras, spots, places), why + more


def prove_rows(
    base_docx_bytes: bytes, edits: list[Any], *, after_apply: Callable[[Any], None] | None = None
) -> Accepted | Refused:
    """The rows placed, applied and proven, facts and asks aside: ``accept``'s
    mechanics, and what the replay runs on a hand revision whose new facts cite
    nothing. ``after_apply`` is the replay's seam only: it changes the open
    document after the rows, to prove the proof refuses an edit made outside them."""
    got, why = _open(base_docx_bytes, edits)
    if why or got is None:
        return Refused(why)
    return _made(got, base_docx_bytes, after_apply)


def _made(o: _Opened, base: bytes, after_apply: Callable[[Any], None] | None) -> Accepted | Refused:
    import docx

    want = _expected(o.paras, o.rows, o.spots, o.places)
    ed = inplace.Edit(o.doc)
    before = inplace.snapshot(ed)
    changed = apply_rows(ed, o.rows, o.spots)
    structure.apply(ed, o.rows, o.places, o.tops)
    if after_apply is not None:
        after_apply(o.doc)
    buf = io.BytesIO()
    o.doc.save(buf)
    out = buf.getvalue()
    diffs = xmlproof.prove_body(ed, before, base, out)
    diffs += [f"{n} changed" for n in xmlproof.parts_differ(base, out)]
    if diffs:
        return Refused([Reason("outside_edit", None, d[:300]) for d in diffs])
    _t, got = ed_mod.paragraphs(docx.Document(io.BytesIO(out)))
    if [x.text for x in got] != want:
        return Refused([Reason("text_mismatch", None, "the saved file does not read as the rows applied")])
    touched = sorted({s.para.block for s in o.spots} | {p.block for p in o.places})
    return Accepted(
        out,
        {
            "edits": len(o.rows),
            "inserted": sum(1 for p in o.places if p.op == "insert"),
            "deleted": sum(1 for p in o.places if p.op == "delete"),
            "touched_blocks": [f"block:{b + 1}" for b in touched],
            "touched_regions": sorted({o.rows[s.edit].region for s in o.spots}),
            "changed_text_leaves": len(changed),
        },
    )


def accept(
    base_docx_bytes: bytes,
    request_text: str,
    edits: list[Any],
    sources: Mapping[str, str],
    *,
    coverage: bool = True,
    notes_file: bool = True,
) -> Accepted | Refused:
    """The rows applied and proven, every new fact found or sourced, no
    protected or fact-bearing block deleted unasked (``structure.protect``),
    and (with ``coverage``) every ask of the request answered by a row naming
    it or a declaration (``asks.py``); or refused. A declaration needs an
    attorney-notes file to show it (``notes_file``): without one it is refused
    (``none_without_notes``). ``coverage=False`` is the replay's: a hand
    revision's derived rows name no ask."""
    rows, declared, why = asks_mod.take_declarations(edits)
    asked = asks_mod.split(request_text) if coverage else []
    if declared and not notes_file:
        why.append(Reason("none_without_notes", None, "this job files no attorney notes, so no ask may be declared"))
    if coverage and not why and isinstance(rows, list) and not rows and declared:
        return Refused([Reason("nothing_to_file", None, "every ask is declared as needing no change")])
    got, more = _open(base_docx_bytes, rows)
    why += more
    if got is not None and coverage:
        why += asks_mod.coverage(asked, [e.ask for e in got.rows], declared)
    if got is not None:
        why += structure.protect(got.rows, got.places, got.tops, got.paras, asked)
    if why or got is None:
        return Refused(why)
    own = asks_mod.own_text(request_text)
    fact_why, sourced = check_facts(got.rows, got.spots, got.paras, sources, places=got.places, request_text=own)
    if fact_why:
        return Refused(fact_why)
    out = _made(got, base_docx_bytes, None)
    if isinstance(out, Accepted):
        served = {e.ask for e in got.rows if e.ask is not None}
        out.report.update(
            sourced_facts=sourced,
            request_chars=len(request_text),
            deleted_first_words=structure.first_words(got.places, got.paras),
            asks=[
                {"i": k, "text": t, "edited": k in served, "none": next((d.why for d in declared if d.ask == k), None)}
                for k, t in enumerate(asked, start=1)
            ],
        )
    return out


# ---- the base version ---------------------------------------------------------------------
_TIME_KEYS = ("lastUpdated", "dateModified", "modified", "saved_at")


def _when(v: Mapping[str, Any]) -> datetime:
    raw = next((str(v[k]) for k in _TIME_KEYS if v.get(k)), "")
    if not raw:
        raise ValueError("a version with no modified time")
    t = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def newest(versions: list[Mapping[str, Any]]) -> Mapping[str, Any]:
    """The newest version by modified time; each must carry a sha256. Two
    different files saved at the newest time is no answer (ValueError)."""
    if not versions:
        raise ValueError("no versions")
    for v in versions:
        if not v.get("sha256"):
            raise ValueError("a version with no sha256")
    top = max(_when(v) for v in versions)
    best = [v for v in versions if _when(v) == top]
    if len({str(v["sha256"]) for v in best}) > 1:
        raise ValueError("two different files share the newest modified time")
    return best[0]


def still_newest(base_sha: str, versions: list[Mapping[str, Any]]) -> bool:
    """At filing: the base the rows were applied to is still the newest version."""
    return str(newest(versions)["sha256"]) == base_sha


__all__ = ["Accepted", "Refused", "accept", "apply_rows", "check_facts", "newest", "prove_rows", "still_newest"]
