"""The $0 replay of the finisher's gate against a revision a person made by hand.

    python -m jobs.drafting.finisher.replay --prior p.docx --final f.docx --request r.txt [--sources dir]
    python -m jobs.drafting.finisher.replay --prior p.docx --final f.docx --wrong w.docx --request r.txt

Default mode: edit rows are derived from the prior -> final difference (one row
per changed paragraph, the smallest run of words that differs, widened until it
occurs once in the prior), then

* the rows go through the gate's mechanics (``prove_rows``): expected accepted,
  and the result's paragraph texts equal to the final's;
* the rows go through the whole gate (``accept``) with ``--sources``: a hand
  final's new facts usually cite no file there, so each such fact is reported as
  "unsourced facts in the hand final" (evidence, not a failure of the run);
* six seeded WRONG variants of the same rows each must be refused, with the
  reason expected: an ``old`` not in the base, an ``old`` that occurs twice, a
  new date, figure and name with no source, the same with a quote its file does
  not hold, the rows applied with a neighbouring paragraph changed too, and a
  TRANSPOSITION: a row's date or number replaced by one another block of the
  same document states (the wrong response's date moved into this one).

``--wrong``: rows are derived prior -> wrong (a first round a later round
corrected) and go through ``accept``; the report says which reasons fired, or
"accepted" (a finding, not a failure), and how many paragraphs of the wrong
round differ from the final.

No model, no network, nothing written: a JSON report on stdout. Exit 1 only when
a seeded wrong variant is not refused for its reason, or the default mode's
mechanics refuse a hand revision they can express.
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
from . import accept as gate, asks as asks_mod, edits as ed_mod, facts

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


def _paras(blob: bytes) -> list[ed_mod.Para]:
    import docx

    return ed_mod.paragraphs(docx.Document(io.BytesIO(blob)))[1]


def _texts(blob: bytes) -> list[str]:
    return [x.text for x in _paras(blob)]


def _count(old: str, paras: list[ed_mod.Para]) -> int:
    return sum(len(ed_mod.occurrences(old, x.text)) for x in paras)


def _row(a: ed_mod.Para, b: ed_mod.Para, paras: list[ed_mod.Para]) -> tuple[dict[str, Any] | None, str]:
    """One row turning paragraph ``a`` into ``b``, or (None, why it cannot)."""
    if a.block < 0:
        return None, "a paragraph no block reads"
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
        return None, "the change crosses a tab or a line break"
    return {"region": f"block:{a.block + 1}", "old": old, "new": new}, ""


def derive(prior: bytes, target: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """(the rows prior -> target, what the rows cannot say)."""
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
        if (i2 - i1) - n:
            cannot.append(f"{(i2 - i1) - n} paragraph(s) removed at {i1 + n + 1}: rows only change words")
        if (j2 - j1) - n:
            cannot.append(f"{(j2 - j1) - n} paragraph(s) added at {i1 + n + 1}: rows only change words")
    return rows, cannot


def _verdict(got: Any) -> dict[str, Any]:
    if isinstance(got, gate.Accepted):
        return {"accepted": True, "report": got.report}
    return {"accepted": False, "codes": got.codes, "reasons": [r.as_dict() for r in got.reasons]}


def _duplicate(prior: bytes) -> dict[str, Any] | None:
    paras = [x for x in _paras(prior) if x.block >= 0]
    for x in paras:
        for w in re.findall(r"\b[A-Za-z]{4,}\b", x.text):
            if _count(w, paras) >= 2:
                return {"region": f"block:{x.block + 1}", "old": w, "new": w + "s"}
    return None


def _neighbour_tamper(rows: list[dict[str, Any]]) -> Any:
    touched = {r["region"] for r in rows}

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
    """A row whose ``new`` carries a date or number taken from ANOTHER block of
    the same document (in place of its own, or added when it states none), and
    the value moved; None when the document states no value outside the rows'
    blocks that the request does not state too."""
    paras = [x for x in _paras(prior) if x.block >= 0]
    asked = facts.Stated(asks_mod.own_text(request))
    for r in rows:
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


def seeds(prior: bytes, request: str, rows: list[dict[str, Any]], sources: dict[str, str]) -> list[dict[str, Any]]:
    """Each seeded wrong variant, the reason it must be refused for, and what the gate said."""
    r0 = rows[0]
    cases: list[tuple[str, str, Any]] = [
        ("old_not_in_base", "old_not_found", lambda: gate.prove_rows(prior, [{**r0, "old": r0["old"] + " Zqxv"}])),
        (
            "new_fact_no_source",
            "unsourced_fact",
            lambda: gate.accept(prior, request, [{**r0, "new": r0["new"] + SEED_FACTS}], sources, coverage=False),
        ),
        (
            "source_quote_not_in_file",
            "source_quote_not_in_file",
            lambda: gate.accept(
                prior,
                request,
                [{**r0, "new": r0["new"] + SEED_FACTS, "source": {"file": SEED_FILE, "page": 1, "quote": SEED_QUOTE}}],
                {**sources, SEED_FILE: "an unrelated ledger page with no such entry on it at all"},
                coverage=False,
            ),
        ),
    ]
    touched = {r["region"] for r in rows}
    spare = any(x.block >= 0 and f"block:{x.block + 1}" not in touched and x.text for x in _paras(prior))
    if spare:  # a document whose every block the rows edit has no neighbour to change
        tamper = _neighbour_tamper(rows)
        cases.append(("neighbour_changed", "outside_edit", lambda: gate.prove_rows(prior, rows, after_apply=tamper)))
    dup = _duplicate(prior)
    if dup is not None:
        cases.insert(1, ("old_twice", "old_not_unique", lambda: gate.prove_rows(prior, [dup])))
    moved = transposition(prior, request, rows)
    out = []
    for name, want, run in cases:
        v = _verdict(run())
        out.append({"case": name, "expect": want, "refused_for_it": want in v.get("codes", []), **v})
    if moved is not None:  # refused for the moved value itself, never for another row's fact
        row, value = moved
        v = _verdict(gate.accept(prior, request, [row], sources, coverage=False))
        hit = any(r["code"] == "unsourced_fact" and value in r["detail"] for r in v.get("reasons", []))
        out.append({"case": "transposition", "expect": "unsourced_fact", "refused_for_it": hit, "moved": value, **v})
    else:
        note = "the document states no date or number outside the edited blocks"
        out.append({"case": "transposition", "expect": "unsourced_fact", "refused_for_it": None, "note": note})
    if dup is None:
        out.append(
            {"case": "old_twice", "expect": "old_not_unique", "refused_for_it": None, "note": "no repeated word"}
        )
    if not spare:
        note = "every block is edited: no neighbour to change"
        out.append({"case": "neighbour_changed", "expect": "outside_edit", "refused_for_it": None, "note": note})
    return out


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


def replay(prior: bytes, final: bytes, request: str, sources: dict[str, str]) -> dict[str, Any]:
    rows, cannot = derive(prior, final)
    rep: dict[str, Any] = {"mode": "final", "rows": len(rows), "not_expressible": cannot}
    if not rows:
        rep["mechanics"] = {"accepted": False, "note": "no rows derived"}
        return rep
    mech = gate.prove_rows(prior, rows)
    rep["mechanics"] = _verdict(mech)
    rep["text_equal_to_final"] = isinstance(mech, gate.Accepted) and _texts(mech.docx_bytes) == _texts(final)
    full = gate.accept(prior, request, rows, sources, coverage=False)
    rep["full_gate"] = _verdict(full)
    unsourced = [r.as_dict() for r in getattr(full, "reasons", []) if r.code in _FACT_CODES]
    rep["unsourced_facts_in_hand_final"] = {"rows": len(unsourced), "detail": unsourced}
    rep["seeded"] = seeds(prior, request, rows, sources)
    done = [s for s in rep["seeded"] if s["refused_for_it"] is not None]
    rep["counts"] = {
        "seeded": len(done),
        "seeded_refused_for_reason": sum(1 for s in done if s["refused_for_it"]),
        "rows": len(rows),
        "not_expressible": len(cannot),
        "rows_with_unsourced_facts": len(unsourced),
    }
    return rep


def replay_wrong(prior: bytes, final: bytes, wrong: bytes, request: str, sources: dict[str, str]) -> dict[str, Any]:
    rows, cannot = derive(prior, wrong)
    rep: dict[str, Any] = {"mode": "wrong", "rows": len(rows), "not_expressible": cannot}
    rep["gate"] = (
        _verdict(gate.accept(prior, request, rows, sources, coverage=False))
        if rows
        else {"accepted": False, "note": "no rows"}
    )
    rep["verdict"] = "accepted" if rep["gate"].get("accepted") else rep["gate"].get("codes", [])
    tw, tf = _texts(wrong), _texts(final)
    rep["wrong_vs_final"] = {"paragraphs_wrong": len(tw), "paragraphs_final": len(tf), "differing": _differing(tw, tf)}
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m jobs.drafting.finisher.replay", description=__doc__.split("\n")[0])
    ap.add_argument("--prior", type=Path, required=True)
    ap.add_argument("--final", type=Path, required=True)
    ap.add_argument("--request", type=Path, required=True)
    ap.add_argument("--sources", type=Path)
    ap.add_argument("--wrong", type=Path)
    a = ap.parse_args(argv)
    sources, skipped = read_sources(a.sources)
    request = a.request.read_text(encoding="utf-8", errors="replace")
    prior, final = a.prior.read_bytes(), a.final.read_bytes()
    if a.wrong:
        rep = replay_wrong(prior, final, a.wrong.read_bytes(), request, sources)
        bad = False
    else:
        rep = replay(prior, final, request, sources)
        bad = any(s["refused_for_it"] is False for s in rep.get("seeded", []))
        bad = bad or (not rep["not_expressible"] and not rep["mechanics"].get("accepted"))
    rep["sources"] = {"read": sorted(sources), "skipped": skipped}
    json.dump(rep, sys.stdout, indent=1, default=str)
    sys.stdout.write("\n")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
