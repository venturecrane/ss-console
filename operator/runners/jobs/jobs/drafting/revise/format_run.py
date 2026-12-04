"""A change of formatting only, made in the filed file and filed as its new
version, proven to change no word.

WHY (2026-12-03). The firm asks, in a filed document's thread, for its
formatting alone ("make the margins 1 inch and use 12-point; it can go past 2
pages", "double-space it"). The revision lane read every such request as a
wording change and a person made it by hand. A formatting change needs no
model to write anything: code makes it on the elements it names, in the file
the firm has, and proves that every word, tab and break is where it was.

The graph, for a request ``format_ask`` decides is formatting-only (every
runner's first stage, ``revise-ask``)::

    revise-ask -> destination -> revise-base (each filed document by id, its
      version pinned; refused up front, nothing filed: a base that is not a
      Word package, tracked changes or comments, margins on pleading paper,
      a formatting ask no key makes, a page allowance alone)
      -> revise-format (per document: the keys made IN the file
      (``inplace.edit_layout``), the XML proven unchanged beyond them
      (``xmlproof``), every word proven the same (``words``), each key read
      back (``checks.check_docx``), the pages counted before and after)
      -> manifest -> file (``versions.file_versions``: compare-and-stop and
      read-back by id; in a set, every document proven before the first upload)

The attorney notes are not filed again: a formatting change has nothing to
note. The reply names each change in his words and the page counts.

PAGES. Counted before and after (``page_limits.convert``). His limit ``none``
accepts growth; a number the change exceeds holds with the count, nothing
filed; no limit asked and more pages: filed, the reply says so. A count that
cannot be taken never meets a limit.

WHERE IT RUNS. Only where its lane key (:data:`KEY`) is proven on the seat, or
in a proof run; elsewhere ``revise-ask`` is not run at all and the revision
walks exactly as it did. The runner marks the envelope ``format_only`` when
it takes this path (``lane_proof.lane_key``).

VALUES, NOT A RUN (2026-12-03). ``walk_format`` takes :class:`Inputs` and
returns :class:`Result`, so a job that filed any Word document (a demand
letter among them) reuses the stage; the drafting runners call it through
``walk_run``. ``body="letter"`` lays body keys on a letter's text from its
salutation to its closing; the firm's tables keep their own type, and keep
their place on the page when the margins move (``table_place``).
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ... import proof_mode
from ...demand import deliver
from ...firmbase import xmlproof
from ..outcome import DraftingFailed, DraftingHold, Verdict
from ..verify.items import parse_json
from . import checks, fetch_filed, filed as filed_mod, format_ask as fa, format_keys as fk, inplace, layout as lay
from . import set_units as su, versions, words

KEY = "document-drafter.revise_format"
ASK = "format-ask.json"
STATE = "format_only"
DIR = "format"
STAGES = ("revise-ask", "destination", "revise-base", "revise-format", "manifest")
MAX_TOKENS = 2000
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
#: Word's tracked-change marks: a base carrying one is refused up front.
TRACKED = frozenset(f"{_W}{t}" for t in ("ins", "del", "moveFrom", "moveTo"))
UNSUPPORTED = "revise_format_unsupported"
UNPLACED = "revise_format_unplaced"


# ---- where it runs, and the decision -----------------------------------------------------------
def proven(run_dir: Path | None = None) -> bool:
    """The format-only path may run on this seat: a proof run, or its key proven."""
    from ... import lane_proof, seat_layout

    if proof_mode.active():
        return True
    return lane_proof.load(Path(run_dir or seat_layout.JOBS_RUN)).is_proven(KEY)


def mark_envelope(job_dir: Path) -> None:
    """The job's envelope says ``format_only``, so ``lane_proof.lane_key``
    reads this path's key for the proof result. Never raises."""
    p = Path(job_dir) / "envelope.json"
    try:
        env = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(env, dict) and env.get(STATE) is not True:
            tmp = p.with_name(f".{p.name}.tmp")
            tmp.write_text(json.dumps({**env, STATE: True}, indent=1), encoding="utf-8")
            tmp.replace(p)
    except (OSError, ValueError):
        pass


def _read(run: Any) -> None:
    """The ``revise-ask`` stage: the request read once for formatting (one
    retry), or not at all when it uses no formatting word ($0)."""
    req = run.job.request_text
    if not fa.worth_asking(req):
        run._write(ASK, {"asked": False, STATE: False})
        return
    rate = float(run.firm.data["budget"]["usd_per_million_chars"])
    chars = 2 * (len(fa.SYSTEM) + len(fa.user(req)) + MAX_TOKENS * 4)
    run.limits.check_before_paid(
        projected_usd=chars / 1_000_000 * rate, spent_usd=run.budget.refresh(), stage="the formatting read"
    )
    ask = run._ask(run.firm.model("audit"))
    problems: list[str] | None = None
    for _ in range(2):
        raw = parse_json(ask("revise-ask", fa.SYSTEM, fa.user(req, problems), MAX_TOKENS))
        try:
            got = fa.validate(raw, req)
        except fa.FormatAskError as exc:
            problems = exc.problems
            continue
        only = fa.format_only(got, req)
        resid = fa.residue_problems(fa.residue(req, got.items))
        run._write(ASK, {"asked": True, STATE: only, "ask": got.to_dict(), "residue": resid})
        return
    run._write(ASK, {"asked": True, STATE: False, "refused": problems or []})


def taken(run: Any) -> bool:
    """Run ``revise-ask`` where this path may run; True when the request is
    formatting-only. Where it may not, nothing runs and nothing is written, so
    the revision walks byte for byte as before."""
    if not run._is_done("revise-ask"):
        started = any(isinstance(v, dict) and v.get("status") == "done" for v in run._state().values())
        if started or not proven():  # a job already walking keeps its path; an unproven seat never asks
            return False
    run._stage("revise-ask", lambda: _read(run))
    if not run._json(ASK).get(STATE):
        return False
    run._put(STATE, True)
    mark_envelope(run.job.job_dir)
    return True


def current(run: Any) -> str:
    st = run._state()
    return next((s for s in STAGES if st.get(s, {}).get("status") != "done"), "file")


def _ask_of(run: Any) -> fa.FormatAsk:
    return fa.FormatAsk.from_dict(run._json(ASK)["ask"])


# ---- the stage's inputs and result, as values ------------------------------------------------
#: Where the body text is: after the first heading, a letter's salutation to closing, or whichever it reads as.
BODIES = ("auto", "headings", "letter")
PLAN = "format-plan.json"


@dataclass(frozen=True)
class Inputs:
    """What a formatting-only change needs, as values.

    ``files``: [{role, file_id, name, sha256}], each with its own ``folder_id``
    and ``key`` when it has one (a set's documents). ``ask``: the asked layout,
    each item in his words (``format_ask``). ``body``: one of :data:`BODIES`.
    ``stage`` runs one named stage once (the drafting runner's checkpointed
    ``_stage``; a marker file in ``data`` when None); ``after_base`` runs once
    every base is read; ``before_upload`` gets the plan before the first upload
    (a set's every-document-read-again check)."""

    seat: Any
    matter_id: str
    folder_id: str
    files: tuple[dict[str, Any], ...]
    request: str
    data: Path
    log: Callable[[str], None]
    ask: fa.FormatAsk
    body: str = "auto"
    cls: str = "mediation_brief"
    size_pt: float = 12.0
    sets: bool = False
    revise_of: str = ""
    stage: Callable[[str, Callable[[], Any]], None] | None = None
    after_base: Callable[[], None] | None = None
    before_upload: Callable[[list[dict[str, Any]]], None] | None = None


@dataclass
class Result:
    """``outcome``: delivered, held, failed, or the proof run's. ``proof``
    carries ``file_id`` per file and review ``code_only``; ``lines`` are the
    reply's. ``error`` is the hold or failure as raised, for a caller that re-raises."""

    outcome: str
    reason: str = ""
    folder_id: str = ""
    files: list[dict[str, Any]] = field(default_factory=list)
    proof: dict[str, Any] = field(default_factory=dict)
    lines: list[str] = field(default_factory=list)
    error: Exception | None = None


def _write(data: Path, name: str, obj: Any) -> None:
    tmp = data / f".{name}.tmp"
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    tmp.replace(data / name)


def _json(data: Path, name: str) -> Any:
    return json.loads((data / name).read_text(encoding="utf-8"))


def _marker_stage(data: Path) -> Callable[[str, Callable[[], Any]], None]:
    """A stage run once, its name kept in ``format-stages.json`` when it ends."""

    def stage(name: str, fn: Callable[[], Any]) -> None:
        p = data / "format-stages.json"
        done = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []
        if name not in done:
            fn()
            _write(data, p.name, [*done, name])

    return stage


# ---- the walk ----------------------------------------------------------------------------------
def walk_format(inp: Inputs) -> Result:
    """Each document's formatting changed in its filed file and filed as its
    new version, or held with nothing filed. Resumes from ``inp.data``."""
    if inp.body not in BODIES:
        raise ValueError(f"body must be one of {BODIES}, not {inp.body!r}")
    inp.data.mkdir(parents=True, exist_ok=True)
    stage = inp.stage or _marker_stage(inp.data)
    try:
        if not (inp.data / PLAN).is_file():
            stage("revise-base", lambda: _base(inp))
            if inp.after_base:
                inp.after_base()
            stage("revise-format", lambda: _format(inp))
            stage("manifest", lambda: _manifest(inp))
        return _file(inp)
    except DraftingHold as exc:
        return Result("held", str(exc), inp.folder_id, error=exc)
    except DraftingFailed as exc:
        return Result("failed", str(exc), inp.folder_id, error=exc)


def inputs(run: Any) -> Inputs:
    """A drafting revision's inputs: its filed documents, its read ask, its checkpoints."""
    sets = "units" in run.revise
    return Inputs(
        seat=run.seat, matter_id=run.job.file_to_id, folder_id=run.revise["folder_id"], files=tuple(targets(run)),
        request=run.job.request_text, data=run.data, log=run.log, ask=_ask_of(run), cls=run.cls,
        size_pt=float(run._fmt().get("size_pt") or 12), sets=sets, revise_of=run.revise["prior_job_id"],
        stage=run._stage, after_base=run._close_request, before_upload=run._base_moved if sets else None,
    )  # fmt: skip


def walk_run(run: Any) -> Verdict:
    """The drafting runners' adapter: the stage walked, its hold or failure raised as it was."""
    run._stage("destination", run._destination)
    res = walk_format(inputs(run))
    if res.error is not None:
        raise res.error
    if res.outcome != "delivered":
        return Verdict(res.outcome, stage="file", files=res.files)
    return Verdict("delivered", stage="file", folder_id=res.folder_id, files=res.files, proof=res.proof)


def _dir(data: Path, i: int) -> Path:
    d = data / DIR / f"{i:02d}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def targets(run: Any) -> list[dict[str, Any]]:
    """The filed documents the change is made in: the one draft, or each
    document of a set the request names (every one when it names none)."""
    if "units" in run.revise:
        named = su.named_set_types(run.job.request_text)
        return [
            {"key": f"unit-{k}", "role": "draft", "file_id": u["file_id"], "name": u["name"],
             "folder_id": u["folder_id"], "sha256": u.get("sha256") or ""}
            for k, u in enumerate(run.revise["units"])
            if not named or u.get("set_type") in named
        ]  # fmt: skip
    f = run._file_entry("draft") or {}
    return [{"key": "draft", "role": "draft", "file_id": f["file_id"], "name": f["name"],
             "folder_id": run.revise["folder_id"], "sha256": f.get("sha256") or ""}]  # fmt: skip


#: The broker's own prefixes for a revision that files nothing (``workspace_broker/delivered_matter.py``
#: ``_UNCHANGED`` / ``_SETS_UNCHANGED``): the reply then says why in his words.
UNCHANGED = "revise_unchanged: no new version was filed, because nothing in the brief would change: "
SETS_UNCHANGED = "revise_unchanged: no new versions were filed, because no filed set would change: "


def unchanged(why: str, *, sets: bool = False) -> DraftingHold:
    return DraftingHold(((SETS_UNCHANGED if sets else UNCHANGED) + why)[:480])


def upfront(ask: fa.FormatAsk, *, sets: bool = False) -> None:
    """What holds before any download: an ask no key makes, or a page allowance alone."""
    unknown = [i.quote for i in ask.items if i.kind == "format_unknown"]
    if unknown:
        said = "; ".join(f'"{q}"' for q in unknown)
        raise DraftingHold(f"{UNSUPPORTED}: {said}: no formatting change code makes; nothing was filed"[:480])
    if not fk.edits(ask.layout()):
        said = "; ".join(f'"{i.quote}"' for i in ask.items)
        raise unchanged(f"{said} asks for no change to how it reads", sets=sets)


def _version(inp: Inputs, file_id: str) -> str:
    return str((inp.seat.file_meta(inp.matter_id, file_id) or {}).get("versionId") or "")


def _fetch(inp: Inputs, t: dict[str, Any], dest: Path) -> str:
    """The file as it is now, its version read on both sides of the download."""
    for _ in range(2):
        before = _version(inp, t["file_id"])
        fetch_filed.fetch(inp.seat, inp.matter_id, t["file_id"], dest, t["name"])
        if before and before == _version(inp, t["file_id"]):
            return before
    raise DraftingFailed(f"stage_unfinished: revise-base: {t['name']} kept changing while it was read")


def unsupported(blob: bytes, layout: dict[str, Any]) -> str | None:
    """Why a base cannot take a format-only change, or None."""
    if not blob.startswith(fetch_filed.ZIP):
        return "it is not a Word file (.docx)"
    try:
        z = zipfile.ZipFile(io.BytesIO(blob))
        names = z.namelist()
    except zipfile.BadZipFile:
        return "it is not a Word file (.docx) that opens"
    if any(n.startswith("word/comments") for n in names):
        return "it carries comments"
    from lxml import etree

    for n in names:
        if n.startswith("word/") and n.endswith(".xml"):
            if any(el.tag in TRACKED for el in etree.fromstring(z.read(n)).iter()):
                return "it carries tracked changes"
    if fk.margins(layout) and lay.paper_of(blob) == "pleading":
        return "it is on pleading paper, whose numbered lines new page margins would move"
    return None


def _base(inp: Inputs) -> None:
    upfront(inp.ask, sets=inp.sets)
    got = []
    for i, f in enumerate(inp.files):
        t = {"key": f"file-{i}", "role": "draft", **f, "folder_id": f.get("folder_id") or inp.folder_id}
        dest = _dir(inp.data, i) / "filed.docx"
        version = _fetch(inp, t, dest)
        why = unsupported(dest.read_bytes(), inp.ask.layout())
        if why:
            raise DraftingHold(f"{UNSUPPORTED}: {t['name']}: {why}; nothing was filed"[:480])
        got.append({**t, "base_version": version, "base_sha256": fetch_filed.matter_sha(dest)})
    if not got:
        raise unchanged("the request names no set this thread filed", sets=inp.sets)
    _write(inp.data, "format-base.json", {"targets": got})


# ---- the change, made and proven ---------------------------------------------------------------
def measure_pages(docx_path: Path, work: Path) -> int | None:
    """The document's page count as LibreOffice lays it out, or None when it cannot be counted."""
    from .. import page_limits

    work.mkdir(parents=True, exist_ok=True)
    try:
        pdf = page_limits.convert(docx_path, work)
        import pymupdf

        with pymupdf.open(str(pdf)) as doc:
            return int(doc.page_count)
    except Exception:  # noqa: BLE001 - an uncounted page is None, and None never meets a limit
        return None


def _skip(path: Path, layout: dict[str, Any]) -> int:
    """The caption's tables, which a chart key never touches (as ``run.py`` counts them)."""
    if not any(k.startswith("table_") for k in layout):
        return 0
    from . import prior, sections as sec

    return len(sec.tables(sec.split(prior.docx_to_md(path))[0].body))


def _relative(ask: fa.FormatAsk) -> dict[str, str]:
    return {k: str(i.relative) for i in ask.items if i.kind == "layout" and i.relative for k in i.layout}


def _to_make(path: Path, keys: dict[str, Any], rel: dict[str, str], how: tuple[str, float, bool]) -> dict[str, Any]:
    """The keys the file does not already meet; a relative ask's only when it
    goes beyond the file's own value. ``how``: (class, body type size, letter)."""
    cls, size, letter = how
    skip = _skip(path, keys)
    out = {}
    for k, v in keys.items():
        if k in rel:
            have = filed_mod.value(path, k)
            if have is None:
                raise DraftingHold(f"{UNSUPPORTED}: {path.name}: more or less {k} asks a value the file does not show")
            if not (float(v) > have if rel[k] == "more" else float(v) < have):
                continue
        if checks.check_docx(path, {k: v}, size, skip, cls, letter=letter):
            out[k] = v
    return out


def proof(ed: Any, before: Any, blob: bytes, out_blob: bytes) -> list[str]:
    """Where the changed file differs from the filed one beyond what its keys
    name, part by part, and every word that moved; empty is the proof."""
    lost = xmlproof.prove_body(ed, before, blob, out_blob)
    lost += [f"{n} changed, and no ask names it" for n in xmlproof.parts_differ(blob, out_blob)]
    return lost + [f"a word changed: {w}" for w in words.same_words(blob, out_blob)]


def make_one(filed: Path, out: Path, ask: fa.FormatAsk, cls: str, size_pt: float, body: str = "auto") -> dict[str, Any]:
    """The change made in ``filed``, saved to ``out``, proven and read back, its
    pages counted: the same for the seat and the $0 rehearsal. ``out`` "" in the
    record when the file already reads as asked. ``body``: one of :data:`BODIES`."""
    import docx

    blob = filed.read_bytes()
    doc = docx.Document(str(filed))
    letter = body == "letter" or (body == "auto" and filed_mod.is_letter(doc))
    body_keys = [k for k in fk.edits(ask.layout()) if k not in fk.MARGIN_KEYS]
    if body_keys and not letter and not filed_mod.has_headings(doc):
        # Neither a heading nor a salutation marks where its body begins: never a guess.
        raise DraftingHold(f"{UNPLACED}: {out.name}: no heading or salutation marks where its body begins, so "
                           f"{', '.join(body_keys)} has nothing to lay on; nothing was filed"[:480])  # fmt: skip
    keys = _to_make(filed, fk.edits(ask.layout()), _relative(ask), (cls, size_pt, letter))
    rec: dict[str, Any] = {"made": sorted(keys), "out": "", "letter": letter}
    if not keys:
        return rec
    ed = inplace.open_filed(filed)
    before = inplace.snapshot(ed)
    try:
        inplace.edit_layout(ed, keys, letter=letter)
    except filed_mod.Unplaced as exc:
        raise DraftingHold(f"{UNPLACED}: {out.name}: {exc}; nothing was filed"[:480]) from None
    out_blob = inplace.save(ed, out)
    lost = proof(ed, before, blob, out_blob)
    if lost:
        raise DraftingFailed(f"revise_layout_lost: {out.name}: " + "; ".join(lost)[:400])
    probs = checks.check_docx(out, keys, size_pt, _skip(filed, keys), cls, letter=letter, base=filed)
    if probs:
        raise DraftingFailed(f"revise_unchecked: {out.name}: " + "; ".join(probs)[:400])
    work = out.parent.parent
    pages = (measure_pages(filed, work / "pages-before"), measure_pages(out, work / "pages-after"))
    return {**rec, "out": str(out), "sha256": fetch_filed.matter_sha(out), "bytes": len(out_blob),
            "pages_before": pages[0], "pages_after": pages[1]}  # fmt: skip


def _make(inp: Inputs, i: int, t: dict[str, Any]) -> dict[str, Any]:
    """Document ``i``'s change, made in its file, proven and read back."""
    d = _dir(inp.data, i)
    rec = make_one(d / "filed.docx", d / "out" / t["name"], inp.ask, inp.cls, inp.size_pt, inp.body)
    return {"key": t["key"], "name": t["name"], **rec}


def pages_held(name: str, limit: Any, rec: dict[str, Any]) -> None:
    """A page limit he set that the change does not keep, or cannot be shown to keep."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not rec.get("out"):
        return
    after = rec.get("pages_after")
    if after is None:
        raise DraftingHold(
            f"{UNSUPPORTED}: {name}: its pages could not be counted, so the {limit}-page limit asked cannot be "
            "shown kept; nothing was filed"
        )
    if after > limit:
        raise DraftingHold(
            f"{UNSUPPORTED}: {name}: the change makes it {after} pages, over the {limit} asked; nothing was filed"
        )


def _format(inp: Inputs) -> None:
    """Every document's change made and proven before anything is filed: all or nothing."""
    limit = inp.ask.layout().get(fk.PAGE_LIMIT)
    recs = []
    for i, t in enumerate(_json(inp.data, "format-base.json")["targets"]):
        rec = _make(inp, i, t)
        pages_held(t["name"], limit, rec)
        recs.append(rec)
    if not any(r["out"] for r in recs):
        said = "; ".join(f'"{i.quote}"' for i in inp.ask.items if fk.edits(i.layout))
        raise unchanged(f"it already reads as asked: {said}", sets=inp.sets)
    _write(inp.data, "format-render.json", {"documents": recs})


# ---- filing ------------------------------------------------------------------------------------
def _manifest(inp: Inputs) -> None:
    bases = {t["key"]: t for t in _json(inp.data, "format-base.json")["targets"]}
    plan = []
    for r in _json(inp.data, "format-render.json")["documents"]:
        if not r["out"]:
            continue
        b = bases[r["key"]]
        plan.append(
            {"key": r["key"], "role": b["role"], "file_id": b["file_id"], "folder_id": b["folder_id"],
             "name": b["name"], "local_path": r["out"], "sha256": r["sha256"], "bytes": r["bytes"],
             "base_sha256": b["base_sha256"], "base_version": b["base_version"]}
        )  # fmt: skip
    deliver.write_manifest(deliver.out_dir(inp.data), "", [(p["role"], Path(p["local_path"])) for p in plan])
    _write(inp.data, PLAN, {"plan": plan})


def reply_lines(inp: Inputs) -> list[str]:
    """The reply's lines, by code: each change in his words, then the pages."""
    docs = _json(inp.data, "format-render.json")["documents"]
    made = {k for r in docs for k in r["made"]}
    out = [f'"{i.quote}": made.' for i in inp.ask.items if set(fk.edits(i.layout)) & made]
    out += [f'"{i.quote}": already how it read; left as it was.' for i in inp.ask.items
            if fk.edits(i.layout) and not set(fk.edits(i.layout)) & made]  # fmt: skip
    asked_pages = fk.PAGE_LIMIT in inp.ask.layout()
    for r in docs:
        was, now = r.get("pages_before"), r.get("pages_after")
        if r["out"] and was is not None and now is not None and (asked_pages or now != was):
            head = f'"{r["name"]}": ' if len(docs) > 1 else ""
            out.append(f"{head}{now} page{'s' * (now != 1)} now; it was {was}.")
    return out


def _file(inp: Inputs) -> Result:
    plan = _json(inp.data, PLAN)["plan"]
    files = [{"name": p["name"], "size": p["bytes"], "role": p["role"]} for p in plan]
    lines = reply_lines(inp)
    if proof_mode.active():
        return Result(proof_mode.OUTCOME, folder_id=inp.folder_id, files=files, lines=lines)
    if inp.before_upload:
        inp.before_upload(plan)  # a set: every document read again by id before the first upload
    proven_files: list[dict[str, Any]] = []
    for folder in dict.fromkeys(p["folder_id"] for p in plan):
        group = [p for p in plan if p["folder_id"] == folder]
        proven_files += versions.file_versions(inp.seat, inp.matter_id, group, inp.data, inp.log, folder_id=folder)
    proof = {
        "readback": "confirmed",
        "folder_id": inp.folder_id,
        "files": proven_files,
        "review": "code_only",
        "mode": "revise",
        STATE: True,
        "revise_of": inp.revise_of,
        "changes": lines,
        # The reply's lines, read by the broker under its formatting lead (``drafting_lane`` forwards them).
        "format_lines": list(lines),
    }
    return Result("delivered", "", inp.folder_id, files, proof, lines)


# ---- a request that mixes formatting with wording ---------------------------------------------
def unmade_lines(run: Any) -> list[str]:
    """A set's notes, when the request also asked for formatting with its
    wording: each formatting ask named as not made, never dropped silently."""
    p = run.data / ASK
    if not p.is_file():
        return []
    rec = json.loads(p.read_text(encoding="utf-8"))
    if rec.get(STATE) or "ask" not in rec:
        return []
    items = fa.FormatAsk.from_dict(rec["ask"]).items
    return [
        f'- "{i.quote}": not made; a formatting change is made only when it is the whole request.'
        for i in items
        if (i.kind == "layout" and fk.edits(i.layout)) or i.kind == "format_unknown"
    ]


def with_unmade(run: Any, notes: str) -> str:
    """``notes`` with the formatting asks not made named at the end; ``notes``
    exactly as it was when there are none."""
    lines = unmade_lines(run)
    if not lines:
        return notes
    return notes.rstrip() + "\n\n## Formatting asked with the other changes\n\n" + "\n".join(lines) + "\n"


__all__ = [
    "ASK",
    "BODIES",
    "KEY",
    "STAGES",
    "Inputs",
    "Result",
    "current",
    "inputs",
    "mark_envelope",
    "make_one",
    "measure_pages",
    "pages_held",
    "proof",
    "proven",
    "reply_lines",
    "taken",
    "targets",
    "unmade_lines",
    "unsupported",
    "upfront",
    "walk_format",
    "walk_run",
    "with_unmade",
]
