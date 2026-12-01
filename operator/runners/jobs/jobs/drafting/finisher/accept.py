"""The gate: proposed edit rows applied to the filed Word file and proven, or
refused with named reasons. Code decides; the model only proposed.

``accept`` refuses, each by name (``edits.Reason.code``):

* the row's shape (``edit_malformed``) or place (``region_unknown``,
  ``old_not_found``, ``old_not_unique``, ``old_outside_region``,
  ``edits_overlap``): ``edits.locate``;
* a fact the new words bring in (a date, dollar figure, number, name or quoted
  string, read by ``newfacts``, the reader the repair guard already trusts) that
  the block does not already state, when the row cites no source
  (``unsourced_fact``), cites a file not supplied (``source_file_unknown``), a
  quote too short to place (``source_quote_short``) or not word for word in
  that file (``source_quote_not_in_file``, normalised as ``grounding`` does), or
  a quote that does not carry the fact (``fact_not_in_quote``);
* any change beyond the text of the runs the rows edit (``outside_edit``): the
  edit is made in the filed runs themselves (the first run of ``old`` takes the
  new words, so they wear its formatting; the runs after it give up theirs; no
  run is added or removed) and ``firmbase.xmlproof`` holds every element and
  every other part of the package to exactly those ``w:t`` leaves;
* a saved file that does not read back as the base with the rows' words
  replaced (``text_mismatch``).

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

from .. import newfacts
from ..grounding import MIN_QUOTE, _norm
from ..revise import inplace, xmlproof
from . import edits as ed_mod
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


def _in(small: str, big: str) -> bool:
    return f" {_norm(small)} " in f" {_norm(big)} "


def _with(spot: Spot, new: str) -> str:
    t = spot.para.text
    return t[: spot.start] + new + t[spot.end :]


def check_facts(
    edits: list[Edit], spots: list[Spot], paras: list[ed_mod.Para], sources: Mapping[str, str]
) -> tuple[list[Reason], list[dict[str, Any]]]:
    """(refusals, the sourced facts) for each row's new facts against its block."""
    why: list[Reason] = []
    sourced: list[dict[str, Any]] = []
    for s in spots:
        e = edits[s.edit]
        region = newfacts.known(ed_mod.block_text(paras, s.para.block))
        text = _with(s, e.new)
        new = newfacts.new_facts(text, region)
        if not new:
            continue
        said = ", ".join(f"{k} {raw!r}" for k, raw in new)[:300]
        src = e.source
        if src is None:
            why.append(Reason("unsourced_fact", s.edit, f"new facts with no source: {said}"))
            continue
        if src.file not in sources:
            why.append(Reason("source_file_unknown", s.edit, f"no source file {src.file[:80]!r}"))
            continue
        if len(_norm(src.quote)) < MIN_QUOTE:
            why.append(Reason("source_quote_short", s.edit, "the quote is too short to place in its file"))
            continue
        if not _in(src.quote, sources[src.file]):
            why.append(Reason("source_quote_not_in_file", s.edit, f"the quote is not in {src.file[:80]!r}"))
            continue
        left = newfacts.new_facts(text, region.plus(src.quote))
        if left:
            why.append(Reason("fact_not_in_quote", s.edit, ", ".join(f"{k} {raw!r}" for k, raw in left)[:300]))
            continue
        sourced.append({"edit": s.edit, "facts": [raw for _k, raw in new], "file": src.file, "page": src.page})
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


def _expected(paras: list[ed_mod.Para], edits: list[Edit], spots: list[Spot]) -> list[str]:
    out = []
    for x in paras:
        t = x.text
        for s in sorted((s for s in spots if s.para is x), key=lambda s: -s.start):
            t = t[: s.start] + edits[s.edit].new + t[s.end :]
        out.append(t)
    return out


def _open(base: bytes, edits: list[Any]) -> tuple[Any, list[Edit], list[ed_mod.Para], list[Spot], list[Reason]]:
    import docx

    try:
        rows = edits if edits and all(isinstance(e, Edit) for e in edits) else ed_mod.parse(edits)
    except ed_mod.Malformed as exc:
        return None, [], [], [], exc.reasons
    doc = docx.Document(io.BytesIO(base))
    tops, paras = ed_mod.paragraphs(doc)
    spots, why = ed_mod.locate(rows, tops, paras)
    return doc, rows, paras, spots, why


def prove_rows(
    base_docx_bytes: bytes, edits: list[Any], *, after_apply: Callable[[Any], None] | None = None
) -> Accepted | Refused:
    """The rows placed, applied and proven, facts aside: ``accept``'s mechanics,
    and what the replay runs on a hand revision whose new facts cite nothing.
    ``after_apply`` is the replay's seam only: it changes the open document
    after the rows, to prove the proof refuses an edit made outside them."""
    doc, rows, paras, spots, why = _open(base_docx_bytes, edits)
    if why:
        return Refused(why)
    return _made(doc, base_docx_bytes, rows, paras, spots, after_apply)


def _made(
    doc: Any,
    base: bytes,
    rows: list[Edit],
    paras: list[ed_mod.Para],
    spots: list[Spot],
    after_apply: Callable[[Any], None] | None,
) -> Accepted | Refused:
    import docx

    want = _expected(paras, rows, spots)
    ed = inplace.Edit(doc)
    before = inplace.snapshot(ed)
    changed = apply_rows(ed, rows, spots)
    if after_apply is not None:
        after_apply(doc)
    buf = io.BytesIO()
    doc.save(buf)
    out = buf.getvalue()
    diffs = xmlproof.prove_body(ed, before, base, out)
    diffs += [f"{n} changed" for n in xmlproof.parts_differ(base, out)]
    if diffs:
        return Refused([Reason("outside_edit", None, d[:300]) for d in diffs])
    _t, got = ed_mod.paragraphs(docx.Document(io.BytesIO(out)))
    if [x.text for x in got] != want:
        return Refused([Reason("text_mismatch", None, "the saved file does not read as the rows applied")])
    touched = sorted({s.para.block for s in spots})
    return Accepted(
        out,
        {
            "edits": len(rows),
            "touched_blocks": [f"block:{b + 1}" for b in touched],
            "touched_regions": sorted({rows[s.edit].region for s in spots}),
            "changed_text_leaves": len(changed),
        },
    )


def accept(
    base_docx_bytes: bytes, request_text: str, edits: list[Any], sources: Mapping[str, str]
) -> Accepted | Refused:
    """The rows applied and proven with every new fact sourced, or refused."""
    doc, rows, paras, spots, why = _open(base_docx_bytes, edits)
    if why or doc is None:
        return Refused(why)
    fact_why, sourced = check_facts(rows, spots, paras, sources)
    if fact_why:
        return Refused(fact_why)
    got = _made(doc, base_docx_bytes, rows, paras, spots, None)
    if isinstance(got, Accepted):
        got.report.update(sourced_facts=sourced, request_chars=len(request_text))
    return got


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
