"""The gate: proposed edit rows applied to the filed Word file and proven, or
refused with named reasons. Code decides; the model only proposed.

``accept`` refuses, each by name (``edits.Reason.code``):

* a base the firm left unfinished, before any row is read
  (``tracked_changes``, ``unfilled_placeholder``): ``paper.read.unfinished``;
* the row's shape (``edit_malformed``) or place (``region_unknown``,
  ``old_not_found``, ``old_not_unique``, ``old_outside_region``,
  ``edits_overlap``): ``edits.locate``; an insert's or a delete's
  (``delete_text_mismatch``, ``template_not_paragraph``): ``structure.locate``;
* the submitted asks (``asks_missing``, ``asks_malformed``,
  ``asks_too_many``), a quote not in the email's own lines
  (``ask_not_in_email``) or occurring there more than once
  (``ask_ambiguous``), an ask no row serves and no ``{"ask": N, "none":
  ...}`` declares (``ask_uncovered``), a row or declaration naming no
  submitted ask (``ask_missing``, ``ask_unknown``), an ask both edited and
  declared or declared twice (``ask_conflict``), no row serving an undeclared
  ask (``nothing_to_file``), or a declaration on a job with no attorney notes
  to show it (``none_without_notes``): ``asks.py``;
* a delete of a table, of a paragraph ending a section, or of a block in a
  region a reader returns (caption, signature block, title, declaration,
  verification, service, index), an insert inside one, or a replace row
  there that empties its block or takes out a name it states
  (``delete_protected``): ``structure.protect``;
* a new date, figure, number (in digits or words), request number (one
  continuing the set's numbering is found), mixed-case name inside a sentence
  or quotation found nowhere in the base
  document, the request's own text or a source file, when the row cites no
  source (``unsourced_fact``), cites a file not supplied
  (``source_file_unknown``), a quote too short to place
  (``source_quote_short``) or not word for word in that file
  (``source_quote_not_in_file``), or a quote that does not carry the fact
  (``fact_not_in_quote``): ``facts.py``; a typed list label continuing its
  neighbours' sequence is not a fact;
* any change beyond the text of the runs the rows edit (``outside_edit``): the
  edit is made in the filed runs themselves (the first run of ``old`` takes the
  new words, so they wear its formatting; the runs after it give up theirs; no
  run is added or removed) and ``firmbase.xmlproof`` holds every element and
  every other part of the package to exactly those ``w:t`` leaves;
* a saved file that does not read back as the base with the rows' words
  replaced, the inserted paragraphs in and the deleted blocks out
  (``text_mismatch``).

What code cannot judge it makes visible: the report's ``lines`` (each own
line of the email and what answered it), ``values`` (every changed value, old
to new, and where else it appears) and ``reader`` (the input of the hold-only
model check, ``reader.py``, which can only refuse).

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
from typing import Any, Callable, Iterable, Mapping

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


def _near(paras: list[ed_mod.Para], k: int, edits: list[Edit], spots: list[Spot]) -> list[str]:
    """The nearest worded paragraphs before and after ``paras[k]``, as filed and as edited."""
    out: list[str] = []
    for rng in (range(k - 1, -1, -1), range(k + 1, len(paras))):
        j = next((j for j in rng if paras[j].text.strip()), None)
        if j is not None:
            out += [paras[j].text, structure.after_text(paras[j], edits, spots)]
    return out


def _labelled(
    edits: list[Edit], spots: list[Spot], paras: list[ed_mod.Para], places: list[structure.Place]
) -> list[tuple[int, str, int]]:
    """(row, the text its block's paragraph will read with a list label that
    continues its neighbours' sequence cut, block) per replace and insert row."""
    at = {id(x): k for k, x in enumerate(paras)}
    out = []
    for s in spots:
        near = _near(paras, at[id(s.para)], edits, spots)
        out.append((s.edit, facts.strip_label(_with(s, edits[s.edit].new), near), s.para.block))
    for p in places:
        if p.op != "insert":
            continue
        last = max((k for k, x in enumerate(paras) if x.block == p.block), default=None)
        near = [] if last is None else [paras[last].text, *_near(paras, last, edits, spots)]
        near += [edits[q.edit].new for q in places if q.op == "insert" and q.block == p.block and q.edit != p.edit]
        out.append((p.edit, facts.strip_label(edits[p.edit].new, near), p.block))
    return sorted(out, key=lambda t: t[0])


def check_facts(
    edits: list[Edit],
    spots: list[Spot],
    paras: list[ed_mod.Para],
    sources: Mapping[str, str],
    *,
    places: list[structure.Place] = (),  # type: ignore[assignment]
    request_text: str = "",
    dates: Iterable[Any] = (),
) -> tuple[list[Reason], list[dict[str, Any]]]:
    """(refusals, the sourced facts with where each was found) for each row's
    new facts against its block (``facts.py``), list labels not read as facts."""
    why: list[Reason] = []
    sourced: list[dict[str, Any]] = []
    document = "\n".join(x.text for x in paras)
    corpus = facts.Corpus(document, request_text, sources, dates=dates)
    rows = _labelled(edits, spots, paras, list(places))
    facts.continue_sets(corpus, document, [(text, ed_mod.block_text(paras, block)) for _i, text, block in rows])
    for i, text, block in rows:
        bad, got = facts.check(i, edits[i], text, ed_mod.block_text(paras, block), corpus, sources)
        why += bad
        if got is not None:
            got["block"] = block + 1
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
            **structure.first_words(o.places, o.paras, o.rows),
            "touched_blocks": [f"block:{b + 1}" for b in touched],
            "touched_regions": sorted({o.rows[s.edit].region for s in o.spots}),
            "changed_text_leaves": len(changed),
        },
    )


def _block_after(o: _Opened, b: int) -> str:
    """Block ``b``'s text with every replace row on it made."""
    return "\n".join(structure.after_text(x, o.rows, o.spots) for x in o.paras if x.block == b)


def _unlabelled(o: _Opened, b: int, text: str) -> str:
    near: list[str] = []
    for n in (b - 1, b + 1):
        if 0 <= n < len(o.tops):
            near += [ed_mod.block_text(o.paras, n), _block_after(o, n)]
    return facts.strip_label(text, near)


def _values(o: _Opened, own: str) -> list[dict[str, Any]]:
    """The values each changed and inserted block lost or gained (``facts.changed_values``)."""
    blocks = [ed_mod.block_text(o.paras, b) for b in range(len(o.tops))]
    quotes: dict[int, list[tuple[str, str]]] = {}
    changes: list[dict[str, Any]] = []
    for b in sorted({s.para.block for s in o.spots}):
        changes.append(
            {"block": b, "before": _unlabelled(o, b, blocks[b]), "after": _unlabelled(o, b, _block_after(o, b))}
        )
    for s in o.spots:
        src = o.rows[s.edit].source
        if src is not None:
            quotes.setdefault(s.para.block, []).append((src.file, src.quote))
    for p in sorted((p for p in o.places if p.op == "insert"), key=lambda p: p.edit):
        e = o.rows[p.edit]
        after = facts.strip_label(e.new, [blocks[p.block], _block_after(o, p.block)])
        changes.append({"block": p.block, "before": "", "after": after, "inserted": True})
        if e.source is not None:
            quotes.setdefault(p.block, []).append((e.source.file, e.source.quote))
    gone = [p.block for p in o.places if p.op == "delete"]
    return facts.changed_values(changes, blocks, own, quotes, deleted=gone)


def _reader_input(
    o: _Opened, asked: list[asks_mod.Ask], declared: list[asks_mod.NoChange], residue: list[dict[str, Any]]
) -> dict[str, Any]:
    """What the hold-only reader reads (``reader.py``): per ask its quote and
    the before and after of every block its rows touched; the residue."""
    why = {d.ask: d.why for d in declared}
    out = []
    for a in asked:
        blocks: list[dict[str, Any]] = []
        for s in sorted((s for s in o.spots if o.rows[s.edit].ask == a.i), key=lambda s: s.para.block):
            b = s.para.block
            if not any(x.get("block") == b + 1 for x in blocks):
                blocks.append({"block": b + 1, "before": ed_mod.block_text(o.paras, b), "after": _block_after(o, b)})
        for p in sorted((p for p in o.places if o.rows[p.edit].ask == a.i), key=lambda p: p.edit):
            if p.op == "insert":
                blocks.append({"after_block": p.block + 1, "before": "", "after": o.rows[p.edit].new})
            else:
                blocks.append({"block": p.block + 1, "before": ed_mod.block_text(o.paras, p.block), "after": ""})
        out.append({"i": a.i, "quote": a.quote, "blocks": blocks, "none": why.get(a.i)})
    return {"asks": out, "residue": residue}


def _report(
    o: _Opened, asked: list[asks_mod.Ask], declared: list[asks_mod.NoChange], own: list[str], found: structure.Regions
) -> dict[str, Any]:
    by_ask: dict[int, list[int]] = {}
    for i, b in [(s.edit, s.para.block) for s in o.spots] + [(p.edit, p.block) for p in o.places]:
        a = o.rows[i].ask
        if a is not None:
            by_ask.setdefault(a, []).append(b + 1)
    why = {d.ask: d.why for d in declared}
    residue = asks_mod.residue(own, asked) if asked else []
    return {
        "lines": asks_mod.lines(own, asked, by_ask, declared) if asked else [],
        "values": _values(o, "\n".join(own)),
        "asks": [{"i": a.i, "text": a.quote, "edited": a.i in by_ask, "none": why.get(a.i)} for a in asked],
        "residue": residue,
        "reader": _reader_input(o, asked, declared, residue),
        "regions": found.report(),
        "regions_unread": found.failed,
    }


def _with_possible(values: list[dict[str, Any]], maybe: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``values`` with each possible name (``facts.POSSIBLE``) found nowhere
    shown as one: a name row of the same block and word relabelled, else a
    row added."""
    want = {(m["block"], m["word"].lower()) for m in maybe}
    out = []
    for v in values:
        key = (v.get("block"), str(v.get("new") or "").lower())
        out.append({**v, "kind": facts.POSSIBLE} if v.get("kind") == "name" and key in want else v)
    shown = {(v.get("block"), str(v.get("new") or "").lower()) for v in out if v.get("kind") == facts.POSSIBLE}
    for m in maybe:
        if (m["block"], m["word"].lower()) not in shown:
            out.append(
                {"block": m["block"], "kind": facts.POSSIBLE, "old": "", "new": m["word"], "also": [], "old_also": []}
                | {"from_email": False, "quoted_from": None}
            )
            shown.add((m["block"], m["word"].lower()))
    return out


def _unfinished(base: bytes) -> Reason | None:
    """A base the firm left unfinished (``paper.read.unfinished``): a tracked
    change not yet accepted or rejected, or a template field never filled in.
    Refused by name before any row is read: a revision on it would accept or
    reject the firm's change silently, or carry the empty field."""
    import docx

    from ..paper import blocks as pblocks, read as pread

    got = pread.unfinished(pblocks.from_document(docx.Document(io.BytesIO(base))))
    if got is None:
        return None
    return Reason(got.why.split(":", 1)[0], None, got.why.split(": ", 1)[-1])


def _take(edits: Any, asks: Any) -> tuple[Any, Any]:
    """(rows, asks) from ``edits``: a row list, or the tool's whole answer
    ``{"asks": [...], "rows": [...]}``; ``asks`` given wins."""
    if isinstance(edits, dict) and edits and set(edits) <= {"asks", "rows"}:
        return edits.get("rows"), (edits.get("asks") if asks is None else asks)
    return edits, asks


def accept(
    base_docx_bytes: bytes,
    request_text: str,
    edits: Any,
    sources: Mapping[str, str],
    *,
    asks: Any = None,
    coverage: bool = True,
    notes_file: bool = True,
    dates: Iterable[Any] = (),
) -> Accepted | Refused:
    """The rows applied and proven, every new fact found or sourced, nothing
    deleted or inserted inside a protected region (``structure.protect``), and
    (with ``coverage``) every submitted ask quoted from the email's own lines
    and answered by a row naming it or a declaration (``asks.py``); or refused.

    ``asks`` is ``[{"i": N, "quote": "..."}]``, or rides in ``edits`` as
    ``{"asks": [...], "rows": [...]}``; with ``coverage`` and none it is
    ``asks_missing``. A declaration needs an attorney-notes file to show it
    (``notes_file``): without one it is ``none_without_notes``.
    ``dates`` are the request's own days (the email's, the filing's), which
    a revision note may state though the email's text does not.
    ``coverage=False`` is the replay's: a hand revision's derived rows name no
    ask. The report carries ``lines``, ``values``, ``inserted``, ``deleted``
    and ``reader`` (what ``reader.check`` reads)."""
    stop = _unfinished(base_docx_bytes)
    if stop is not None:
        return Refused([stop])
    edits, asks = _take(edits, asks)
    rows, declared, why = asks_mod.take_declarations(edits)
    asked: list[asks_mod.Ask] = []
    if coverage and asks is None:
        why.append(Reason("asks_missing", None, 'submit the asks: [{"i": N, "quote": "<the email\'s words>"}]'))
    elif coverage:
        asked, bad = asks_mod.take_asks(asks)
        why += bad
    if declared and not notes_file:
        why.append(Reason("none_without_notes", None, "this job files no attorney notes, so no ask may be declared"))
    if coverage and not why and isinstance(rows, list) and not rows and declared:
        return Refused([Reason("nothing_to_file", None, "every ask is declared as needing no change")])
    got, more = _open(base_docx_bytes, rows)
    why += more
    own = asks_mod.own_lines(request_text)
    if got is not None and asked:
        why += asks_mod.coverage(asked, "\n".join(own), [e.ask for e in got.rows], declared)
    found = structure.Regions()
    if got is not None:
        found = structure.regions(got.doc, got.tops)
        why += structure.protect(got.places, got.tops, found, spots=got.spots, edits=got.rows, paras=got.paras)
    if why or got is None:
        return Refused(why)
    own_text = "\n".join(own)
    fact_why, sourced = check_facts(
        got.rows, got.spots, got.paras, sources, places=got.places, request_text=own_text, dates=dates
    )
    if fact_why:
        return Refused(fact_why)
    report = _report(got, asked, declared, own, found)  # read from the base, before the rows are made
    out = _made(got, base_docx_bytes, None)
    if isinstance(out, Accepted):
        maybe = facts.possible_names(sourced)
        report["values"] = _with_possible(report["values"], maybe)
        report["possible_names"] = maybe
        report["reader"]["possible_names"] = maybe
        out.report.update(
            report,
            sourced_facts=sourced,
            quotes=facts.spliced(sourced),
            request_chars=len(request_text),
            deleted_first_words=[d["first_words"] for d in out.report["deleted"]],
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
