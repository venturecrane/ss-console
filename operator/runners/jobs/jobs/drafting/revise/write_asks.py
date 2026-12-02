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
  (``scope.json``, ``extracted.jsonl``, its privilege wall and exhibit plan),
  copied once from that job's data dir into the unit's ``records/``. The
  delivering job's workdir is wiped on the lane's schedule (``retention``); a
  write whose records are gone, or whose set type reads nothing in scope,
  holds before any write is paid: :func:`precheck`, run at the end of
  ``revise-values`` for every document, so one answerable and one unreadable
  response file nothing and pay for nothing.
* **Price.** The writer prices its worst case through the job's own limits
  with ``fixed_usd=0.0``: the change job's ``_project`` reserved
  ``FIXED_USD`` already. Over the cap it calls nothing and holds ``over_cap``.
* **The one hold.** A unit held by the writer (``unread``, ``over_cap``,
  ``check_failed``) ends the job ``held_for_smd`` with that reason: nothing
  filed, the firm told nothing new. Never words of the matter in the reason.
* **Adds keep what was there.** ``answer_from_records`` adds: every sentence
  the answer had, other than an attorney marker the writer fills, must still
  be in it, or the write is a ``check_failed`` hold (``carry``'s add rule,
  with the marker exception it does not have).
"""

from __future__ import annotations

import re
import shutil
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
    """Unit ``k``'s copy of its delivering job's records, made once; None when
    that job's data dir no longer has them."""
    d = run._udir(k) / RECORDS_DIR
    if all((d / n).is_file() for n in NEEDED):
        return d
    prior = str(run.units[k].get("prior_job_id") or run.revise.get("prior_job_id") or "")
    src = Path(run.job.job_dir).parent / prior / "data"
    if not prior or not all((src / n).is_file() for n in NEEDED):
        return None
    d.mkdir(parents=True, exist_ok=True)
    for n in RECORD_FILES:
        if (src / n).is_file():
            shutil.copyfile(src / n, d / n)
    return d


def part(doc: tg.Document, r: tg.Response, cur: list[str]) -> uw.Part | None:
    """Response ``r`` as the writer's unit: its heading fixed, its words after.
    None when an inline heading's label and words do not separate."""
    head = doc.blocks[r.head]
    if not r.inline:
        fixed = head + "\n\n"
        return uw.Part(r.number, fixed + "\n\n".join(cur), fixed)
    m = _LABEL.match(cur[0]) if cur else None
    if m is None:
        return None
    return uw.Part(r.number, "\n\n".join(cur), m.group(0))


def blocks(r: tg.Response, p: uw.Part, text: str) -> list[str]:
    """The written unit as the response's editable blocks (``Response.editable``)."""
    words = text[len(p.fixed) :] if not r.inline else text
    out = [b.strip() for b in re.split(r"\n[ \t]*\n", words) if b.strip()]
    if r.inline and out and not out[0].startswith(p.fixed.rstrip()):
        out[0] = p.fixed + out[0]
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


def _packs(run: Any, k: int, parts: dict[str, uw.Part], asks: dict[str, list[Instruction]]) -> dict[str, Any]:
    """Each touched response's records (None when its change needs none), or
    the job's hold before anything is paid."""
    st = str(run._ujson(k, "base.json")["set_type"])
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
    """Every document's writes have their records, before any write is paid."""
    read = br_read(run)
    for k in run._scoped():
        if not _asks(read, k):
            continue
        doc = tg.read((run._udir(k) / "base.md").read_text(encoding="utf-8"), run._hint(k))
        parts, asks = _touched_parts(run, k, doc, {})
        _packs(run, k, parts, asks)


def _lost(old: str, new: str) -> bool:
    """``carry``'s add rule with the marker exception: a sentence of the answer
    (not a marker) is gone from the written one."""
    return bool(carry._mode_problem("add", _MARKER.sub("", old), _MARKER.sub("", new)))


def apply(run: Any, k: int, doc: tg.Document, bodies: dict[str, list[str]], plan: dict[str, Any]) -> None:
    """Document ``k``'s writes made into ``bodies``; a held unit holds the job."""
    parts, asks = _touched_parts(run, k, doc, bodies)
    if not asks:
        return
    packs = _packs(run, k, parts, asks)
    from ..finish import writer

    st = run._hint(k) or str(run._ujson(k, "base.json")["set_type"])
    dr = writer(run, run._udir(k) / WRITE_DIR, "", st, [], 1)
    corpus = "\n\n".join(p.text for p in packs.values() if p is not None)
    touched = {n: _told(ins) for n, ins in asks.items()}
    got = dr.write_units(list(parts.values()), touched, packs, corpus, run.limits, run.budget.refresh, fixed_usd=0.0)
    held = dict(got.held)
    for n in got.written:
        if any(i.act == "answer_from_records" for i in asks[n]) and _lost(
            parts[n].body, got.texts[n][len(parts[n].fixed) :]
        ):
            held[n] = uw.CHECK_FAILED
    if held:
        reason = uw.OVER_CAP if got.limit else next(iter(held.values()))
        what = {uw.OVER_CAP: "the written answers cost more than the job's cap",
                uw.CHECK_FAILED: "the answer written from the records failed its check twice"}.get(reason, "no record to write it from")  # fmt: skip
        raise tg.held(reason, f"{_name(run, k)}: response(s) {', '.join(held)}: {what}")
    by = doc.by_number()
    for n in got.written:
        bodies[n] = blocks(by[n], parts[n], got.texts[n])
        plan["why_changed"].setdefault(n, []).append("email")
