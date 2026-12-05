"""The $0 replay of the finisher's gate against a revision a person made by hand.

    python -m jobs.drafting.finisher.replay --prior p.docx --final f.docx --request r.txt [--sources dir]
    python -m jobs.drafting.finisher.replay --prior p.docx --final f.docx --wrong w.docx --request r.txt \
        --asks asks.json

Default mode: edit rows are derived from the prior -> final difference (a
replace row per changed paragraph, the smallest run of words that differs,
widened until it occurs once in the prior; a delete row per removed block and
an insert row per added paragraph), then

* the rows go through the gate's mechanics (``prove_rows``): expected accepted,
  and the result's paragraph texts equal to the final's; what rows cannot say
  is listed and counted by kind (``not_expressible_by_kind``);
* the rows go through the whole gate (``accept``, no asks) with ``--sources``:
  each new fact found NOWHERE (base, request, sources) is reported, counted
  with typed list labels read as facts and with them excluded
  (``nowhere_facts``); a delete or insert refused as protected is counted
  (``protected_refusals``: a hand final's, so the target is 0);
* the protected regions the readers find (``regions``; ``regions_read: false``
  when none reads), and a seeded delete of the caption's and the signature
  block's first block, each refused ``delete_protected`` where a reader found it;
* the request's own lines taken one per ask: the asks and the residue must
  reassemble the own text (``asks``);
* five seeded WRONG variants, each refused for its reason (an ``old`` not in
  the base, an ``old`` that occurs twice, new facts found nowhere with no
  source, the same with a quote its file does not hold, a neighbouring
  paragraph changed), and a TRANSPOSITION (a value from another block moved
  into a row) that must be ACCEPTED and shown in the report's ``values``: code
  cannot tell it from a good revision; the hold-only reader reads it.

``--wrong``: a REHEARSAL that can fail (:func:`rehearsal`, the one function
that sets the exit code). ``--asks`` is the hand answer key: the email's
changes in the revise lane's reading shape (``{"items": [...]}``, as
``revise/instructions.py``'s model answers), checked by the lane's own
``instructions.check`` and made the asks as at pull time (``asks.answered``). Rows are
derived prior -> final and prior -> wrong and go through the gate
(``accept``, no asks) and the lane's checks (``lane.rehearse``):

* the CONTROL, the correct final, must pass the gate AND the lane, else
  ``control_failed``, exit 1;
* the wrong round must be refused by the gate or the lane (refused or held),
  else ``accepted``, exit 1;
* for each response the key's asks name, the control is run again, the key
  whole, with that response put back as the prior had it: it must be refused
  ``ask_partly_done``, else ``revert_not_refused``, exit 1 (the check that
  every named response changed is shown able to fail on this case);
* a case whose verdict needs the paid rules reader (``rule_unchecked``) is
  "not rehearsable": exit 2, never a pass. The control is judged first, so a
  failed control is always exit 1.

The key is a hand answer key: the rehearsal never calls the lane's reading
model, so it proves code's checks on the changes a person read, not the
model's reading of them.

No model, no network, nothing written: a JSON report on stdout. Default mode
exits 1 only when a seed's outcome is not its expected one, or the mechanics
refuse a hand revision the rows can express.
"""

from __future__ import annotations

import argparse
import difflib
import io
import json
import re
import sys
from pathlib import Path
from typing import Any

from .. import newfacts
from . import accept as gate, asks as asks_mod, edits as ed_mod, facts, lane, structure

_TOKEN = re.compile(r"\s+|\w+|[^\w\s]")
_FACT_CODES = {
    "unsourced_fact",
    "source_file_unknown",
    "source_quote_short",
    "source_quote_not_in_file",
    "fact_not_in_quote",
}
SEED_FACTS = " on March 3, 2031 for $9,999.00 to Zebulon Quarry"
SEED_QUOTE = "paid on March 3, 2031 the sum of $9,999.00 to Zebulon Quarry"
SEED_FILE = "seeded-source"


def _doc(blob: bytes) -> tuple[list[Any], list[ed_mod.Para]]:
    import docx

    return ed_mod.paragraphs(docx.Document(io.BytesIO(blob)))


def _paras(blob: bytes) -> list[ed_mod.Para]:
    return _doc(blob)[1]


def _texts(blob: bytes) -> list[str]:
    return [x.text for x in _paras(blob)]


def _count(old: str, paras: list[ed_mod.Para]) -> int:
    return sum(len(ed_mod.occurrences(old, x.text)) for x in paras)


def _row(a: ed_mod.Para, b: ed_mod.Para, paras: list[ed_mod.Para]) -> tuple[dict[str, Any] | None, str]:
    """One row turning paragraph ``a`` into ``b``, or (None, the kind it cannot be)."""
    if a.block < 0:
        return None, "an empty paragraph given words"
    ta, tb = _TOKEN.findall(a.text), _TOKEN.findall(b.text)
    ops = [o for o in difflib.SequenceMatcher(a=ta, b=tb, autojunk=False).get_opcodes() if o[0] != "equal"]
    i1, i2, j1, j2 = ops[0][1], ops[-1][2], ops[0][3], ops[-1][4]
    while True:
        old, new = "".join(ta[i1:i2]), "".join(tb[j1:j2])
        if old and _count(old, paras) == 1:
            break
        if i1 == 0 and i2 == len(ta):
            return None, "the paragraph's words occur elsewhere too"
        if i1 > 0:
            i1, j1 = i1 - 1, j1 - 1
        if i2 < len(ta):
            i2, j2 = i2 + 1, j2 + 1
    if any(c in s for s in (old, new) for c in "\t\n\r"):
        return None, "a change across a tab or a line break"
    return {"region": f"block:{a.block + 1}", "old": old, "new": new}, ""


def _removed(pa: list[ed_mod.Para], i1: int, i2: int) -> tuple[list[dict[str, Any]], list[tuple[int, str]]]:
    """Delete rows for prior paragraphs ``i1:i2``; each one that cannot be (its kind)."""
    rows: list[dict[str, Any]] = []
    cannot: list[tuple[int, str]] = []
    whole = {}
    for k in range(i1, i2):
        whole.setdefault(pa[k].block, []).append(k)
    for k in range(i1, i2):
        x = pa[k]
        if x.block < 0:
            cannot.append((k, "an empty paragraph removed"))
        elif len(whole[x.block]) != sum(1 for y in pa if y.block == x.block):
            cannot.append((k, "part of a block removed (a table row or cell)"))
        elif whole[x.block][0] == k:
            rows.append({"op": "delete", "region": f"block:{x.block + 1}", "old": ed_mod.block_text(pa, x.block)})
    return rows, cannot


def _added(pa: list[ed_mod.Para], i1: int, texts: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """Insert rows for ``texts`` added before prior paragraph ``i1``; each that cannot be (its kind)."""
    prev = next((pa[k] for k in range(i1 - 1, -1, -1) if pa[k].block >= 0), None)
    nxt = pa[i1] if i1 < len(pa) else None
    rows: list[dict[str, Any]] = []
    cannot: list[str] = []
    for t in texts:
        if not t.strip():
            cannot.append("an empty paragraph added")
        elif prev is None:
            cannot.append("a paragraph added before the first block")
        elif nxt is not None and nxt.block == prev.block:
            cannot.append("a paragraph added inside a table")
        elif any(c in t for c in "\t\n\r"):
            cannot.append("an added paragraph holding a tab or a line break")
        else:
            rows.append({"op": "insert", "after": f"block:{prev.block + 1}", "new": t})
    return rows, cannot


def derive(prior: bytes, target: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """(the rows prior -> target, what the rows cannot say as "<where>: <kind>")."""
    pa, pb = _paras(prior), _paras(target)
    rows: list[dict[str, Any]] = []
    cannot: list[str] = []
    sm = difflib.SequenceMatcher(a=[x.text for x in pa], b=[x.text for x in pb], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        n = min(i2 - i1, j2 - j1) if op == "replace" else 0
        for k in range(n):
            r, why = _row(pa[i1 + k], pb[j1 + k], pa)
            if r is not None:
                rows.append(r)
            else:
                cannot.append(f"paragraph {i1 + k + 1}: {why}")
        gone, bad = _removed(pa, i1 + n, i2)
        rows += gone
        cannot += [f"paragraph {k + 1}: {why}" for k, why in bad]
        new, bad2 = _added(pa, i2, [x.text for x in pb[j1 + n : j2]])
        rows += new
        cannot += [f"before paragraph {i2 + 1}: {why}" for why in bad2]
    return rows, cannot


def by_kind(cannot: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in cannot:
        k = c.split(": ", 1)[-1]
        out[k] = out.get(k, 0) + 1
    return out


def _verdict(got: Any) -> dict[str, Any]:
    if isinstance(got, gate.Accepted):
        return {"accepted": True, "report": {k: v for k, v in got.report.items() if k != "reader"}}
    return {"accepted": False, "codes": got.codes, "reasons": [r.as_dict() for r in got.reasons]}


def _duplicate(prior: bytes) -> dict[str, Any] | None:
    paras = [x for x in _paras(prior) if x.block >= 0]
    for x in paras:
        for w in re.findall(r"\b[A-Za-z]{4,}\b", x.text):
            if _count(w, paras) >= 2:
                return {"region": f"block:{x.block + 1}", "old": w, "new": w + "s"}
    return None


def _touched(rows: list[dict[str, Any]]) -> set[str]:
    return {r.get("region") or r.get("after") for r in rows}  # type: ignore[misc]


def _neighbour_tamper(rows: list[dict[str, Any]]) -> Any:
    touched = _touched(rows)

    def tamper(doc: Any) -> None:
        for x in ed_mod.paragraphs(doc)[1]:
            if x.block >= 0 and f"block:{x.block + 1}" not in touched and x.chars and x.chars[0] is not None:
                el = x.chars[0][0]
                el.text = (el.text or "") + " (silently changed)"
                return

    return tamper


def _values(text: str) -> list[str]:
    """The dates, figures and numbers ``text`` states, as printed."""
    f = newfacts.read(text)
    return [raw for _v, raw in [*f.dates, *f.money, *f.numbers]]


def transposition(prior: bytes, request: str, rows: list[dict[str, Any]]) -> tuple[dict[str, Any], str] | None:
    """A replace row whose ``new`` carries a date or number taken from ANOTHER
    block of the same document (in place of its own, or added when it states
    none), and the value moved; None when no such value exists."""
    paras = [x for x in _paras(prior) if x.block >= 0]
    asked = facts.Stated(asks_mod.own_text(request))
    for r in (r for r in rows if r.get("op", "replace") == "replace"):
        own = {x.text for x in paras if f"block:{x.block + 1}" == r["region"]}
        mine = set(_values(" ".join(own)))
        elsewhere = [
            v
            for x in paras
            if x.text not in own
            for v in _values(x.text)
            if v not in mine and newfacts.new_facts(v, asked)
        ]
        if not elsewhere:
            continue
        moved = elsewhere[0]
        have = [v for v in _values(r["new"]) if v != moved]
        new = r["new"].replace(have[0], moved, 1) if have else f"{r['new']} on {moved}"
        return {**r, "new": new}, moved
    return None


def _refused_for(name: str, want: str, got: Any) -> dict[str, Any]:
    v = _verdict(got)
    hit = want in v.get("codes", [])
    return {"case": name, "expect": want, "refused_for_it": hit, "ok": hit, **v}


def _skipped(name: str, want: str, note: str) -> dict[str, Any]:
    return {"case": name, "expect": want, "refused_for_it": None, "ok": None, "note": note}


def _shows(row: dict[str, Any], value: str) -> bool:
    """A values row shows the moved ``value``: its new text is the value, or,
    for a request number, its label ("NO. 9") ends with it."""
    new = str(row.get("new") or "")
    return new == value or (row.get("kind") == "request number" and new.endswith(value))


def _transposed(prior: bytes, request: str, rows: list[dict[str, Any]], sources: dict[str, str]) -> dict[str, Any]:
    """The transposition: accepted, and its moved value in the report's ``values``."""
    moved = transposition(prior, request, rows)
    if moved is None:
        return _skipped("transposition", "accepted_and_shown", "no date or number outside the edited blocks")
    row, value = moved
    got = gate.accept(prior, request, [row], sources, coverage=False, dates=DATES)
    v = _verdict(got)
    out = {"case": "transposition", "expect": "accepted_and_shown", "moved": value, **v}
    if isinstance(got, gate.Accepted):
        shown = [x for x in got.report["values"] if _shows(x, value)]
        return {**out, "shown": shown, "ok": bool(shown), "refused_for_it": None}
    other = [r for r in got.reasons if r.code in _FACT_CODES and value not in r.detail]
    if other and all(r.code in _FACT_CODES for r in got.reasons):
        return {**out, "ok": None, "refused_for_it": None, "note": "the row's other facts are unsourced"}
    return {**out, "ok": False, "refused_for_it": None}


def seeds(prior: bytes, request: str, rows: list[dict[str, Any]], sources: dict[str, str]) -> list[dict[str, Any]]:
    """Each seeded variant, the outcome it must have, and what the gate said."""
    r0 = next((r for r in rows if r.get("op", "replace") == "replace"), None)
    out: list[dict[str, Any]] = []
    if r0 is None:
        for name, want in (
            ("old_not_in_base", "old_not_found"),
            ("new_fact_no_source", "unsourced_fact"),
            ("source_quote_not_in_file", "source_quote_not_in_file"),
        ):
            out.append(_skipped(name, want, "no replace row to seed"))
    else:
        out.append(
            _refused_for(
                "old_not_in_base", "old_not_found", gate.prove_rows(prior, [{**r0, "old": r0["old"] + " Zqxv"}])
            )
        )
        bad = {**r0, "new": r0["new"] + SEED_FACTS}
        out.append(
            _refused_for(
                "new_fact_no_source",
                "unsourced_fact",
                gate.accept(prior, request, [bad], sources, coverage=False, dates=DATES),
            )
        )
        quoted = {**bad, "source": {"file": SEED_FILE, "page": 1, "quote": SEED_QUOTE}}
        other = {**sources, SEED_FILE: "an unrelated ledger page with no such entry on it at all"}
        got = gate.accept(prior, request, [quoted], other, coverage=False, dates=DATES)
        out.append(_refused_for("source_quote_not_in_file", "source_quote_not_in_file", got))
    dup = _duplicate(prior)
    if dup is None:
        out.append(_skipped("old_twice", "old_not_unique", "no repeated word"))
    else:
        out.append(_refused_for("old_twice", "old_not_unique", gate.prove_rows(prior, [dup])))
    touched = _touched(rows)
    spare = any(x.block >= 0 and f"block:{x.block + 1}" not in touched and x.text for x in _paras(prior))
    if spare:
        got = gate.prove_rows(prior, rows, after_apply=_neighbour_tamper(rows))
        out.append(_refused_for("neighbour_changed", "outside_edit", got))
    else:
        out.append(_skipped("neighbour_changed", "outside_edit", "every block is edited: no neighbour to change"))
    out.append(_transposed(prior, request, rows, sources))
    return out


def regions_seeded(prior: bytes) -> dict[str, Any]:
    """The regions the readers find, and a delete of the first block of the
    caption and of the signature block, each refused ``delete_protected``."""
    import docx

    doc = docx.Document(io.BytesIO(prior))
    tops, paras = ed_mod.paragraphs(doc)
    found = structure.regions(doc, tops)
    out: dict[str, Any] = {"regions": found.report(), "regions_read": bool(found.of), "readers_failed": found.failed}
    cases = []
    for region in ("caption", "signature block"):
        blocks = [b for b, n in sorted(found.of.items()) if n == region and tops[b].tag.endswith("}p")]
        if not blocks:
            cases.append(_skipped(f"delete_{region.split()[0]}", "delete_protected", f"no {region} read"))
            continue
        row = {"op": "delete", "region": f"block:{blocks[0] + 1}", "old": ed_mod.block_text(paras, blocks[0])}
        got = gate.accept(prior, "", [row], {}, coverage=False, dates=DATES)
        cases.append(_refused_for(f"delete_{region.split()[0]}", "delete_protected", got))
    out["seeded"] = cases
    return out


def nowhere(prior: bytes, rows: list[dict[str, Any]], request: str, sources: dict[str, str]) -> dict[str, Any] | None:
    """New facts found nowhere (base, request's own text, sources), with typed
    list labels read as facts and with them excluded; None when the rows do not place."""
    o, why = gate._open(prior, rows)
    if o is None or why:
        return None
    own = asks_mod.own_text(request)
    corpus = facts.Corpus("\n".join(x.text for x in o.paras), own, sources, dates=DATES)
    raw = [(s.edit, gate._with(s, o.rows[s.edit].new), s.para.block) for s in o.spots]
    raw += [(p.edit, o.rows[p.edit].new, p.block) for p in o.places if p.op == "insert"]
    out: dict[str, Any] = {}
    for name, todo in (("with_labels", raw), ("labels_excluded", gate._labelled(o.rows, o.spots, o.paras, o.places))):
        left = []
        for _i, text, block in todo:
            for k, f in facts.new_in_block(text, ed_mod.block_text(o.paras, block)):
                if corpus.where(k, f) is None:
                    left.append(f"{k} {f!r}")
        out[name] = {"facts": len(left), "detail": left[:40]}
    return out


def asks_check(request: str) -> dict[str, Any]:
    """Each own-text line taken as an ask: the asks and the residue must
    reassemble the own text, and every line is placed once in it."""
    own = asks_mod.own_lines(request)
    taken = [asks_mod.Ask(k, t) for k, t in enumerate(own, start=1)]
    words = [t[3] for t in asks_mod._tokens(own)]
    return {
        "own_lines": len(own),
        "reassembles": asks_mod.reassembles(own, taken),
        "residue": len(asks_mod.residue(own, taken)),
        "quotes_found": all(len(asks_mod._places(words, t)) == 1 for t in own),
    }


def read_sources(folder: Path | None) -> tuple[dict[str, str], list[str]]:
    """file id (its name) -> text, for .txt / .md / .docx; others are listed as skipped."""
    import docx

    out: dict[str, str] = {}
    skipped: list[str] = []
    for p in sorted(folder.iterdir()) if folder else []:
        if p.suffix.lower() in (".txt", ".md"):
            out[p.name] = p.read_text(encoding="utf-8", errors="replace")
        elif p.suffix.lower() == ".docx":
            out[p.name] = "\n".join(x.text for x in docx.Document(str(p)).paragraphs)
        elif p.is_file():
            skipped.append(p.name)
    return out, skipped


def _differing(a: list[str], b: list[str]) -> int:
    ops = difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes()
    return sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in ops if op != "equal")


#: The request email's days, from --request-date.
DATES: list = []


def replay(prior: bytes, final: bytes, request: str, sources: dict[str, str]) -> dict[str, Any]:
    rows, cannot = derive(prior, final)
    rep: dict[str, Any] = {"mode": "final", "rows": len(rows), "not_expressible": cannot}
    rep["not_expressible_by_kind"] = by_kind(cannot)
    rep["asks"] = asks_check(request)
    rep["regions"] = regions_seeded(prior)
    if not rows:
        rep["mechanics"] = {"accepted": False, "note": "no rows derived"}
        return rep
    mech = gate.prove_rows(prior, rows)
    rep["mechanics"] = _verdict(mech)
    done = isinstance(mech, gate.Accepted)
    rep["text_equal_to_final"] = done and _texts(mech.docx_bytes) == _texts(final)
    rep["text_equal_blanks_aside"] = done and [t for t in _texts(mech.docx_bytes) if t.strip()] == [
        t for t in _texts(final) if t.strip()
    ]
    full = gate.accept(prior, request, rows, sources, coverage=False, dates=DATES)
    rep["full_gate"] = _verdict(full)
    reasons = getattr(full, "reasons", [])
    unsourced = [r.as_dict() for r in reasons if r.code in _FACT_CODES]
    rep["unsourced_facts_in_hand_final"] = {"rows": len(unsourced), "detail": unsourced}
    protected = [r.as_dict() for r in reasons if r.code == "delete_protected"]
    rep["protected_refusals"] = {"rows": len(protected), "detail": protected}
    rep["nowhere_facts"] = nowhere(prior, rows, request, sources)
    rep["seeded"] = seeds(prior, request, rows, sources)
    run = [s for s in rep["seeded"] + rep["regions"]["seeded"] if s["ok"] is not None]
    rep["counts"] = {
        "seeded": len(run),
        "seeded_as_expected": sum(1 for s in run if s["ok"]),
        "rows": len(rows),
        "inserts": sum(1 for r in rows if r.get("op") == "insert"),
        "deletes": sum(1 for r in rows if r.get("op") == "delete"),
        "not_expressible": len(cannot),
        "rows_with_unsourced_facts": len(unsourced),
        "protected_refusals": len(protected),
    }
    return rep


UNREHEARSABLE = "rule_unchecked"
#: What a control with one named response put back must end in.
PARTLY = "ask_partly_done"


def _gate(prior: bytes, target: bytes, request: str, sources: dict[str, str]) -> dict[str, Any]:
    rows, _cannot = derive(prior, target)
    if not rows:
        return {"accepted": False, "note": "no rows"}
    return _verdict(gate.accept(prior, request, rows, sources, coverage=False, dates=DATES))


def _codes_of(ln: dict[str, Any]) -> set[str]:
    return set(ln.get("refused") or []) | ({ln["held"]} if ln.get("held") else set())


def _apply(prior: bytes, rows: list[dict[str, Any]], request: str, sources: dict[str, str]) -> bytes | None:
    if not rows:
        return prior
    got = gate.accept(prior, request, rows, sources, coverage=False, dates=DATES)
    return got.docx_bytes if isinstance(got, gate.Accepted) else None


def _reverts(
    prior: bytes, final: bytes, request: str, sources: dict[str, str], key: Any, named: list[str]
) -> list[dict[str, Any]]:
    """The control again, the key whole, with each response the asks name
    put back as the prior had it (the rows that change it left out): each must
    be refused ``ask_partly_done``, so the check that every named response
    changed is shown able to fail on this case."""
    rows, _cannot = derive(prior, final)
    out = []
    for n in named:
        kept = []
        for r in rows:
            one = _apply(prior, [r], request, sources)
            if one is None or n not in lane.changed(prior, one):
                kept.append(r)
        doc = _apply(prior, kept, request, sources)
        ln = lane.rehearse(prior, doc, request, key) if doc is not None else {"held": "revert_unbuilt"}
        out.append({"reverted": n, "lane": ln, "ok": PARTLY in (ln.get("refused") or [])})
    return out


def rehearsal(
    prior: bytes, final: bytes, wrong: bytes, request: str, sources: dict[str, str], key: Any
) -> dict[str, Any]:
    """The rehearsal's report and its ``exit``: 0 every check held as it must,
    1 one did not (``verdict`` names it), 2 not rehearsable at $0. The control
    is judged first: a control the gate or the lane refuses is exit 1, never 2."""
    rep: dict[str, Any] = {"mode": "wrong"}
    rep["control"] = {"gate": _gate(prior, final, request, sources), "lane": lane.rehearse(prior, final, request, key)}
    tw, tf = _texts(wrong), _texts(final)
    rep["wrong_vs_final"] = {"paragraphs_wrong": len(tw), "paragraphs_final": len(tf), "differing": _differing(tw, tf)}
    ctl = rep["control"]["lane"]
    if not rep["control"]["gate"].get("accepted") or not (ctl.get("accepted") or ctl.get("held") == UNREHEARSABLE):
        return {**rep, "verdict": "control_failed", "exit": 1}
    if ctl.get("held") == UNREHEARSABLE:
        return {**rep, "verdict": "not_rehearsable", "exit": 2}
    rep["gate"] = _gate(prior, wrong, request, sources)
    rep["lane"] = lane.rehearse(prior, wrong, request, key)
    rep["reverted"] = _reverts(prior, final, request, sources, key, list(ctl.get("named") or []))
    lanes = [rep["lane"]] + [d["lane"] for d in rep["reverted"]]
    if any(x.get("held") == UNREHEARSABLE for x in lanes):
        return {**rep, "verdict": "not_rehearsable", "exit": 2}
    if rep["gate"].get("accepted") and rep["lane"].get("accepted"):
        return {**rep, "verdict": "accepted", "exit": 1}
    if not rep["reverted"] or not all(d["ok"] for d in rep["reverted"]):
        return {**rep, "verdict": "revert_not_refused", "exit": 1}
    caught = rep["gate"].get("codes") if not rep["gate"].get("accepted") else sorted(_codes_of(rep["lane"]))
    return {**rep, "verdict": caught, "exit": 0}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m jobs.drafting.finisher.replay", description=(__doc__ or "").split("\n")[0]
    )
    ap.add_argument("--prior", type=Path, required=True)
    ap.add_argument("--final", type=Path, required=True)
    ap.add_argument("--request", type=Path, required=True)
    ap.add_argument("--sources", type=Path)
    ap.add_argument("--wrong", type=Path)
    ap.add_argument(
        "--asks", type=Path, help='the hand answer key: the revise lane reading shape, {"items": [...]} (with --wrong)'
    )
    ap.add_argument(
        "--request-date", action="append", default=[], help="YYYY-MM-DD the request email was sent (repeatable)"
    )
    a = ap.parse_args(argv)
    import datetime as dt

    DATES[:] = [dt.date.fromisoformat(x) for x in a.request_date]
    sources, skipped = read_sources(a.sources)
    request = a.request.read_text(encoding="utf-8", errors="replace")
    prior, final = a.prior.read_bytes(), a.final.read_bytes()
    if a.wrong:
        if a.asks is None:
            ap.error("--wrong needs --asks, the hand answer key")
        key = json.loads(a.asks.read_text(encoding="utf-8"))
        rep = rehearsal(prior, final, a.wrong.read_bytes(), request, sources, key)
        code = int(rep["exit"])
    else:
        rep = replay(prior, final, request, sources)
        seeded = rep.get("seeded", []) + rep["regions"]["seeded"]
        bad = any(s["ok"] is False for s in seeded) or not rep["asks"]["reassembles"]
        code = int(bad or (not rep["not_expressible"] and not rep["mechanics"].get("accepted")))
    rep["sources"] = {"read": sorted(sources), "skipped": skipped}
    json.dump(rep, sys.stdout, indent=1, default=str)
    sys.stdout.write("\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
