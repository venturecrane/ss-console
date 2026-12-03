"""A change's answers written or rewritten from the matter's records, by the
first draft's writer (one path, step 3b, 2026-12-02).

"Fill in No. 7 from the records" and "make No. 3 a plain denial" were left for
SMD: no standard change writes them. The instruction reader now keeps them as
``answer_from_records`` / ``rewrite_answer`` (``instructions.WRITE_ACTS``), and
this sends exactly those responses to ``Drafter.write_units``
(``unit_writer``), the house style, the firm's rules and the compose prompt a
first draft is written with. Every other response is never sent and is carried
as it stands.

* **Records.** A write that needs them reads the delivering job's records
  (``scope.json``, ``extracted.jsonl`` and its text, its privilege wall and
  exhibit plan), copied once from that job's data dir into the unit's
  ``records/``, each row's ``text_path`` pointed at the copy. The delivering
  job's workdir is wiped on the lane's schedule (``retention``), and most
  changes arrive days later: then the matter's file is read again the way the
  first draft read it (the pull with its privilege wall, the text layer,
  ``response_scope.scope``), at $0. Pages only a paid reading reads are not
  read again here. A write whose records cannot be read either way, or whose
  set type reads nothing in scope, holds before the stage or any write is
  paid: :func:`precheck`, run in ``revise-values`` for every document, so one
  answerable and one unreadable response file nothing and pay for nothing.
  A delivering job whose record is gone or names another matter is never
  copied from: this job's matter is read again.
* **Price.** After every document's firm-rules stage and before the first
  write, :func:`price` prices the whole job's writes and their audits at
  worst, through the job's own limits with ``fixed_usd=0.0`` (the change
  job's ``_project`` reserved ``FIXED_USD`` already), each answer as the
  stage left it. Over the cap nothing is written and the job holds ``over_cap``.
* **The check.** Each written answer passes a first draft's free checks
  against its own records and the filed document, then the first draft's
  model audit over its own records; a failure gets one repair, then
  ``check_failed``. Its objections are then held to the ledger
  (:func:`ledger`): exactly the ones it had, in both directions.
* **The one hold.** A unit held by the writer (``unread``, ``over_cap``,
  ``check_failed``) ends the job ``held_for_smd`` with that reason: nothing
  filed, the firm told nothing new. Never words of the matter in the reason.
* **Adds keep what was there.** ``answer_from_records`` adds: every sentence
  the answer had, other than an attorney marker the writer fills, must still
  be in it, or the write is a ``check_failed`` hold (``carry``'s add rule,
  with the marker exception it does not have).
"""

from __future__ import annotations

import json
import re
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

from .. import response_scope, unit_writer as uw
from ..paper import carry, target as tg
from ..rulebook.types import Instruction
from . import instructions as ins_mod

#: The delivering job's files a write's records are read from; the first two
#: must be there.
RECORD_FILES = ("scope.json", "extracted.jsonl", "walled.json", "exhibits.json")
NEEDED = RECORD_FILES[:2]
RECORDS_DIR, WRITE_DIR = "records", "write"
#: What the writer is told for each kind, after the attorney's own words.
TOLD = {
    "answer_from_records": "Add to this response's answer what the attorney asks, from the matter's records. Keep "
    "every sentence the answer already has, word for word; an attorney marker ({{...}}) is filled, not kept.",
    "rewrite_answer": "Rewrite this response's answer as the attorney asks. Keep its objections as they stand.",
}
_LABEL = re.compile(r"^[^\n]*?NO\.\s*[\w.]+\s*:[ \t]*", re.IGNORECASE)
_MARKER = re.compile(r"\{\{.*?\}\}", re.DOTALL)


def _name(run: Any, k: int) -> str:
    return str(run.units[k]["name"])


def records_dir(run: Any, k: int) -> Path | None:
    """Unit ``k``'s records, made once: the delivering job's copied, else the
    matter's file read again (:func:`reread`); None when neither reads."""
    d = run._udir(k) / RECORDS_DIR
    if all((d / n).is_file() for n in NEEDED):
        return d
    prior = str(run.units[k].get("prior_job_id") or run.revise.get("prior_job_id") or "")
    src = Path(run.job.job_dir).parent / prior / "data"
    if prior and all((src / n).is_file() for n in NEEDED) and _same_matter(run, src.parent):
        _copy(src, d)
        return d
    return reread(run, k, d)


def _same_matter(run: Any, prior_dir: Path) -> bool:
    """The delivering job's record names this job's matter. When it is gone or
    names another, its records are never copied: this job's own matter is read
    again instead (:func:`reread`), and only that failing holds."""
    try:
        theirs = str(json.loads((prior_dir / "job.json").read_text(encoding="utf-8")).get("matter_id") or "")
    except (OSError, ValueError):
        return False
    return bool(theirs) and theirs == str(run.job.matter_id)


def _copy(src: Path, d: Path) -> None:
    """The delivering job's record files into ``d``, each row's text copied
    beside them and its ``text_path`` pointed there, never into that job's dir."""
    (d / "text").mkdir(parents=True, exist_ok=True)
    for n in RECORD_FILES:
        if (src / n).is_file() and n != "extracted.jsonl":
            shutil.copyfile(src / n, d / n)
    rows = []
    for line in (src / "extracted.jsonl").read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        r = json.loads(line)
        p = Path(str(r.get("text_path") or ""))
        if r.get("text_path") and p.is_file():
            mine = d / "text" / p.name
            shutil.copyfile(p, mine)
            r["text_path"] = str(mine)
        rows.append(json.dumps(r))
    (d / "extracted.jsonl").write_text("".join(x + "\n" for x in rows), encoding="utf-8")


def reread(run: Any, k: int, d: Path) -> Path | None:
    """The matter's file read again into ``d`` as the first draft read it, at
    $0: the pull (its privilege wall), the text layer, and the scope of unit
    ``k``'s set type. None, the reason logged, when it does not read."""
    try:
        read_file(run, d)
        response_scope.scope(d, run.firm.data, [{"key": "", "variant": set_type(run, k)}])
    except Exception as exc:  # noqa: BLE001 - any failure of the re-read is the unread hold, its cause in the log
        run.log(f"  records for {_name(run, k)} could not be read again: {type(exc).__name__}: {exc}")
        return None
    return d if all((d / n).is_file() for n in NEEDED) else None


def read_file(run: Any, d: Path) -> None:
    """The first draft's own pull and text read (``demand.pull``, ``demand.preflight``) into ``d``."""
    from ...demand import preflight, pull

    facts = run._json("facts.json")
    emails = set(facts.get("client_emails") or [])
    pull.run(run.seat, run.job.matter_id, run.dview, emails, d, run.log)
    preflight.run(d, run.dview, facts, run.log)


def _request(doc: tg.Document, r: tg.Response) -> str:
    """The request as restated before response ``r``, carried fixed ahead of its heading."""
    return "".join(doc.blocks[i] + "\n\n" for i in r.request)


def part(doc: tg.Document, r: tg.Response, cur: list[str]) -> uw.Part | None:
    """Response ``r`` as the writer's unit: the request it answers and its
    heading fixed (an inline heading's label), its words after. None when an
    inline heading's label and words do not separate."""
    pre = _request(doc, r)
    if not r.inline:
        fixed = pre + doc.blocks[r.head] + "\n\n"
        return uw.Part(r.number, fixed + "\n\n".join(cur), fixed)
    m = _LABEL.match(cur[0]) if cur else None
    if m is None:
        return None
    return uw.Part(r.number, pre + "\n\n".join(cur), pre + m.group(0))


def blocks(doc: tg.Document, r: tg.Response, p: uw.Part, text: str) -> list[str]:
    """The written unit as the response's editable blocks (``Response.editable``):
    the request and heading are not the response's, and are never returned."""
    pre = _request(doc, r)
    words = text[len(p.fixed) :] if not r.inline else text[len(pre) :]
    out = [b.strip() for b in re.split(r"\n[ \t]*\n", words) if b.strip()]
    label = p.fixed[len(pre) :]
    if r.inline and out and not out[0].startswith(label.rstrip()):
        out[0] = label + out[0]
    return out


def _asks(read: ins_mod.Read, k: int) -> dict[str, list[Instruction]]:
    out: dict[str, list[Instruction]] = {}
    for i in ins_mod.writes(read, f"{k:02d}"):
        for n in i.numbers:
            out.setdefault(n, []).append(i)
    return out


def _told(asks: list[Instruction]) -> str:
    kinds = dict.fromkeys(i.act for i in asks)
    return "\n".join([*(f"The attorney: {i.quote}" for i in asks), *(TOLD[x] for x in kinds)])


def set_type(run: Any, k: int) -> str:
    """Document ``k``'s set type, from the one source both the records and the writer read."""
    return str(run._ujson(k, "base.json")["set_type"])


def _packs(run: Any, k: int, parts: dict[str, uw.Part], asks: dict[str, list[Instruction]]) -> dict[str, Any]:
    """Each touched response's records (None when its change needs none), or
    the job's hold before anything is paid."""
    st = set_type(run, k)
    out: dict[str, Any] = {}
    rdir: Path | None = None
    for n, ins in asks.items():
        if not any(ins_mod.RECORDS in i.keys for i in ins):
            out[n] = None
            continue
        rdir = rdir or records_dir(run, k)
        if rdir is None:
            raise tg.held(
                "unread", f"{_name(run, k)}: the matter's records response {n} is written from are not on the seat"
            )
        pack = response_scope.touched_pack(rdir, st, parts[n].text, " ".join(i.quote for i in ins))
        why = response_scope.hold_reason(pack)
        if why:
            raise tg.held(why, f"{_name(run, k)}: no record in scope to write response {n} from")
        out[n] = pack
    return out


def _parts(doc: tg.Document, bodies: dict[str, list[str]]) -> dict[str, uw.Part]:
    out = {}
    for r in doc.responses:
        p = part(doc, r, bodies.get(r.number) or [doc.blocks[i] for i in r.editable])
        if p is not None:
            out[r.number] = p
    return out


def _touched_parts(run: Any, k: int, doc: tg.Document, bodies: dict[str, list[str]]) -> tuple[dict[str, uw.Part], dict[str, list[Instruction]]]:  # fmt: skip
    asks = _asks(br_read(run), k)
    parts = _parts(doc, bodies) if asks else {}
    gone = [n for n in asks if n not in parts]
    if gone:
        raise tg.held(
            "unread", f"{_name(run, k)}: response(s) {', '.join(gone)}: the heading and its words do not separate"
        )
    return parts, asks


def br_read(run: Any) -> ins_mod.Read:
    from . import book_run

    return book_run._read(run)


def precheck(run: Any) -> None:
    """Every document's writes have their records, before the firm-rules
    stage or any write is paid ($0: records are copied or read again free)."""
    read = br_read(run)
    for k in run._scoped():
        if not _asks(read, k):
            continue
        doc = tg.read((run._udir(k) / "base.md").read_text(encoding="utf-8"), run._hint(k))
        parts, asks = _touched_parts(run, k, doc, {})
        _packs(run, k, parts, asks)


def price(run: Any, staged: Any) -> None:
    """The whole job's writes and their audits, priced once through the job's
    limits after every document's firm-rules stage and before the first write:
    each answer as the writer will see it (``staged(k)``: the document and its
    responses as the stage, the markers and the facts left them), so a stage
    that lengthened an answer is priced as lengthened. Over, the job holds
    ``over_cap`` and no write is paid."""
    read = br_read(run)
    chars, firm = 0, None
    for k in run._scoped():
        if not _asks(read, k):
            continue
        doc, bodies = staged(k)
        parts, asks = _touched_parts(run, k, doc, bodies)
        packs = _packs(run, k, parts, asks)
        dr = _drafter(run, k)
        chars += uw.unsaved(dr, list(parts.values()), _touched(asks), packs, _corpus(run, k, packs))
        firm = dr.firm.data
    over = uw.price_chars(firm, chars, run.limits, run.budget.refresh, 0.0) if firm is not None else ""
    if over:
        raise tg.held(uw.OVER_CAP, "the answers the request asks written cost more than the job's cap")


def _drafter(run: Any, k: int) -> Any:
    from ..finish import writer

    wd = run._udir(k) / WRITE_DIR
    wd.mkdir(parents=True, exist_ok=True)
    return writer(run, wd, "", set_type(run, k), [], 1)


def _touched(asks: dict[str, list[Instruction]]) -> dict[str, str]:
    return {n: _told(ins) for n, ins in asks.items()}


def _corpus(run: Any, k: int, packs: dict[str, Any]) -> dict[str, str]:
    """Each response's words are checked against its own records and the filed
    document, never another response's records."""
    filed = (run._udir(k) / "base.md").read_text(encoding="utf-8")
    return {n: (p.text + "\n\n" if p is not None else "") + filed for n, p in packs.items()}


def _lost(old: str, new: str) -> bool:
    """``carry``'s add rule with the marker exception: a sentence of the answer
    (not a marker) is gone from the written one."""
    return bool(carry._mode_problem("add", _MARKER.sub("", old), _MARKER.sub("", new)))


def _said(text: str) -> list[str]:
    from . import sections

    return [" ".join(s.split()) for s in sections.sentences(text)]


def objections(text: str) -> Counter[str]:
    """The objection sentences of ``text`` by the one objection reader
    (``paper.vocab.objects``), compared whole, casefolded and without the full stop."""
    from ..paper import vocab

    return Counter(s.casefold().rstrip(".") for s in _said(text) if vocab.objects(s))


def ledger(before: str, after: str) -> list[str]:
    """The objection ledger of one written answer: its objections must be the
    answer's before the write, no fewer and no more. ``before`` is the answer as
    the firm-rules stage left it, which made the asked adds and removes (and
    ``carry.prove`` holds the stage to them); the write itself adds or drops none."""
    was, now = objections(before), objections(after)
    return [f"dropped: {s}" for s in (was - now)] + [f"added: {s}" for s in (now - was)]


def apply(run: Any, k: int, doc: tg.Document, bodies: dict[str, list[str]], plan: dict[str, Any]) -> None:
    """Document ``k``'s writes made into ``bodies``; a held unit holds the job."""
    parts, asks = _touched_parts(run, k, doc, bodies)
    if not asks:
        return
    packs = _packs(run, k, parts, asks)
    dr = _drafter(run, k)
    got = dr.write_units(
        list(parts.values()),
        _touched(asks),
        packs,
        _corpus(run, k, packs),
        run.limits,
        run.budget.refresh,
        fixed_usd=0.0,
    )
    held = dict(got.held)
    for n in got.written:
        old, new = parts[n].body, got.texts[n][len(parts[n].fixed) :]
        if any(i.act == "answer_from_records" for i in asks[n]) and _lost(old, new):
            held[n] = uw.CHECK_FAILED
        elif ledger(old, new):  # caught here, before anything is filed, never late at the proof
            held[n] = uw.CHECK_FAILED
    if held:
        reason = uw.OVER_CAP if got.limit else next(iter(held.values()))
        what = {uw.OVER_CAP: "the written answers cost more than the job's cap",
                uw.CHECK_FAILED: "the answer written from the records failed its check twice"}.get(reason, "no record to write it from")  # fmt: skip
        raise tg.held(reason, f"{_name(run, k)}: response(s) {', '.join(held)}: {what}")
    by = doc.by_number()
    for n in got.written:
        bodies[n] = blocks(doc, by[n], parts[n], got.texts[n])
        plan["why_changed"].setdefault(n, []).append("email")
