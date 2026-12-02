"""A set revision with the firm's rules applied by the firm-rules stage
(``rulebook``): the path ``ReviseSetRun`` takes when the firm's
``phrase_book`` lists the ``revise`` stage. Off, nothing here runs and the
revision is today's (``rules.py``: quoted words only).

On, per job:

1. the attorney's own instructions read once from his email and checked
   (``instructions.py``); a refusal fails the job, nothing filed;
2. per document in scope, the stage applies the rules in force and those
   instructions (``rulebook.stage.run``), returning the document's markdown and
   which response each rule or instruction was applied to;
3. code then settles the candidate-objection markers a rule or instruction
   names (``markers.py``), writes the facts the attorney stated, per attorney,
   and keeps the Index of Exhibits true to the responses (``index_fix.py``), in
   the document or in its paired index file;
4. each document is edited paragraph by paragraph in the filed file and proven
   (``carry.prove``): only responses a rule, instruction, marker or fact
   names change, each within its ask's mode, every other part as filed;
5. the notes say per document what changed and why, and what was left and
   why (``notes_book.py``), and when the delivery carries attorney notes they
   are filed as a new version too.

Every model answer goes through the job's doorway, so the $0 rehearsal replays
the same calls from recordings.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ... import firm_wording
from ...demand import deliver
from .. import served
from ..outcome import DraftingFailed, DraftingHold
from ..rulebook import book as book_mod, hook as rule_hook, reading as rule_reading, stage as rule_stage
from ..rulebook.types import SET_DOC, Applied, Finding, Instruction, Left, StageDoc, StageJob, StageResult
from ..paper import carry, target as tg
from . import fetch_filed, index_fix, instructions as ins_mod, markers, notes_book, prior as prior_mod
from . import instructions_replay as replay, set_units as su, staff_kept, write_asks

INSTRUCTIONS = "instructions.json"
STAGE_FILE = "stage.json"
INDEX_PLAN = "index-plan.json"
NOTES_DIR = "notes"
#: Why a response changed when the change is a proposed objection taken.
MARKER_SOURCE = "marker"
#: The delivered ending of a request some of whose changes no standard change
#: writes: the rest are made and filed, these are SMD's (``endings``).
LEFT = "revise_item_left"


def on(run: Any) -> bool:
    return rule_hook.enabled(run.firm, "revise")


def book(run: Any) -> Any:
    """The firm's phrase book; a firm that switched the stage on with no
    readable book is our configuration's fault, never a silent old path."""
    try:
        got = book_mod.load(run.firm)
    except (book_mod.BookError, OSError, KeyError) as exc:
        raise DraftingFailed(f"config_missing: the firm's phrase book cannot be read: {exc}"[:300]) from None
    if got is None:
        raise DraftingFailed("config_missing: the revise stage is on and the firm has no phrase book")
    return got


def _job(run: Any) -> StageJob:
    return StageJob(
        data=run.data,
        firm=run.firm,
        ask=run._ask(run.firm.model("audit")),
        log=run.log,
        request_text=str(run.job.request_text or ""),
        mode="revise",
    )


def _docs(run: Any) -> list[ins_mod.Doc]:
    return [
        ins_mod.Doc(f"{k:02d}", run._ujson(k, "base.json")["set_type"], tuple(run._ujson(k, "base.json")["numbers"]))
        for k in run._scoped()
    ]


def _stage_doc(run: Any, k: int, read: ins_mod.Read) -> StageDoc:
    base = run._ujson(k, "base.json")
    return StageDoc(
        key=f"{k:02d}",
        md=(run._udir(k) / "base.md").read_text(encoding="utf-8") + _paired_index(run, k),
        doc_type=base["set_type"],
        hint=run._hint(k),
        instructions=read.instructions.get(f"{k:02d}", ()),
    )


def _paired_index(run: Any, k: int) -> str:
    """The Index of Exhibits of the index file paired with production document
    ``k``, as an index region after its responses, so the stage names exhibit
    letters from it (4 of 7 real requests filed the index as its own file,
    2026-11-23). Only the stage reads it: the filed document is built from its
    own base (``render``), so the region never reaches the file."""
    for j in range(len(run.units)):
        b = run._ujson(j, "base.json") or {}
        if b.get("index") and b.get("paired") == k:
            doc = tg.read((run._udir(j) / "base.md").read_text(encoding="utf-8"))
            if doc.index is not None:
                lines = [doc.blocks[i] for i in doc.index.blocks]
                return "\n" + "\n\n".join(["INDEX OF EXHIBITS", *lines]) + "\n"
    return ""


def _read(run: Any) -> ins_mod.Read:
    return ins_mod.Read.from_dict(run._json(INSTRUCTIONS))


# ---- revise-rules / revise-base / revise-estimate -----------------------------------
def pair_indexes(run: Any) -> None:
    """Each index file paired with the request's one production document."""
    bases = [run._ujson(k, "base.json") for k in range(len(run.units))]
    for k, b in enumerate(bases):
        if not b.get("index"):
            continue
        j, why = index_fix.pair(bases, k)
        if j is None:
            raise DraftingFailed(f"{why}; nothing was filed")
        run._uwrite(k, "base.json", {**b, "paired": j})


def estimate(run: Any) -> int:
    docs = [_stage_doc(run, k, ins_mod.Read({})) for k in run._scoped()]
    asks = ins_mod.plan_chars(str(run.job.request_text or ""), _docs(run), book(run))
    return rule_stage.plan_chars(_job(run), docs) + asks


# ---- revise-values ---------------------------------------------------------------------
def values(run: Any) -> None:
    bk = book(run)
    if not (run.data / INSTRUCTIONS).is_file():
        try:
            got = ins_mod.read(str(run.job.request_text or ""), _docs(run), bk, run._ask(run.firm.model("audit")))
        except ins_mod.InstructionsRefused as exc:
            replay.keep(run.data / replay.REFUSED, str(run.job.request_text or ""), _docs(run), exc)
            got = _doable(exc)
        _structure(run, got)
        run._write(INSTRUCTIONS, got.to_dict())
    read = _read(run)
    write_asks.precheck(run)  # a write with no records holds before the stage or any write is paid
    for k in run._scoped():
        if (run._udir(k) / STAGE_FILE).is_file():
            continue  # a resume: this document went through the stage already
        res = rule_stage.run(_job(run), _stage_doc(run, k, read))
        run._uwrite(k, STAGE_FILE, _result_to(res))


def _doable(exc: ins_mod.InstructionsRefused) -> ins_mod.Read:
    """A request some of whose changes no standard change writes: the changes
    code can make go ahead, and the rest are SMD's (``LEFT``, ``left_reason``).
    A read refused outright, or one with nothing code can make, files nothing."""
    if isinstance(exc, ins_mod.InstructionsLeft):
        _region(exc.read)
        if any(exc.read.instructions.values()) or exc.read.facts:
            return exc.read
        what = "the request asks changes no standard change writes, so none was filed"
    elif any(tg.NOT_IN_FILE in p for p in exc.problems):
        raise tg.held("structure_change", "the request names a response no document in scope has")
    else:
        what = "the instructions in the request could not be read so that every response it names is accounted for"
    raise DraftingFailed(f"revise_unchecked: {what}: {exc}"[:480])


def _region(read: ins_mod.Read) -> None:
    """A change asked of a fixed part of the paper (its caption, signature or
    proof of service): never made by code, never half filed."""
    if any(tg.region_asked(x.quote, x.numbers) for x in read.left):
        raise tg.held("region_change", "the request asks a change to a part of the paper no response holds")


def _structure(run: Any, read: ins_mod.Read) -> None:
    """Each response the request names restates its request as served: a
    file restating it otherwise is not the set the request is about."""
    records = su.prior_records(run.data)
    for k in run._scoped():
        named = [n for i in read.instructions.get(f"{k:02d}", ()) for n in i.numbers]
        named += [f.number for f in read.facts if f.unit == f"{k:02d}"]
        base = run._ujson(k, "base.json")
        text = su.served_text(records, base["name"], base["set_type"]) if named else None
        off = tg.restated_as_served(run._doc(k), served.numbered(text), named) if text else []
        if off:
            raise tg.held("structure_change", f"{base['name']} restates request(s) {', '.join(off)} other than served")


def _left(run: Any) -> tuple[ins_mod.Left, ...]:
    """The changes the request asks that code left for SMD (``_doable``)."""
    return _read(run).left if (run.data / INSTRUCTIONS).is_file() else ()


def left_reason(run: Any) -> str | None:
    """A delivered verdict's reason when changes were left for SMD (``LEFT``):
    their response numbers and why, never the email's words; None otherwise."""
    left = _left(run)
    if not left:
        return None
    said = [
        f"responses {', '.join(x.numbers)} ({x.why})" if x.numbers else f"no response named ({x.why})" for x in left
    ]
    return f"{LEFT}: {len(left)} change(s) the request asks are left for SMD: {'; '.join(said)}"[:480]


def _result_to(res: StageResult) -> dict[str, Any]:
    return {
        "md": res.md,
        "applied": [vars(a) for a in res.applied],
        "left": [vars(x) for x in res.left],
        "findings": [vars(f) for f in res.findings],
        "notes": list(res.notes),
    }


def _written_lines(res: StageResult) -> set[str]:
    """The stage's notes lines for an objection written for this request."""
    mark = "an objection was written for this request"
    return {n for n in res.notes if mark in n and mark in rule_stage.NOTES[rule_stage.WRITTEN]}


def _result_from(raw: dict[str, Any]) -> StageResult:
    return StageResult(
        md=raw["md"],
        applied=tuple(Applied(**a) for a in raw.get("applied") or []),
        left=tuple(Left(**x) for x in raw.get("left") or []),
        findings=tuple(Finding(**f) for f in raw.get("findings") or []),
        notes=tuple(raw.get("notes") or []),
    )


# ---- revise-render ---------------------------------------------------------------------
def _stage_bodies(
    doc: tg.Document, res: StageResult, hint: str | None, why: dict[str, list[str]]
) -> dict[str, list[str]]:
    """The responses the stage changed, each only where it applied something."""
    try:
        got = tg.read(res.md, hint)
    except tg.ResponsesUnread as exc:
        raise su.Refused("revise_layout_lost", f"the firm-rules stage returned a document that does not read: {exc}")
    if got.numbers != doc.numbers:
        raise su.Refused("revise_layout_lost", "the firm-rules stage changed which responses the document has")
    applied: dict[str, list[str]] = {}
    for a in res.applied:
        applied.setdefault(str(a.item), []).append(a.source)
    out: dict[str, list[str]] = {}
    gb = got.by_number()
    for r in doc.responses:
        if tg.plain(doc.text_of(r)) == tg.plain(got.text_of(gb[r.number])):
            continue
        if r.number not in applied:
            raise su.Refused("revise_layout_lost", f"response {r.number} changed with nothing applied to it")
        out[r.number] = [got.blocks[i] for i in gb[r.number].editable]
        why.setdefault(r.number, []).extend(applied[r.number])
    return out


def _standing_grounds(run: Any, bk: Any, set_type: str, planned: str | None = None) -> set[str]:
    """The objection keys the firm's STANDING rules ask for in this kind of
    document, from the stage's own reading of them (``rule-read.json``): a
    rule's one-matter segment ("Response #9: add privacy") never reaches
    another response's marker. A rule the stage did not read names none."""
    # The rules of the set type the plan delivered (the one compose used), else the one read.
    rules = firm_wording.covering(run._rules_in_force(), run.cls, planned or set_type)
    if not rules:
        return set()
    try:
        clauses, grown = rule_reading.read(run.data, rules, bk, None)
    except rule_reading.ReadRefused:
        return set()
    dtype = SET_DOC.get(set_type, "")
    keys: set[str] = set()
    for c in clauses:
        if c.standing and c.act == "add_objection" and dtype in c.doc_types:
            keys |= set(c.keys) | markers.named_by(c.grounds, grown)
    return keys


def _allowed_keys(run: Any, bk: Any, ins: tuple[Instruction, ...], number: str, standing: set[str]) -> set[str]:
    keys = set(standing)
    for i in ins:
        if number in i.numbers and i.act == "add_objection":
            keys |= set(i.keys)
    return keys


def _settle(run: Any, k: int, doc: tg.Document, bodies: dict[str, list[str]], plan: dict[str, Any]) -> None:
    bk, st = book(run), run._ujson(k, "base.json")["set_type"]
    ins = _read(run).instructions.get(f"{k:02d}", ())
    planned = run._hint(k)  # the plan's set type, the one compose used
    standing = _standing_grounds(run, bk, st, planned)
    adopt_own = markers.adopts(firm_wording.covering(run._rules_in_force() or [], run.cls, planned or st))
    for r in doc.responses:
        cur = bodies.get(r.number) or [doc.blocks[i] for i in r.editable]
        if not any(markers.spans(b) for b in cur):
            continue
        allowed = _allowed_keys(run, bk, ins, r.number, standing)
        new, done = markers.settle(r.number, cur, bk, st, allowed, adopt_own)
        for s in done:
            if s.left:
                plan["left"].append([s.number, s.left, s.ground[:80]])
            elif s.among or s.how == markers.OWN:  # which entry a ground matching several took, or the own words
                plan.setdefault("marker_choices", []).append([s.number, s.key, s.how, list(s.among)])
        if new != cur:
            bodies[r.number] = new
            plan["why_changed"].setdefault(r.number, []).append(MARKER_SOURCE)


def _facts(run: Any, k: int, doc: tg.Document, bodies: dict[str, list[str]], plan: dict[str, Any]) -> None:
    by = doc.by_number()
    for f in _read(run).facts:
        if f.unit != f"{k:02d}" or f.number not in by:
            continue
        cur = bodies.get(f.number) or [doc.blocks[i] for i in by[f.number].editable]
        if not cur or tg.plain(f.text) in tg.plain(" ".join(cur)):
            continue
        bodies[f.number] = [*cur[:-1], f"{cur[-1]} {f.text}"]
        plan["facts"].append({"number": f.number, "text": f.text})
        plan["why_changed"].setdefault(f.number, []).append("email")


def _index_target(run: Any, k: int, doc: tg.Document) -> tuple[int, tg.Document] | None:
    if doc.index is not None:
        return k, doc
    for j in range(len(run.units)):
        b = run._ujson(j, "base.json") or {}
        if b.get("index") and b.get("paired") == k:
            return j, tg.read((run._udir(j) / "base.md").read_text(encoding="utf-8"))
    return None


def render(run: Any, k: int) -> dict[str, Any]:
    """Unit ``k`` revised and proven; its plan and record in ``render.json``."""
    d, hint = run._udir(k), run._hint(k)
    base_md = (d / "base.md").read_text(encoding="utf-8")
    doc = tg.read(base_md, hint)
    res = _result_from(run._ujson(k, STAGE_FILE))
    plan: dict[str, Any] = {"why_changed": {}, "facts": [], "left": [], "index_did": []}
    plan["left"] += [[x.item, x.reason, x.source] for x in res.left]
    if k == run._scoped()[0]:  # each response a change was left on, named once in the notes
        plan["left"] += [[n, LEFT, ""] for n in dict.fromkeys(n for x in _left(run) for n in x.numbers)]
    # An objection the firm's book has no sentence for, written for this request (S amendment): named as such.
    plan["written"] = [n for n in res.notes if n in _written_lines(res)]
    try:
        bodies = _stage_bodies(doc, res, hint, plan["why_changed"])
        _settle(run, k, doc, bodies, plan)
        _facts(run, k, doc, bodies, plan)
        write_asks.apply(run, k, doc, bodies, plan)  # answers written from the records (one path, 3b)
        staff_kept.check(run, k, doc, bodies, plan)
        after = tg.read(carry.build(doc, bodies), hint)
        target = _index_target(run, k, doc)
        edits: dict[int, str] = {}
        if target is not None:
            change = index_fix.recompute(target[1], index_fix.produced(doc), index_fix.produced(after))
            plan["index_did"], plan["left"] = list(change.did), plan["left"] + [list(x) for x in change.left]
            if target[0] == k:
                edits = change.edits
            else:
                run._uwrite(target[0], INDEX_PLAN, {"edits": {str(i): t for i, t in change.edits.items()}})
        new_md = carry.build(doc, bodies, edits)
        plan["asks"] = tg.asks(plan["why_changed"], _read(run).instructions.get(f"{k:02d}", ()), plan["facts"])
        rec = carry.prove(
            base_md, d / "filed.docx", new_md, d / "out" / run.units[k]["name"], set(bodies),
            index_ok=bool(edits), cls=run.cls, fmt=run._fmt(), set_type=hint,
            modes={n: tg.mode(set(x)) for n, x in plan["asks"].items()}, revised=_revised(run, k),
        )  # fmt: skip
    except su.Refused as exc:
        raise DraftingFailed(f"{exc.code}: {run.units[k]['name']}: {exc.why}; nothing was filed") from None
    except ValueError as exc:  # the revised paragraphs no longer read as the same numbered responses
        raise DraftingFailed(f"revise_layout_lost: {run.units[k]['name']}: {exc}; nothing was filed"[:480]) from None
    return _finish(run, k, {**plan, **rec})


def render_index(run: Any, k: int) -> dict[str, Any]:
    """An index file: its lines as its paired production document's plan says."""
    d = run._udir(k)
    p = d / INDEX_PLAN
    edits = {int(i): t for i, t in json.loads(p.read_text(encoding="utf-8"))["edits"].items()} if p.is_file() else {}
    base_md = (d / "base.md").read_text(encoding="utf-8")
    try:
        unread = (run._ujson(k, "base.json") or {}).get("unread")
        if edits and unread:
            raise tg.held("unread", f"{run.units[k]['name']}: {unread}")
        new_md = carry.build(tg.read(base_md), {}, edits)
        rec = carry.prove(
            base_md, d / "filed.docx", new_md, d / "out" / run.units[k]["name"], set(),
            index_ok=True, cls=run.cls, fmt=run._fmt(), revised=_revised(run, k),
        )  # fmt: skip
    except su.Refused as exc:
        raise DraftingFailed(f"{exc.code}: {run.units[k]['name']}: {exc.why}; nothing was filed") from None
    did = [f"{len(edits)} line(s) brought into line with the production responses"] if edits else []
    paired = (run._ujson(k, "base.json") or {}).get("paired")
    if isinstance(paired, int):  # its lines follow that document's base (``set_run._stale``)
        rec["paired_base_sha256"] = (run._ujson(paired, "base.json") or {}).get("sha256")
    return _finish(run, k, {"why_changed": {}, "facts": [], "left": [], "index_did": did, **rec})


def _revised(run: Any, k: int) -> tuple[str, ...]:
    """The parts of unit ``k`` holding Word tracked changes (``carry.read_filed``)."""
    return tuple((run._ujson(k, "base.json") or {}).get("revised") or ())


def _finish(run: Any, k: int, rec: dict[str, Any]) -> dict[str, Any]:
    rec["skipped"] = []
    rec["base_sha256"] = (run._ujson(k, "base.json") or {}).get("sha256")  # what it was built on (``set_run._stale``)
    if rec.get("out"):
        blob = Path(rec["out"]).read_bytes()
        rec.update(sha256=hashlib.sha256(blob).hexdigest(), bytes=len(blob))
    run._uwrite(k, "render.json", rec)
    return rec


def render_set(run: Any) -> dict[int, dict[str, Any]]:
    """Every document in scope, then every index file its production document planned."""
    recs = {k: render(run, k) for k in run._scoped()}
    for k in range(len(run.units)):
        if (run._ujson(k, "base.json") or {}).get("index"):
            recs[k] = render_index(run, k)
    if _left(run) and not any(r.get("out") for r in recs.values()):
        # Nothing code made changed a response, and the request asks changes it
        # cannot make: the whole request is SMD's, the firm told nothing.
        raise DraftingFailed(
            "revise_unchecked: the changes code makes changed no response and the rest are left for SMD; "
            "nothing was filed"
        )
    return recs


# ---- notes ---------------------------------------------------------------------------
def notes(run: Any) -> str:
    units = []
    for k, u in enumerate(run.units):
        base = run._ujson(k, "base.json") or {}
        rec: dict[str, Any] = dict(run._ujson(k, "render.json") or {})
        if not base.get("in_scope") and not base.get("index"):
            rec = {"kept": "Not in this request's scope; left as filed."}
        rec["newer_than_delivery"] = bool(base.get("newer_than_delivery"))
        units.append((u["name"], rec))
    rules = run._rules_in_force()
    return notes_book.write("The firm's rules and your instructions, made in the filed responses", units, rules)


def notes_base(run: Any) -> None:
    """The delivery's attorney notes as filed, when the broker names them."""
    n = run.revise.get("notes")
    if not n:
        return
    d = run.data / NOTES_DIR
    d.mkdir(parents=True, exist_ok=True)
    before = run._version(n["file_id"])
    fetch_filed.fetch(run.seat, run.job.file_to_id, n["file_id"], d / "filed.docx", "the attorney notes")
    fetch_filed.word_only(d / "filed.docx", "the attorney notes")
    (d / "prior.md").write_text(prior_mod.notes_md(d / "filed.docx"), encoding="utf-8")
    sha = fetch_filed.matter_sha(d / "filed.docx")
    (d / "base.json").write_text(json.dumps({"version": before, "sha256": sha}), encoding="utf-8")


def notes_plan(run: Any, changes: str) -> dict[str, Any] | None:
    """The attorney notes' new version, ready to file after the documents."""
    n = run.revise.get("notes")
    if not n:
        return None
    d = run.data / NOTES_DIR
    base = json.loads((d / "base.json").read_text(encoding="utf-8"))
    p = run.data / "versions.json"
    sent = (json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}).get("notes", {}).get("sent")
    if not sent and run._version(n["file_id"]) != base["version"]:
        # Checked before the first upload, as the documents are (``set_run._rebase``): staff
        # saved the notes again, so they are read again and their words kept beneath ours.
        notes_base(run)
        base = json.loads((d / "base.json").read_text(encoding="utf-8"))
        if run._version(n["file_id"]) != base["version"]:
            raise DraftingHold(
                f"filing_refused: {n['name']} kept changing while the revision was made; nothing was written"
            )
    md = notes_book.with_prior(changes, (d / "prior.md").read_text(encoding="utf-8"))
    out = deliver.render_plain(md, d / "out", n["name"], str(run.firm.get("firm", "display_name")))
    blob = out.read_bytes()
    return {
        "key": "notes", "role": "attorney_notes", "file_id": n["file_id"], "folder_id": n["folder_id"],
        "name": n["name"], "local_path": str(out), "sha256": hashlib.sha256(blob).hexdigest(), "bytes": len(blob),
        "base_sha256": base["sha256"], "base_version": base["version"],
    }  # fmt: skip


def rebase(run: Any, k: int) -> None:
    """Unit ``k`` after staff saved it again (``set_run._rebase`` has read the
    new version into its base): the firm-rules stage run again on THAT version,
    with the same rules and the same instructions, and the unit rendered and
    proven again; its paired index file follows. A staff save while the change
    was made used to hold the job (2026-12-01, two of the firm's changes): the
    plan was made on the version read, so it is made again on the new one,
    never replayed on it, and the staff's edits stay."""
    base = run._ujson(k, "base.json") or {}
    if base.get("index"):
        # Staff edited the index itself: its saved line edits were worked out
        # on the OLD index, so they are never replayed on this one; the paired
        # production document is rendered again (its stage result kept, no
        # spend), which works the index edits out on the index as it is now.
        p = base.get("paired")
        if isinstance(p, int) and p in run._scoped():
            render(run, p)
        else:
            (run._udir(k) / INDEX_PLAN).unlink(missing_ok=True)
        render_index(run, k)
        return
    if k in run._scoped():
        res = rule_stage.run(_job(run), _stage_doc(run, k, _read(run)))
        run._uwrite(k, STAGE_FILE, _result_to(res))
        render(run, k)
    for j in range(len(run.units)):
        b = run._ujson(j, "base.json") or {}
        if b.get("index") and b.get("paired") == k:
            render_index(run, j)


__all__ = [
    "LEFT",
    "estimate",
    "left_reason",
    "notes",
    "notes_base",
    "notes_plan",
    "on",
    "pair_indexes",
    "rebase",
    "render_set",
    "values",
]
