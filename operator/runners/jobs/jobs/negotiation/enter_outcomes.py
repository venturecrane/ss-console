"""What code's decision on one matter's documents becomes: the rows to write, the notices the firm is sent,
the lane's state and the matter's cursor. Pure: the seat plan (``enter_plan``) reads, this decides, the
apply (``enter_apply``) writes.

WHAT EACH ENDING SAYS, AND TO WHOM:

* ENTERED, the other side's: the firm gets its one notice (``notice.compose``, ``notice.acceptance``). Our
  own figure, and a seeded matter's earlier files, are entered with none.
* NOT AN EVENT (``decide.NOT_EVENTS``): an unsent draft, a demand of ours nothing shows was sent, a letter to
  a lienholder. Nothing kept, counted or said.
* REAL, SETTLED, NOT ENTERABLE BY THE TAB'S RULES (ten rows full, a tab the firm keeps, the same amount on
  another date): the firm's "not entered, please check the letter" for the other side's, and SMD.
* ABOUT ANOTHER MATTER: never entered and never told to the firm on this matter. One hold for the matter and
  run, naming every such document, however many were copied over.
* ONE FILE THAT WOULD ENTER ON TWO MATTERS (``Context.twice``), NO ONE CAN TELL WHICH MATTER, or an acceptance
  refused or conditional: held for SMD, the firm told nothing. KNOWN LIMIT: one email saved to two matters in
  different runs, or as files whose bytes differ, is entered on both.
* UNSETTLED (the reads disagree, or a check fails): the document stays NEW and is read again, up to three
  runs (``state.held_key``). After the last, SMD holds it, and the firm gets "not entered" only when two
  reads call it the other side's and about this matter. One on the tab it belongs to by the one rule
  (``place.seen``), or already entered or announced from this document, is that event read again: nothing is
  said. One that rule sends to SMD, or whose plaintiff's tab the reads do not agree on, is SMD's alone.
* COULD NOT BE READ: its own three tries (``attempts.json`` ``<file>``), then the firm and SMD are told.

SMD HEARS OF EVERY EVENT TWO READS NAMED THAT IS NOT ON A TAB in the run that found it, and once, however
often its document is read again (``_Matter.tell``): counted ``events_for_smd``, which the delivered
verdict's proof block carries to the hourly triage with its matter's number (``offer_check.proof``).

A RECORD READ UNDER OTHER INSTRUCTIONS (``named.ASKS``) decides nothing: an old read has no answer to the
questions a row now rests on. Its documents stay NEW, no try is counted, nothing is entered or sent to the
firm, and SMD hears once per document; the next slot reads them again.

An event code settles is decided once per document, so a retry never emails the firm twice: the notices a
document kept new already sent are kept by key (``retrying.json``).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .. import arrivals
from . import decide, joint, named as nm, notice as notice_mod, rows as rows_mod
from . import scan as scan_mod, state as state_mod
from .place import FIRM_EMAIL, TRIAGE, Outcome, Plan, seen

GAVE_UP = "the Operator could not read it after three tries"
NO_TAB = "this file has no Negotiation Details tab"
#: Why an event on a matter with more than one plaintiff is surfaced: the reads did not agree on its tab.
UNNAMED_PLAINTIFF = joint.SPLIT
TWICE = "the same file is saved to two matters and would be entered on both"
#: The key a kept document carries once SMD was told an event of it, or that it was read under old instructions.
_SMD, _STALE = "smd:", "smd:stale"
#: The same for an event the plan entered from it.
_IN = "in:"


@dataclass
class Context:
    state: Path
    firm: decide.Firm
    today: str
    #: ``retrying.json`` as it stood before this run.
    notified: dict[str, Any] = field(default_factory=dict)
    #: The record's reads answered other instructions than this seat decides on (the module docstring).
    stale: bool = False
    #: The files whose same bytes would enter on two matters of this run (``enter_plan.decided``).
    twice: frozenset[str] = frozenset()

    @property
    def attempts(self) -> dict[str, int]:
        got = state_mod.load(self.state / state_mod.ATTEMPTS, {})
        return got if isinstance(got, dict) else {}

    def handled(self, matter_id: str, fid: str) -> list[dict[str, Any]]:
        """The offers the seat's older route already entered or announced from this document while it kept
        it for a retry (``handled.json``, ``state.handled_entry``): the firm was told of these once."""
        got = state_mod.load(self.state / state_mod.HANDLED, {})
        own = (got.get(matter_id) if isinstance(got, dict) else None) or {}
        seen = own.get(fid) if isinstance(own, dict) else None
        return [s for s in seen if isinstance(s, dict)] if isinstance(seen, list) else []


def _event(o: Outcome) -> dict[str, Any]:
    """The event as the firm's notice states it; one two reads did not settle has its amount marked so."""
    amount = o.cents / 100 if o.cents is not None else None
    return {"by": o.party, "kind": o.kind, "amount": amount, "amount_confirmed": o.settled, "date": o.date}


def _key(o: Outcome) -> str:
    return f"{o.file_id}:{o.message}:{o.kind or 'figure'}:{o.cents}"


def _same(a: str, b: str) -> bool:
    """Two keys of one event, whatever kind each read called it."""
    x, y = a.split(":"), b.split(":")
    return len(x) == len(y) and (x[:-2], x[-1]) == (y[:-2], y[-1])


@dataclass
class _Matter:
    """One matter's plan as it is built."""

    ctx: Context
    m: scan_mod.Matter
    multi: bool
    attempts: dict[str, int | None] = field(default_factory=dict)
    groups: list[dict[str, Any]] = field(default_factory=list)
    notices: list[dict[str, Any]] = field(default_factory=list)
    held: list[dict[str, Any]] = field(default_factory=list)
    kept: set[str] = field(default_factory=set)
    sent: dict[str, list[str]] = field(default_factory=dict)
    counts: Counter[str] = field(default_factory=Counter)

    @property
    def matter(self) -> dict[str, Any]:
        return {
            "id": self.m.id,
            "number": str(self.m.row.get("number") or ""),
            "title": str(self.m.row.get("title") or ""),
        }

    def before(self, fid: str) -> list[str]:
        return list(((self.ctx.notified.get(self.m.id) or {}).get("files") or {}).get(fid) or [])

    def said(self, fid: str, key: str) -> bool:
        """Whether this document's event was already sent, in this run or an earlier one."""
        return any(_same(key, k) for k in (*self.before(fid), *self.sent.get(fid, [])))

    def entered(self, o: Outcome) -> bool:
        """An earlier run entered ``o`` from this same document and message: the same amount, or an unsettled ``o``
        with none. A settled one with none may be the message's other event: the tab says (``place.seen``)."""
        if o.settled and o.cents is None:
            return False
        for k in self.before(o.file_id):
            if k.startswith(_IN):
                message, kind, cents = k.rsplit(":", 3)[1:]
                alike = (kind == decide.ACCEPTANCE) == (o.kind == decide.ACCEPTANCE)
                if message == str(o.message) and (cents == str(o.cents) or (o.cents is None and alike)):
                    return True
        return False

    def tell(self, o: Outcome) -> bool:
        """SMD is told of ``o`` in this run; False when it was already."""
        key = _SMD + _key(o)
        if self.said(o.file_id, key):
            return False
        self.sent.setdefault(o.file_id, []).append(key)
        return True

    def notify(self, fid: str, key: str, spec: dict[str, Any], ev: dict[str, Any] | None = None) -> None:
        """One notice to the firm per event: never for a quiet seed, a key this document already sent, or
        an other-side event ``ev`` the older route already announced from this document (a retry it began)."""
        if fid in self.m.quiet or self.said(fid, key):
            return
        if ev is not None and any(state_mod.same_offer(ev, False, s) for s in self.ctx.handled(self.m.id, fid)):
            return
        self.sent.setdefault(fid, []).append(key)
        self.notices.append({**spec, "key": key, "matter": self.matter})

    def surface(self, o: Outcome, meta: dict[str, Any]) -> None:
        """A final surfacing: the firm's "not entered" notice (an other-side event two reads call real),
        and the hold kept for SMD (and for the hourly triage)."""
        ev = _event(o)
        self.counts["events_surfaced"] += 1
        if o.channel == FIRM_EMAIL and o.side == "theirs":
            rec = {"event": ev, "status": "not_entered", "reason": o.reason}
            text = notice_mod.acceptance(self.matter, meta, ev, rec) if ev["kind"] == decide.ACCEPTANCE else None
            text = text or notice_mod.compose(self.matter, meta, rec)
            self.notify(o.file_id, _key(o), {"type": "fixed", "status": "not_entered", "text": text}, ev)
        self.hold(o.file_id, meta["name"], {k: ev[k] for k in ("by", "kind", "amount", "date")}, o)

    def hold(self, fid: str, name: str, event: dict[str, Any], o: Outcome, **more: Any) -> None:
        """One hold for SMD (``held.json``), counted for the run's proof block unless SMD was told of it."""
        self.counts["events_for_smd"] += self.tell(o)
        self.held.append(
            {
                "matter_id": self.m.id,
                "matter_number": self.matter["number"],
                "file_id": fid,
                "file": name,
                **event,
                "reason": o.reason,
                "channel": o.channel or "triage",
                "held_by": "code",
                "retry": False,
                **more,
            }
        )

    def elsewhere(self, found: list[tuple[Outcome, str]]) -> None:
        """Every event on this matter about another one: one hold, naming each document once."""
        found = [(o, name) for o, name in found if self.tell(o)]
        if not found:
            return
        first, name = found[0]
        files = list(dict.fromkeys(o.file_id for o, _ in found))
        self.counts["events_surfaced"] += len(found)
        self.counts["events_for_smd"] += 1
        event = {"by": "", "kind": nm.ANOTHER, "amount": None, "date": None}
        self.hold(first.file_id, name, event, first, files=files)

    def enter(self, o: Outcome, meta: dict[str, Any], tab: dict[str, Any], is_joint: bool) -> None:
        """A row code entered on ``tab``: its group's entry (one group per file and tab, so each tab keeps
        its own row numbers), and its notice when it is the other side's."""
        pidx = int(tab.get("plaintiff_index") or 0)
        key = f"{self.m.id}:{o.file_id}:{pidx}"
        group = next((g for g in self.groups if g["key"] == key), None)
        if group is None:
            first = not any(g["pidx"] == pidx for g in self.groups)
            details = rows_mod.details_for(tab, self.ctx.today) if first else ""
            group = {"key": key, "file_id": o.file_id, "pidx": pidx, "details": details, "entries": []}
            self.groups.append(group)
        fields = dict(o.fields)
        if is_joint and "note" in fields:
            fields["note"] = joint.joint_note(str(fields["note"]), rows_mod.NOTE_MAX)
        group["entries"].append({"row": o.row, "fields": fields})
        plaintiff = "" if not self.multi else "all plaintiffs" if is_joint else str(tab.get("name") or "")
        entry = len(group["entries"]) - 1
        if o.file_id in self.m.quiet:
            self.counts["seed_offers_entered"] += 1
        base = {"group": key, "entry": entry, "doc": meta, "plaintiff": plaintiff}
        if o.kind == decide.ACCEPTANCE:
            party = {
                "by": o.party,
                "kind": o.kind,
                "answers_date": o.answers_date,
                "demand_on_tab": o.demand_on_tab,
            }
            self.notify(o.file_id, _key(o), {**base, "type": "acceptance", "event": party})
        elif o.side == "theirs" and o.kind in rows_mod.NOTICE_KINDS:
            ev = _event(o)
            self.notify(o.file_id, _key(o), {**base, "type": "offer", "event": ev}, ev)
        self.sent.setdefault(o.file_id, []).append(_IN + _key(o))


def _retry(pm: _Matter, fid: str, outs: list[Outcome]) -> list[Outcome]:
    """The three-run retry of a document with an unsettled event: the outcomes final now."""
    key = state_mod.held_key(fid)
    # Tries counted under older instructions are dropped, never carried on.
    pm.attempts |= {k: None for k in pm.ctx.attempts if state_mod.held_file(k) == fid}
    surfaced = [o for o in outs if o.status == "surfaced" and (o.settled or not pm.said(fid, _key(o)))]
    unsettled = [o for o in surfaced if not o.settled]
    n = int(pm.ctx.attempts.get(key) or 0) + 1
    if not unsettled or n >= scan_mod.MAX_ATTEMPTS:
        pm.attempts[key] = None
        return surfaced
    pm.attempts[key] = n
    pm.kept.add(fid)
    pm.counts["events_for_smd"] += sum(pm.tell(o) for o in unsettled if o.votes >= decide.VOTES)
    return [o for o in surfaced if o.settled]


def _failed(pm: _Matter, fid: str, meta: dict[str, Any]) -> None:
    pm.counts["docs_failed"] += 1
    n = int(pm.ctx.attempts.get(fid) or 0) + 1
    if n < scan_mod.MAX_ATTEMPTS:
        pm.attempts[fid] = n
        pm.kept.add(fid)
        return
    pm.attempts[fid] = None
    rec = {"unread": True, "status": "not_entered", "reason": GAVE_UP}
    text = notice_mod.compose(pm.matter, meta, rec)
    pm.notify(fid, f"{fid}:gave_up", {"type": "fixed", "status": "not_entered", "text": text})
    pm.hold(fid, meta["name"], {"by": "", "kind": "unread", "amount": None, "date": None},
            Outcome("surfaced", fid, 0, GAVE_UP, kind="unread"))  # fmt: skip


def _no_tab(o: Outcome) -> Outcome:
    if o.status == "enter":
        o.status, o.reason, o.channel = "surfaced", NO_TAB, FIRM_EMAIL if o.side == "theirs" else "triage"
    return o


def _again(plan: Plan, o: Outcome) -> None:
    """An event the reads left unsettled, asked of its tab by the one rule: there already, or for SMD alone."""
    found = seen(plan, o) if o.status == "surfaced" and not o.settled else None
    if found and not found[1]:
        o.status = "already_present"
    elif found and found[2] == TRIAGE:
        o.channel = TRIAGE


def _decided(
    pm: _Matter, tabs: list[dict[str, Any]], by_fid: dict[str, dict[str, Any]], docs: dict[str, decide.Doc]
) -> tuple[list[Outcome], dict[int, tuple[dict[str, Any], bool]]]:
    """Every event decided, in decide order, and for each one placed the tab it goes on and whether it is
    joint. One tab: every event on it. Several: each event two of the three reads place on a tab (``joint``)
    is decided on that tab's own plan; one they do not agree on is surfaced for SMD, never entered."""
    ctx, ordered = pm.ctx, sorted(tabs, key=lambda t: int(t.get("plaintiff_index") or 0))
    batch = decide.judge_batch(
        list(docs.values()), {fid: decide.named_from_json(by_fid[fid]["reads"]) for fid in docs}, ctx.firm
    )
    for _doc, j in batch.judged:
        o = j.outcome
        if (j.enter or not o.settled) and pm.entered(o):
            j.enter, o.status = False, "already_present"
        elif j.enter and o.file_id in ctx.twice:
            j.enter = False
            o.status, o.reason, o.channel, o.stop = "surfaced", TWICE, "triage", "two_matters"
    if len(ordered) < 2:
        tab = ordered[0] if ordered else {}
        plan, outs = batch.on(tab)
        outs = [o if ordered else _no_tab(o) for o in outs]
        for o in outs:
            _again(plan, o)
        return outs, {id(o): (tab, False) for o in outs}
    routed = {fid: joint.routes(by_fid[fid]["reads"], ordered) for fid in docs}

    def route(o: Outcome) -> joint.Route:
        return routed[o.file_id].get(o.message) or joint.Route(None)

    left = [j.outcome for _doc, j in batch.judged if not j.enter]
    outcomes = list(left)
    where: dict[int, tuple[dict[str, Any], bool]] = {}
    for tab in ordered:
        # One plan per tab: its own events and the joint ones it holds are placed together, so no two rows of
        # one tab are given the same row.
        pidx = int(tab.get("plaintiff_index") or 0)
        plan, outs = batch.on(tab, lambda j, pidx=pidx: j.enter and route(j.outcome).pidx == pidx)
        outcomes += outs
        where.update({id(o): (tab, route(o).joint) for o in outs})
        for o in left:
            if route(o).pidx == pidx:
                _again(plan, o)
    for o in left:
        if not o.settled and route(o).pidx is None:
            o.channel = TRIAGE  # as for a settled one below: no tab says whether it is already there
    for _doc, j in batch.judged:
        if j.enter and route(j.outcome).pidx is None:
            split = {"status": "surfaced", "reason": UNNAMED_PLAINTIFF, "channel": "triage", "settled": False}
            outcomes.append(replace(j.outcome, **split))
    return outcomes, where


def matter_plan(
    ctx: Context, m: scan_mod.Matter, tabs: list[dict[str, Any]], rm: dict[str, Any], docs: dict[str, decide.Doc]
) -> dict[str, Any]:
    """One matter's writes, notices, state and cursor (JSON)."""
    pm = _Matter(ctx, m, len(tabs) > 1)
    pm.counts["matters_seeded"] += int(m.seed)
    by_fid = {d["file_id"]: d for d in rm["docs"]}
    if ctx.stale:
        pm.kept |= set(by_fid)
        fresh = [fid for fid in by_fid if _STALE not in pm.before(fid)]
        pm.sent |= {fid: [_STALE] for fid in fresh}
        pm.counts["events_for_smd"] += len(fresh)
        pm.counts["docs_read_again"] += len(by_fid)
        return {**_finish(pm, rm), "outcomes": []}
    outcomes, where = _decided(pm, tabs, by_fid, docs)
    listed = {str(f["id"]): f for f in m.files}
    elsewhere: list[tuple[Outcome, str]] = []
    # Oldest saved first, as ``decide.judge_batch`` placed them: a file's rows are written before a later one's.
    for fid in sorted(by_fid, key=lambda f: (str(scan_mod.doc_of(listed[f])["saved"]), f)):
        meta = {k: v for k, v in scan_mod.doc_of(listed[fid]).items() if k in ("name", "ext")}
        if fid not in docs:
            _failed(pm, fid, meta)
            continue
        pm.counts["docs_read"] += 1
        pm.attempts[fid] = None
        outs = [o for o in outcomes if o.file_id == fid]
        for o in outs:
            if o.status == "enter":
                tab, is_joint = where[id(o)]
                pm.enter(o, meta, tab, is_joint)
        for o in _retry(pm, fid, outs):
            if o.stop == nm.ANOTHER:
                elsewhere.append((o, meta["name"]))
            else:
                pm.surface(o, meta)
    pm.elsewhere(elsewhere)
    return {**_finish(pm, rm), "outcomes": [o.to_json() for o in outcomes]}


def _finish(pm: _Matter, rm: dict[str, Any]) -> dict[str, Any]:
    """The matter's cursor, its quiet files, its retry record and the files it did not read."""
    m = pm.m
    read = {d["file_id"] for d in rm["docs"]}
    past_cap = {str(f["id"]) for f in m.named} - read
    kept = pm.kept | past_cap
    base = m.prior if m.prior is not None else arrivals.manifest_of(m.seeded)
    live = arrivals.manifest_of(m.files)
    rows = [{"id": fid, "modified": stamp} for fid, stamp in live.items() if fid not in kept]
    rows += [{"id": fid, "modified": base[fid]} for fid in sorted(kept) if fid in base]
    files = {fid: sorted({*pm.before(fid), *pm.sent.get(fid, [])}) for fid in sorted(pm.kept)}
    not_read = sorted({str(f["id"]) for f in m.unnamed} - read)
    return {
        "matter": pm.matter,
        "groups": pm.groups,
        "notices": pm.notices,
        "held": pm.held,
        "attempts": pm.attempts,
        "cursor": rows,
        "quiet": sorted(m.quiet & kept),
        "retrying": {"number": pm.matter["number"], "title": pm.matter["title"], "files": files} if files else None,
        "not_read": not_read,
        "counts": dict(pm.counts),
    }


__all__ = ["GAVE_UP", "NO_TAB", "UNNAMED_PLAINTIFF", "Context", "matter_plan"]
