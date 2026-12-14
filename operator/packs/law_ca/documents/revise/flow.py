"""The revision path of the document job (documents/job.py routes ``draft`` and ``check`` here on ``revise``).

No redraft exists on this path. In order:

``draft`` (one paid run): READ each delivered Word file as units (units.py; code, unpaid); PIN the targets
the request names (named.py; one it cannot pin holds the job for SMD under its declared stop, before any
paid work), or, for a request in plain words or about headed prose, LOCATE its asks by one declared read whose
places code checks against the documents' own words (located.py; each change then rewrites only those words);
PROPOSE: one agent run on the request, the pinned parts' current text, the matter and the rules,
which returns changes.json; ADMIT each change against the request (changes.py); APPLY them into the firm's
own files (apply.py) and PROVE nothing else moved (prove.py). An exhibit change is cut by code from the pages
named (exhibits.py) and gets its index line. A request with a FORMATTING word is read by two reads that must
agree (format_reads.py, code's checks in format_decided.py): one that asks for formatting and nothing else gets
each document it is about written again by code in the firm's own formatting, with what it asked on the part
it named, and proven (formatting.py); any other is held for SMD as it always was, the reads its only cost.

``check`` (one paid run, one re-ask): a separate checker sees only each change's part before and after, the
request, the matter and the rules, and gives each a verdict; code adds its own mode check (changes.py). A
failed change is asked for again once, that change alone, and checked again; still failing, the job is held
(``revise_check_failed``) and NOTHING is filed: a revision files all its changes or none.

THE NOTE beside the documents is carried forward: the firm's own "Check before serving" note keeps every
line it had except those about a part this revision changed, which are dropped (they were about the text the
change replaced). A note with no such line is not filed again. On 2026-12-07 the job replaced the firm's note
with a clean one after every revision, losing its points about parts the revision never touched.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from packs.law_ca.discovery import companion
from packs.law_ca.documents import briefs, format_apply, format_check, format_strict, levers, models, prepared
from packs.law_ca.documents import reference, second_look
from packs.law_ca.documents.revise import apply as apply_mod
from packs.law_ca.documents.revise import changes as ch
from packs.law_ca.documents.revise import exhibits, format_pass, formatting, implied, located, named, pairing, prove
from packs.law_ca.documents.revise import units as units_mod
from packs.law_ca.wordxml import WordError, read_xml, spans, text_of, with_xml
from workrunner.api import Ctx, Done, NeedHelp, Outcome

RUN_TIMEOUT_S = 3600
#: Every agent run a revision's step may make, by its call key (job.py DRAFT_RUNS for why): the check step
#: makes the revision itself when its draft step ran on an earlier version ("propose"), checks twice when the
#: first check gives no usable verdict, and asks a failed change once more and checks it again; the propose
#: run is asked once more when code reads a different exhibit pairing from the request (pairing.py).
REVISE_DRAFT_RUNS = ("propose", "propose_again")
REVISE_CHECK_RUNS = ("propose", "propose_again", "check", "check_again", "repropose", "recheck")
#: The declared stops of this path, beside named.STOPS (each in every document kind's kind.toml).
STOPS = (
    *named.STOPS,
    *formatting.STOPS,
    ch.CHANGE_REFUSED,
    ch.CHECK_FAILED,
    ch.UNPROVEN,
    exhibits.STOP_TOO_LARGE,
    exhibits.STOP_NO_SOURCE,
    exhibits.STOP_LABEL_TAKEN,
)
_TEXT_FILES = (".txt", ".md", ".text")


# ---- reading what the firm has ----------------------------------------------------------------------------


def _matter(ctx: Ctx) -> str:
    return str(ctx.inputs()["matter"])


def _delivered_dir(ctx: Ctx) -> Path:
    return Path(str(ctx.read("delivered", {"matter": _matter(ctx)})["path"]))


def delivered_documents(folder: Path) -> dict[str, bytes]:
    """The delivered Word files by name, the firm's note left out (it is carried forward, never revised)."""
    out: dict[str, bytes] = {}
    for p in sorted(folder.iterdir()) if folder.is_dir() else []:
        if p.is_file() and p.suffix.lower() == ".docx" and p.name != companion.NAME:
            out[p.name] = p.read_bytes()
    return out


def read_units(documents: dict[str, bytes]) -> dict[str, Any]:
    """Each delivered document as units; raises UnitsError for one code cannot read."""
    return {name: units_mod.read(data) for name, data in documents.items()}


def _reads(ctx: Ctx, prep: dict[str, Any], *, delivered: bool, cites: set[str] | None = None) -> list[Any]:
    """What a revision's run reads: the rules, the delivered documents (``delivered``), and of the matter the
    prepared set (prepared.py), never the raw folder. ``cites``: a check, handed only the text of the matter
    files the changes cite, never the whole matter again."""
    matter = {"matter": _matter(ctx)}
    out: list[Any] = [{"source": "rules", "query": matter, "as": "rules.txt"}]
    if delivered:
        out.append({"source": "delivered", "query": matter, "as": "delivered"})
    laid = prepared.reads(prep)
    if cites is not None:
        names = {f"{prepared.TEXT}/{c}.txt" for c in cites}
        laid = [r for r in laid if r.get("name") in names]
    return [*out, *laid]


def _work(ctx: Ctx, call_key: str, brief: str, reads: list[Any]) -> dict[str, Any]:
    """One run of the revision path, on the model its step is named to run on (documents/models.py)."""
    return ctx.work(call_key, brief, reads=reads, timeout_s=RUN_TIMEOUT_S, model=models.of(call_key))


def _target_rows(pinned: list[named.Target], docs: dict[str, Any], exhibit: str = "") -> list[dict[str, Any]]:
    """What the propose run is shown for each pinned target: its current text (an append: the last item's; an
    exhibit: the exhibits the firm has and the label code gives a new one)."""
    rows = []
    for t in pinned:
        units = docs[t.file]
        if t.unit == named.EXHIBIT:
            rows.append({"file": t.file, "target": t.unit, "part": "whole", "label": "an exhibit", "text": exhibit})
            continue
        unit = units.unit(t.unit)
        if unit is None:  # an append: shown the last item, whose parts the new one takes
            last = units.items()[-1]
            parts = apply_mod.writable_parts(units, last.id)
            text = "\n".join(f"[{p}] {last.parts.get(p, '')}" for p in parts)
            rows.append(
                {"file": t.file, "target": t.unit, "part": "whole", "label": f"new item after {last.id}", "text": text}
            )
            continue
        text = unit.parts.get(t.part) if t.part in unit.parts else unit.parts.get("whole", "")
        rows.append({"file": t.file, "target": t.unit, "part": t.part, "label": unit.label, "text": text or ""})
    return rows


def exhibit_note(
    pinned: list[named.Target], folder: Path, exhibits_allowed: bool, came: dict[str, Any]
) -> str | NeedHelp:
    """What the propose run is told about exhibits, "" when the request asks for none; or the hold."""
    if not any(t.unit == named.EXHIBIT for t in pinned):
        return ""
    if not exhibits_allowed:
        return NeedHelp(named.NOT_PINNED, tried="the request asks for an exhibit, and this kind carries none")
    document = next(t.file for t in pinned if t.unit == named.EXHIBIT)
    planned = implied.plan(folder, came, document)
    return planned if isinstance(planned, NeedHelp) else implied.plan_text(*planned)


def _json_reply(ctx: Ctx, reply: dict[str, Any], name: str) -> Any:
    ref = next((f for f in reply.get("files") or [] if f.get("name") == name), None)
    if ref is None:
        return None
    try:
        return json.loads(ctx.kept(ref))
    except (ValueError, UnicodeDecodeError):
        return None


# ---- the matter's text, for a value a change cites ----------------------------------------------------------


def cited_text(ctx: Ctx):
    """file name -> that matter file's text, or None when it is not on the matter or code cannot read it.
    A Word or text file is read here; any other (a PDF) through the Doorway's ``file_text`` read when it
    serves one."""
    try:
        folder = Path(str(ctx.read("matter_files", {"matter": _matter(ctx)})["path"]))
    except Exception:  # noqa: BLE001 - no matter folder: nothing cited can be confirmed
        folder = None
    cache: dict[str, str | None] = {}

    def read(file: str) -> str | None:
        if file in cache:
            return cache[file]
        got: str | None = None
        path = (folder / file) if folder is not None and "/" not in file and file not in ("", ".", "..") else None
        if path is not None and path.is_file():
            if path.suffix.lower() == ".docx":
                try:
                    got = text_of(read_xml(path.read_bytes()))
                except WordError:
                    got = None
            elif path.suffix.lower() in _TEXT_FILES:
                got = path.read_text(encoding="utf-8", errors="replace")
            else:
                try:
                    found = ctx.read("file_text", {"matter": _matter(ctx), "file": file})
                    got = (
                        str(found["text"]) if "text" in found else Path(str(found["path"])).read_text(encoding="utf-8")
                    )
                except Exception:  # noqa: BLE001 - no text read served for this file: unconfirmed
                    got = None
        cache[file] = got
        return got

    return read


# ---- the steps ------------------------------------------------------------------------------------------------


def draft(ctx: Ctx, kind_dir: Path, exhibits_allowed: bool) -> Outcome:
    ask = str(ctx.inputs()["ask"])
    folder = _delivered_dir(ctx)
    documents = delivered_documents(folder)
    try:
        docs = read_units(documents)
    except units_mod.UnitsError as exc:
        return NeedHelp(named.NOT_PINNED, tried=f"a delivered document cannot be read as parts: {exc}"[:300])
    if named._FORMATTING.search(ask):  # read by two reads that must agree (format_reads.py), never by patterns
        return format_pass.by_reads(ctx, kind_dir, documents, docs, ask)
    found = _pinned(ctx, ask, docs)
    if isinstance(found, NeedHelp):
        return found
    every, asks, spent = found
    pinned, _formats = format_pass.split(every)
    note = "" if asks else exhibit_note(pinned, folder, exhibits_allowed, exhibits.deliveries(ctx, _matter(ctx)))
    if isinstance(note, NeedHelp):
        return note
    whole = any(t.may_keep for t in pinned)
    rows = located.rows(asks, docs) if asks else _target_rows(pinned, docs, note)
    exhibits_allowed = exhibits_allowed and not asks  # a located ask rewrites words; an exhibit is named
    brief = briefs.propose(ask=ask, targets=rows, exhibits=exhibits_allowed, whole=whole)
    brief = second_look.with_note(brief, ctx.second_note())  # a second agent's note, if any
    prep = prepared.build(ctx)  # the matter read once for this revision: every run of it reads this set
    reply = _work(ctx, "propose", brief, _reads(ctx, prep, delivered=True))
    if not reply.get("ok"):
        return NeedHelp("work_failed", tried=str(reply.get("error_code") or "failed"))
    raw = _json_reply(ctx, reply, "changes.json")
    admitted = _admitted(ctx, raw, docs, pinned, exhibits_allowed, asks)
    if isinstance(admitted, ch.Refused) and admitted.reask:
        # One re-ask, the whole reply, for what the run can correct (an exhibit's pairing with its responses).
        again: list[dict[str, object]] = [{"file": "", "target": "exhibit", "part": "whole", "why": admitted.why}]
        brief = briefs.propose(ask=ask, targets=rows, exhibits=exhibits_allowed, again=again, whole=whole)
        brief = second_look.with_note(brief, ctx.second_note())  # a second agent's note, if any
        reply = _work(ctx, "propose_again", brief, _reads(ctx, prep, delivered=True))
        if not reply.get("ok"):
            return NeedHelp("work_failed", tried=str(reply.get("error_code") or "failed"))
        admitted = _admitted(ctx, _json_reply(ctx, reply, "changes.json"), docs, pinned, exhibits_allowed, asks)
    if isinstance(admitted, ch.Refused):
        ctx.save({"refused": admitted.why})
        return NeedHelp(admitted.code, tried=admitted.why[:300])
    built = build(ctx, kind_dir, admitted, documents, folder)
    if isinstance(built, NeedHelp):
        return built
    built["pinned"] = [{"file": t.file, "unit": t.unit, "part": t.part, "may_keep": t.may_keep} for t in every]
    if asks:
        built["located"] = located.as_json(asks)
    built["usage_micros"] = reply.get("usage_micros", 0) + spent
    built["prepared"] = prep
    return Done(built)


def _pinned(ctx: Ctx, ask: str, docs: dict[str, Any]) -> tuple[list[named.Target], list[located.Ask], int] | NeedHelp:
    """(the targets, the located asks or [], what locating spent): code's pin (named.py), or, for a request in
    plain words or on headed prose, the asks a declared read located and code checked (located.py)."""
    locate, every, stop = located.wanted(ask, docs)
    if not locate:
        return NeedHelp(stop.code, tried=stop.why[:300]) if stop is not None else (every, [], 0)
    try:
        asks, spent = located.run(ctx, ask, docs)
        located.holds_pins(asks, every)
    except located.Unlocated as exc:
        return NeedHelp(named.NOT_PINNED, tried=exc.why[:300])
    return located.targets(asks), asks, spent


def _admitted(
    ctx: Ctx,
    raw: Any,
    docs: dict[str, Any],
    pinned: list[named.Target],
    exhibits_allowed: bool,
    asks: list[located.Ask] | None = None,
) -> list[ch.Proposed] | ch.Refused:
    ask = str(ctx.inputs()["ask"])
    try:
        proposed = ch.parse(raw)
        admitted = located.admit(proposed, ask, docs, asks) if asks else ch.admit(proposed, ask, docs, pinned)
        if not exhibits_allowed and any(p.kind == "exhibit_add" for p in admitted):
            raise ch.Refused(ch.CHANGE_REFUSED, "this kind of document carries no exhibits")
    except ch.Refused as exc:
        return exc
    return admitted


def _number(target: str) -> int:
    tail = target.split(":", 1)[1] if ":" in target else ""
    return int(tail) if tail.isdigit() else 0


def write_proven(data: bytes, edits: list[apply_mod.Change], appends: list[apply_mod.Change]) -> bytes:
    """The document with every change in it, proven: the edits in one pass, then each appended item on its
    own, in number order, each step proven against the one before (prove.py admits one appended item at a
    time, after a plainly numbered last item). Raises ApplyError or Unproven."""
    now = data
    if edits:
        after = apply_mod.apply(now, edits)
        prove.prove(now, after, edits)
        now = after
    for add in sorted(appends, key=lambda c: _number(c.target)):
        after = apply_mod.apply(now, [add])
        prove.prove(now, after, [add])
        now = after
    return now


def _now_of(units: Any, written: Any, removed: set[str]) -> dict[str, Any]:
    """Each delivered unit's unit in the written file, by its delivered id: after a removed paragraph, a later
    paragraph's id moves up by one (prove.py proved the two line up)."""
    if not removed:  # no id moved (an appended item is matched by its own id)
        return {u.id: written.unit(u.id) for u in units.units}
    kept = [u for u in units.units if u.id not in removed]
    return {b.id: a for b, a in zip(kept, written.units)}


def _rows(mine: list[ch.Proposed], changes: list[apply_mod.Change], units: Any, after: bytes) -> list[dict[str, Any]]:
    """Each change as the check reads it: its part before, and as the written document now says it."""
    written = units_mod.read(after)
    now_of = _now_of(units, written, {c.target for c in changes if c.kind == "remove_unit"})
    rows = []
    for p, c in zip(mine, changes):
        now = now_of.get(p.target)
        whole = c.kind in ("append_item", "remove_unit")
        text = str(now.parts.get(c.part, "")) if now is not None and not whole else ch.after_text(p, c)
        row = {**ch.as_json(p), "id": p.n, "before": ch.before_text(p, units), "after": text}
        if p.kind == "append_item":  # the item it follows: words a new item may take from it
            row["context"] = "\n".join(str(v) for v in units.items()[-1].parts.values())
        rows.append(row)
    return rows


def _document(
    ctx: Ctx,
    name: str,
    data: bytes,
    units: Any,
    mine: list[ch.Proposed],
    extra: list[str],
    ref: reference.Reference | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]] | NeedHelp:
    """One delivered document with its changes written, proven and kept; (None, []) when none touch it."""
    changes = [ch.compose(p, units) for p in mine]
    edits = [c for c in changes if c.kind != "append_item"]
    if extra:
        index = implied.index_change(units, name, extra)
        if isinstance(index, NeedHelp):
            return index
        edits.append(index)
    appends = [c for c in changes if c.kind == "append_item"]
    counts = implied.stated_counts(units, len(appends))
    if isinstance(counts, NeedHelp):
        return counts
    edits += counts
    if not edits and not appends:
        return None, []
    try:
        after = write_proven(data, edits, appends)
    except apply_mod.ApplyError as exc:
        return NeedHelp(ch.UNPROVEN, tried=f"{name}: {exc.code}: {exc.why}"[:300])
    except prove.Unproven as exc:
        return NeedHelp(ch.UNPROVEN, tried=f"{name}: {exc.code}: {exc.why}"[:300])
    held = implied.set_checks(name, units, after, len(appends))
    if held is not None:
        return held
    filed = format_apply.revised(after, ref)  # the words are proven above; this moves formatting alone
    if isinstance(filed, str):
        return NeedHelp(format_check.CODE, tried=f"{name}: {filed}"[:300])
    return {**dict(ctx.keep(name, filed)), "revises": name}, _rows(mine, changes, units, after)


def build(
    ctx: Ctx,
    kind_dir: Path,
    admitted: list[ch.Proposed],
    documents: dict[str, bytes],
    folder: Path,
) -> dict[str, Any] | NeedHelp:
    """Every admitted change written into the firm's files and proven, each file kept; or the hold."""
    docs = read_units(documents)
    ask = str(ctx.inputs()["ask"])
    exhibit_changes = [p for p in admitted if p.kind == "exhibit_add" and not pairing.is_new(p.raw)]
    exhibit_changes += pairing.ordered([p for p in admitted if p.kind == "exhibit_add" and pairing.is_new(p.raw)], ask)
    came = exhibits.deliveries(ctx, _matter(ctx))
    made = implied.cut(ctx, exhibit_changes, folder, docs, came)
    if isinstance(made, NeedHelp):
        return made
    made_exhibits, touched, index_lines, known = made
    out_docs: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    pools = format_pass.copied(ctx, kind_dir)
    fallback: list[dict[str, Any]] = []
    for name, data in documents.items():
        mine = [p for p in admitted if p.file == name and p.kind != "exhibit_add"]
        role = came.get(name, {}).get("role")
        # A set itself, copied from the examples of its own kind of set; never its index of exhibits or the
        # firm's note. One whose kind the firm has no example of is left to the format check, and recorded.
        ref = None if role or not name.lower().endswith(".docx") or pools is None else pools.of(data)
        if ref is not None and ref.lib is None:
            fallback.append({"file": name, "code": format_strict.NO_EXAMPLE_OF_ITS_TYPE})
        one = _document(ctx, name, data, docs[name], mine, index_lines.get(name) or [], ref)
        if isinstance(one, NeedHelp):
            return one
        doc, its_rows = one
        if doc is not None:
            out_docs.append({**doc, "role": role} if role == "exhibit_index" else doc)
            rows += its_rows
    unknown = implied.unknown_label(rows, known) or implied.misnamed(admitted, folder, ask, came)
    if unknown:
        return NeedHelp(ch.CHANGE_REFUSED, tried=unknown[:300])
    for e in made_exhibits:
        out_docs.append({k: e[k] for k in ("name", "sha256", "size", "revises", "beside") if k in e})
    rows += implied.exhibit_rows(exhibit_changes, made_exhibits, docs)
    return {
        "revision": True,
        "result": {"documents": [{"file": d["name"]} for d in out_docs]},
        "documents": out_docs,
        "changes": rows,
        # For the rehearsal report: each document proven to have moved nowhere but its changes, and the
        # delivered exhibits a change touched.
        "proof": [{"file": d["name"], "proven": True} for d in out_docs if d["name"] in documents],
        "touched": touched,
        # The documents of a held kind no example of their own kind of set wrote or checked (format_strict).
        **({"format_fallback": fallback} if fallback else {}),
    }


def _failures(
    ctx: Ctx,
    call_key: str,
    ask: str,
    rows: list[dict[str, Any]],
    prep: dict[str, Any],
    asks: list[located.Ask] | None = None,
) -> list[dict[str, Any]] | None:
    """Each change that fails, with why (the checker's verdict or code's mode check); None when the check run
    gave no usable verdict for every change.

    A located revision (``asks``) is also judged whole: code read where its asks are, but not that every ask is
    one (located.py), so the check gives the request a verdict too, and a request asking for something no change
    makes fails it (a row with ``request``), on every full check. The other asks a located change makes are code's
    (located.quotes_at), shown to the checker and counted by code's facts check as the request's words."""
    if not rows:
        return []
    also = {
        (str(r["file"]), str(r["target"])): [
            q for q in located.quotes_at(asks or [], str(r["file"]), str(r["target"])) if q != r["quote"]
        ]
        for r in rows
    }
    whole = bool(asks) and call_key in ("check", "check_again")
    shown = [{**r, "also": also[(str(r["file"]), str(r["target"]))]} for r in rows]
    brief = briefs.check_changes(ask=ask, changes=shown, whole=whole)
    opened = [r["exhibit_file"] for r in rows if r.get("exhibit_file")]
    # Only the files the changes cite, unless the firm's switch says the whole set (check_scope: full).
    cites = None if levers.full_check(ctx) else {str(c) for r in rows for c in r.get("cites") or []}
    reply = _work(ctx, call_key, brief, _reads(ctx, prep, delivered=False, cites=cites) + opened)
    raw = _json_reply(ctx, reply, "check.json") if reply.get("ok") else None
    verdicts = ch.verdicts(raw, (r["id"] for r in rows))
    request = ch.request_verdict(raw) if whole else {"verdict": "complete", "say": ""}
    if verdicts is None or request is None:
        return None
    cited = cited_text(ctx)
    docs = read_units(delivered_documents(_delivered_dir(ctx)))
    ordinary = ch.openers(*(str(v) for u in docs.values() for unit in u.units for v in unit.parts.values()))
    failed = []
    for r in rows:
        p = ch.from_json(r)
        context = str(r.get("context") or "")
        why = (
            ch.mode_problem(
                p, str(r["before"]), str(r["after"]), cited, context, ordinary, also[(str(r["file"]), str(r["target"]))]
            )
            if p.kind != "exhibit_add"
            else ""
        )
        got = verdicts[r["id"]]
        if not why and r.get("exhibit_file") and not got["say"].strip():
            # Whether a new exhibit IS what the request names is judged from its pages, never assumed.
            why = "the check did not say what the exhibit's pages show"
        if not why and got["verdict"] != "met":
            why = f"the check found it {got['verdict'].replace('_', ' ')}" + (f": {got['say']}" if got["say"] else "")
        if why:
            failed.append({"id": r["id"], "file": r["file"], "target": r["target"], "part": r["part"], "why": why})
    if request["verdict"] != "complete":
        failed.append({"request": True, "why": request["say"] or "the request asks for something no change makes"})
    return failed


def check(ctx: Ctx, kind_dir: Path, exhibits_allowed: bool) -> Outcome:
    drafted = ctx.result_of("draft")
    if not isinstance(drafted, dict) or not drafted.get("revision"):
        # A revision whose draft step ran on an earlier version of the kind (the old redraft): its result is
        # no set of changes. The firm's files are read fresh, so it is made on this path here, once.
        again = draft(ctx, kind_dir, exhibits_allowed)
        if not isinstance(again, Done):
            return again
        drafted = again.result
    ask = str(ctx.inputs()["ask"])
    prep = prepared.of_job(ctx, drafted)
    drafted = {**drafted, "prepared": prep}
    asks = located.from_json(drafted.get("located"))
    failed = _failures(ctx, "check", ask, drafted["changes"], prep, asks)
    if failed is None:
        failed = _failures(ctx, "check_again", ask, drafted["changes"], prep, asks)
        if failed is None:
            return NeedHelp(ch.CHECK_FAILED, tried="the check gave no verdict for every change, twice")
    missing = [f for f in failed if f.get("request")]
    if missing:  # an ask no change makes: a partial revision is never filed as the whole
        return NeedHelp(ch.CHECK_FAILED, tried=f"the request is not all made: {missing[0]['why']}"[:300])
    reasked = False
    if failed:
        again = reask(ctx, kind_dir, exhibits_allowed, drafted, failed)
        if isinstance(again, NeedHelp):
            return again
        drafted, reasked = again, True
    note = carried_note(ctx, drafted["changes"])
    documents = list(drafted["documents"]) + ([note] if note else [])
    return Done({**drafted, "documents": documents, "findings": [], "noted": [], "revised": reasked})


def reask(
    ctx: Ctx, kind_dir: Path, exhibits_allowed: bool, drafted: dict[str, Any], failed: list[dict[str, Any]]
) -> dict[str, Any] | NeedHelp:
    """The failed changes asked for once more, those alone; all the changes written again from the firm's files
    and the new ones checked again. Any still failing holds the job: nothing is filed."""
    ask = str(ctx.inputs()["ask"])
    folder = _delivered_dir(ctx)
    documents = delivered_documents(folder)
    docs = read_units(documents)
    pinned, _formats = format_pass.split(
        [
            named.Target(t["file"], t["unit"], t["part"], may_keep=bool(t.get("may_keep")))
            for t in drafted.get("pinned") or []
        ]
    )
    wanted = {(f["file"], f["target"]) for f in failed}
    asks = located.from_json(drafted.get("located"))
    note = "" if asks else exhibit_note(pinned, folder, exhibits_allowed, exhibits.deliveries(ctx, _matter(ctx)))
    if isinstance(note, NeedHelp):
        return note
    every = located.rows(asks, docs) if asks else _target_rows(pinned, docs, note)
    targets = [r for r in every if (r["file"], r["target"]) in wanted]
    whole = any(t.may_keep for t in pinned)
    brief = briefs.propose(ask=ask, targets=targets, exhibits=exhibits_allowed and not asks, again=failed, whole=whole)
    brief = second_look.with_note(brief, ctx.second_note())  # a second agent's note, if any
    prep = prepared.of_job(ctx, drafted)
    reply = _work(ctx, "repropose", brief, _reads(ctx, prep, delivered=True))
    if not reply.get("ok"):
        return NeedHelp("work_failed", tried=str(reply.get("error_code") or "failed"))
    kept = [ch.from_json(r) for r in drafted["changes"] if (r["file"], r["target"]) not in wanted]
    try:
        new = [p for p in ch.parse(_json_reply(ctx, reply, "changes.json"))]
        if {(p.file, p.target) for p in new} != wanted:
            raise ch.Refused(ch.CHANGE_REFUSED, "the re-asked reply changes other parts than the ones refused")
        top = max((p.n for p in kept), default=0)
        new = [ch.Proposed(**{**p.__dict__, "n": top + i}) for i, p in enumerate(new, 1)]
        admitted = located.admit(kept + new, ask, docs, asks) if asks else ch.admit(kept + new, ask, docs, pinned)
    except ch.Refused as exc:
        return NeedHelp(exc.code, tried=exc.why[:300])
    built = build(ctx, kind_dir, admitted, documents, folder)
    if isinstance(built, NeedHelp):
        return built
    renewed = [r for r in built["changes"] if (r["file"], r["target"]) in wanted]
    still = _failures(ctx, "recheck", ask, renewed, prep, asks)
    if still is None or still:
        why = "no usable verdict" if still is None else "; ".join(f"{f['target']}: {f['why']}" for f in still)
        return NeedHelp(ch.CHECK_FAILED, tried=f"after its one re-ask: {why}"[:300])
    return {
        **built,
        "pinned": drafted.get("pinned"),
        **({"located": drafted["located"]} if asks else {}),
        "usage_micros": drafted.get("usage_micros", 0),
        "prepared": prep,
    }


# ---- the note, carried forward ---------------------------------------------------------------------------------

_REQUEST_LINE = re.compile(r"^\s*Request\s+(\S+?)\s*:")
_BOLD = re.compile(r"<w:b(?:\s+w:val=\"(?:1|true|on)\")?\s*/>")


def carry_note(note: bytes, changed: dict[str, set[str]]) -> bytes | None:
    """The firm's note without its lines about the items this revision changed (``changed``: document name ->
    item numbers); a document heading left with no line under it goes with them. None when nothing is dropped:
    the note stays as the firm has it, never filed again."""
    xml = read_xml(note)
    paras = spans(xml, "w:p")
    bold = [bool(_BOLD.search(xml[sp.start : sp.end])) for sp in paras]
    texts = [text_of(xml[sp.start : sp.end]).strip() for sp in paras]
    drop: set[int] = set()
    under: dict[int, list[int]] = {}  # a document heading -> the lines under it
    heading: int | None = None
    for i, text in enumerate(texts):
        if bold[i]:
            heading = i
            under[i] = []
            continue
        if heading is None:
            continue
        under[heading].append(i)
        m = _REQUEST_LINE.match(text)
        if m and m.group(1).rstrip(".") in changed.get(texts[heading], set()):
            drop.add(i)
    if not drop:
        return None
    # A heading whose every line goes, goes with them (the title has the lead under it, which stays).
    drop |= {h for h, lines in under.items() if lines and set(lines) <= drop}
    out, at = [], 0
    for i in sorted(drop):
        out.append(xml[at : paras[i].start])
        at = paras[i].end
    out.append(xml[at:])
    return with_xml(note, "".join(out))


def carried_note(ctx: Ctx, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The firm's note carried forward as a new version of it, or None when it has no line to drop."""
    path = _delivered_dir(ctx) / companion.NAME
    if not path.is_file():
        return None
    changed: dict[str, set[str]] = {}
    for r in rows:
        if str(r.get("target", "")).startswith("item:"):
            changed.setdefault(str(r["file"]), set()).add(str(r["target"]).split(":", 1)[1])
    try:
        data = carry_note(path.read_bytes(), changed)
    except WordError:
        return None
    if data is None:
        return None
    return {**dict(ctx.keep(companion.NAME, data)), "revises": companion.NAME}
