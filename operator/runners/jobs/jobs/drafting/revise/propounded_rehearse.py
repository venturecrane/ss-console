"""The $0 rehearsal of a propounded set's revision (``propounded_run.py``), on
real filed sets, against hand-revised answer keys.

Law 18: nothing runs first on a client seat. This runs the job's own code over
each filed set: the base proof, the set read (type, party, count), the plan
and its scope and number checks, the model's values (answered from
RECORDINGS, ``replay/recorded.py``, never the vendor), every change written by
code, the in-place edit and its proof. It passes only when every set's
requests, definitions and declaration equal its key's::

    python -m jobs.drafting.revise.propounded_rehearse \\
        --units DIR            # one folder per filed set: base.docx (as filed) and key.docx (hand-revised)
        --request request.txt  # the attorney's email, his words only
        [--recordings recordings.jsonl]   # the model's answers; default DIR/recordings.jsonl
        [--answers answers.json]          # hand-keyed answers instead (``propounded_answers.py``)
        [--writer markdown|paper] [--profile profile.json]
        [--model <id>] [--out DIR]

``--writer paper`` runs the paper writer the job runs under
``logic_in_code.paper_revise`` (``propounded_paper.revise_all`` and ``render``)
and compares each output to its key region by region
(``paper.revise_rehearse.compare``): a set passes only when every region is
``same``.

A unit folder may hold a ``set_type`` file naming the kind the set was
delivered as. A call no recording answers is listed with its sha, so a
recording can be added for exactly that call. Exit 0 only when every set
matches its key and the job would deliver; a key equal to its base is how a
rehearsal says the job must hold, and then the job holding passes.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from .. import set_items
from ..replay import recorded
from . import (
    prior,
    propounded as pp,
    propounded_decl as pdc,
    propounded_define as pd,
    propounded_ask as pa,
    propounded_set as ps,
    set_units as su,
)
from ..paper import revise_rehearse as paper_cmp
from ..paper.profile import StyleProfile
from . import propounded_answers, propounded_paper as ppr
from .set_rehearse import _ask, _rows

DEFAULT_MODEL = "recorded"
WRITERS = ("markdown", "paper")


def _hint(d: Path) -> str:
    p = d / "set_type"
    return p.read_text(encoding="utf-8").strip() if p.is_file() else ""


def _norm(s: str) -> str:
    return " ".join(s.replace("**", "").split())


def shape(md: str, variant: str) -> dict[str, Any]:
    """What a key is compared on: each request's number and words, the defined
    terms in order, and the declaration's words."""
    items = [(it.number, _norm(it.text(md))) for it in set_items.read(md, variant)]
    terms = pd.defined(md)
    span = pdc.decl_block(md, variant)
    return {"items": items, "terms": terms, "declaration": _norm(md[span[0] : span[1]]) if span else ""}


def _base(d: Path, work: Path, name: str) -> tuple[str, pp.Unit]:
    md = prior.docx_to_md(d / name)
    ed, diffs = su.edit_file(d / name, md, work / f"{d.name}-{name}-roundtrip.docx")
    if diffs or ed.touched or ed.removed:
        raise pp.Refused("revise_base_unproven", f"{d.name}/{name} does not read back element for element")
    return md, pp.read_unit(d.name + ".docx", _hint(d), md)


def rehearse(
    units_dir: Path, request: str, recordings: Path, *, model: str = DEFAULT_MODEL, out: Path | None = None,
    answers: dict[str, Any] | None = None, writer: str = "markdown", profile: StyleProfile | None = None,
):  # fmt: skip
    client = recorded.RecordedClient(_rows(recordings) if recordings.is_file() and answers is None else {})
    dirs = [d for d in sorted(units_dir.iterdir()) if (d / "base.docx").is_file()]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(out or tmp)
        work.mkdir(parents=True, exist_ok=True)
        ask = propounded_answers.AnswersAsk(answers) if answers is not None else _ask(work, client, model)
        report = _run_paper(dirs, request, ask, work, profile) if writer == "paper" else _run(dirs, request, ask, work)
    report["needed"] = client.needed
    if out is not None:
        (Path(out) / "rehearsal.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def _run(dirs: list[Path], request: str, ask: pa.Ask, work: Path) -> dict[str, Any]:
    docs: list[dict[str, Any]] = [{"document": d.name} for d in dirs]
    try:
        bases = [_base(d, work, "base.docx") for d in dirs]
        keys = [_base(d, work, "key.docx")[0] for d in dirs]
    except pp.Refused as exc:
        return _end(docs, "failed", f"{exc.code}: {exc.why}")
    mds, units = [b[0] for b in bases], [b[1] for b in bases]
    want_change = any(shape(k, u.set_type) != shape(m, u.set_type) for k, m, u in zip(keys, mds, units))
    try:
        ops, scoped = pa.settle_plan(request, units, ask)
        results = ps.revise_all(units, mds, ops, scoped, pa.ModelOracle(ask, request))
    except recorded.NeedsModelCall as exc:
        return _end(docs, "incomplete", f"needs_recording: {exc}")
    except pp.Held as exc:
        return _end(docs, "held", str(exc), ok=not want_change)
    except pp.Refused as exc:
        return _end(docs, "failed", str(exc))
    for k, (d, u) in enumerate(zip(dirs, units)):
        res = results.get(k)
        md = res.md if res else mds[k]
        if res and res.md != mds[k]:
            ed, diffs = su.edit_file(d / "base.docx", res.md, work / d.name / "revised.docx")
            if diffs:
                return _end(docs, "failed", f"revise_layout_lost: {d.name}: " + "; ".join(diffs)[:300])
        got, key = shape(md, u.set_type), shape(keys[k], u.set_type)
        docs[k].update(
            set_type=u.set_type,
            party=u.party,
            before=u.count,
            after=len(got["items"]),
            key=len(key["items"]),
            lines=ps.summary(d.name, res, u.set_type) if res else [],
            ok=got == key,
            why="" if got == key else _why(got, key),
        )
    if not any(r.changed for r in results.values()):
        return _end(docs, "held", "revise_unchanged: no filed set would change", ok=not want_change, keep=True)
    return {"documents": docs, "request": {"outcome": "delivered", "reason": ""}, "ok": all(d["ok"] for d in docs)}


def _paper_base(d: Path, name: str, profile: StyleProfile | None) -> tuple[str, pp.Unit]:
    md = prior.docx_to_md(d / name)
    unit = pp.read_unit(d.name + ".docx", _hint(d), md)
    ppr.proven(d / name, f"{d.name}/{name}", profile)
    return md, unit


def _run_paper(dirs: list[Path], request: str, ask: pa.Ask, work: Path, profile: StyleProfile | None) -> dict[str, Any]:
    """The job's paper path over each filed set, each output compared to its key region by region."""
    docs: list[dict[str, Any]] = [{"document": d.name} for d in dirs]
    try:
        bases = [_paper_base(d, "base.docx", profile) for d in dirs]
        keys = [ppr.read(d / "key.docx", f"{d.name}/key.docx", None) for d in dirs]
        mds, units = [b[0] for b in bases], [b[1] for b in bases]
        ops, scoped = pa.settle_plan(request, units, ask)
        filed = [d / "base.docx" for d in dirs]
        results = ppr.revise_all(units, mds, filed, ops, scoped, pa.ModelOracle(ask, request), profile)
        outs = {k: ppr.render(filed[k], r.ops, profile, work / dirs[k].name / "revised.docx")["out"]
                for k, r in results.items() if r.ops}  # fmt: skip
    except recorded.NeedsModelCall as exc:
        return _end(docs, "incomplete", f"needs_recording: {exc}")
    except pp.Held as exc:
        return _end(docs, "held", str(exc), ok=all(_same(filed_k, key) for filed_k, key in _pairs(dirs)))
    except pp.Refused as exc:
        return _end(docs, "failed", str(exc))
    for k, (d, u) in enumerate(zip(dirs, units)):
        got = ppr.read(Path(outs[k]) if k in outs else d / "base.docx", d.name, None)
        lines = paper_cmp.compare(got, keys[k])
        same = all(ln.endswith(": same") for ln in lines)
        res = results.get(k)
        docs[k].update(
            set_type=u.set_type, party=u.party, before=u.count, after=len(got.items), key=len(keys[k].items),
            lines=(ps.summary(d.name, res, u.set_type) if res else []) + [f"[{ln}]" for ln in lines if not
                                                                           ln.endswith(": same")],
            ok=same, why="" if same else "; ".join(ln for ln in lines if not ln.endswith(": same"))[:300],
        )  # fmt: skip
    if not outs:
        return _end(docs, "held", "revise_unchanged: no filed set would change", ok=all(d["ok"] for d in docs),
                    keep=True)  # fmt: skip
    return {"documents": docs, "request": {"outcome": "delivered", "reason": ""}, "ok": all(d["ok"] for d in docs)}


def _pairs(dirs: list[Path]) -> list[tuple[Path, Path]]:
    return [(d / "base.docx", d / "key.docx") for d in dirs]


def _same(a: Path, b: Path) -> bool:
    """A key equal to its base region by region: the rehearsal says the job must hold."""
    try:
        lines = paper_cmp.compare(ppr.read(a, a.name, None), ppr.read(b, b.name, None))
    except (pp.Held, pp.Refused):
        return False
    return all(ln.endswith(": same") for ln in lines)


def _why(got: dict[str, Any], key: dict[str, Any]) -> str:
    out = []
    if got["terms"] != key["terms"]:
        out.append(f"definitions {got['terms']}, the key {key['terms']}")
    if got["items"] != key["items"]:
        diff = [n for (n, t), (m, u) in zip(got["items"], key["items"]) if (n, t) != (m, u)]
        out.append(f"{len(got['items'])} requests, the key {len(key['items'])}; first differing No. {diff[:5]}")
    if got["declaration"] != key["declaration"]:
        out.append("the declaration differs")
    return "; ".join(out)


def _end(docs: list[dict[str, Any]], outcome: str, reason: str, ok: bool = False, keep: bool = False) -> dict[str, Any]:
    if not keep:
        for d in docs:
            d.setdefault("ok", ok)
    return {"documents": docs, "request": {"outcome": outcome, "reason": reason[:400]}, "ok": ok}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m jobs.drafting.revise.propounded_rehearse")
    ap.add_argument("--units", type=Path, required=True)
    ap.add_argument("--request", type=Path, required=True)
    ap.add_argument("--recordings", type=Path)
    ap.add_argument("--answers", type=Path)
    ap.add_argument("--writer", choices=WRITERS, default="markdown")
    ap.add_argument("--profile", type=Path)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    if a.answers and a.recordings:
        ap.error("--answers is used instead of --recordings, not with it")
    rep = rehearse(
        a.units, a.request.read_text(encoding="utf-8"), a.recordings or a.units / "recordings.jsonl", model=a.model,
        out=a.out, answers=json.loads(a.answers.read_text(encoding="utf-8")) if a.answers else None,
        writer=a.writer, profile=StyleProfile.load(a.profile) if a.profile else None,
    )  # fmt: skip
    for d in rep["documents"]:
        print(
            f"  {d['document']:<44} {'OK' if d.get('ok') else 'NO':<3} {d.get('before')}->{d.get('after')} {d.get('why', '')}"
        )
        for ln in d.get("lines") or []:
            print(f"      {ln}")
    req = rep["request"]
    print(f"request: {req['outcome']}" + (f" ({req['reason']})" if req["reason"] else ""))
    for n in rep["needed"]:
        print(f"  NEEDS A RECORDING: stage {n['stage']} sha {n['sha']}")
    print("REHEARSAL OK" if rep["ok"] else "REHEARSAL REFUSED")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
