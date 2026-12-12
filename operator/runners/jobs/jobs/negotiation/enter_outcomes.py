"""What code's decision on one matter's documents becomes: the rows to write, the notices the firm is sent,
the lane's state and the matter's cursor. Pure: the seat plan (``enter_plan``) reads, this decides, the
apply (``enter_apply``) writes.

Kept from the old lane, unchanged:

* THE THREE-RUN RETRY. A document code could not settle an event in (fewer than two reads pass the four
  checks) stays NEW and is read again next run, up to three runs (``attempts.json`` ``held:<file>``, the
  old key). A document the workspace could not fetch or read counts its own three tries
  (``attempts.json`` ``<file>``) and on the last the firm is told it could not be read.
* THE ALERT TO SMD ON A DISPUTED OFFER. An offer of the other side's still unsettled after the last try
  is kept in ``held.json`` and counted (``offers_held_final``): the delivered verdict's proof block
  raises ``review_held``, which pages SMD.
* WHAT THE FIRM IS EMAILED. One notice per new offer of the other side's (``notice.compose``, the same
  words), one per carrier's acceptance entered (``notice.acceptance``), and the "not entered, please
  check the letter" notice for an other-side event two reads call real that code cannot enter. Nothing
  for the firm's own figures; nothing for a seeded matter's earlier files (entered quietly).

New: an event code settles is decided once per document, so a retry never emails the firm twice: the
notices a document kept new already sent are kept by key (``retrying.json``).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import arrivals
from . import decide, joint, messages as msgs, notice as notice_mod, rows as rows_mod
from . import scan as scan_mod, state as state_mod
from .place import FIRM_EMAIL, Outcome

GAVE_UP = "the Operator could not read it after three tries"
NO_TAB = "this file has no Negotiation Details tab"
#: Why an event on a matter with more than one plaintiff is surfaced: the reads did not agree on its tab.
UNNAMED_PLAINTIFF = joint.SPLIT


@dataclass
class Context:
    state: Path
    firm: decide.Firm
    today: str
    #: ``retrying.json`` as it stood before this run.
    notified: dict[str, Any] = field(default_factory=dict)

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


def _event(o: Outcome, rd: dict[str, Any], doc: decide.Doc) -> dict[str, Any]:
    """The event as the firm's notice states it: code's facts when it passed; else what most reads said,
    the amount marked as not confirmed and the date the making message's own."""
    if o.side:
        amount = o.cents / 100 if o.cents is not None else None
        return {"by": o.party, "kind": o.kind, "amount": amount, "amount_confirmed": True, "date": o.date}
    named = [n for r in rd["reads"] for n in r if n.get("message") == o.message]
    kind = Counter(str(n.get("kind")) for n in named).most_common(1)[0][0] if named else "offer"
    amount = Counter(n.get("amount") for n in named if n.get("amount")).most_common(1)
    ms = msgs.split(doc.text, doc.ext)
    sent = ms[o.message].sent if 0 <= o.message < len(ms) else None
    by = next((str(n.get("by")) for n in named if n.get("by")), "")
    return {"by": by, "kind": kind, "amount": amount[0][0] if amount else None, "amount_confirmed": False, "date": sent}


def _key(o: Outcome) -> str:
    return f"{o.file_id}:{o.message}:{o.kind or 'figure'}:{o.cents}"


def _theirs(ev: dict[str, Any], o: Outcome) -> bool:
    return o.side == "theirs" or (not o.side and ev["kind"] in decide.THEIR_KINDS | {decide.ACCEPTANCE})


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

    def notify(self, fid: str, key: str, spec: dict[str, Any], ev: dict[str, Any] | None = None) -> None:
        """One notice to the firm per event: never for a quiet seed, a key this document already sent, or
        an other-side event ``ev`` the older route already announced from this document (a retry it began)."""
        if fid in self.m.quiet or key in self.before(fid) or key in self.sent.get(fid, []):
            return
        if ev is not None and any(state_mod.same_offer(ev, False, s) for s in self.ctx.handled(self.m.id, fid)):
            return
        self.sent.setdefault(fid, []).append(key)
        self.notices.append({**spec, "key": key, "matter": self.matter})

    def surface(self, o: Outcome, rd: dict[str, Any], doc: decide.Doc, meta: dict[str, Any]) -> None:
        """A final surfacing: the firm's "not entered" notice (an other-side event two reads call real),
        and the hold kept for SMD (and for the hourly triage)."""
        ev = _event(o, rd, doc)
        theirs = _theirs(ev, o)
        self.counts["events_surfaced"] += 1
        if o.channel == FIRM_EMAIL and theirs:
            rec = {"event": ev, "status": "not_entered", "reason": o.reason}
            text = notice_mod.acceptance(self.matter, meta, ev, rec) if ev["kind"] == decide.ACCEPTANCE else None
            text = text or notice_mod.compose(self.matter, meta, rec)
            self.notify(o.file_id, _key(o), {"type": "fixed", "status": "not_entered", "text": text}, ev)
        self.held.append(
            {
                "matter_id": self.m.id,
                "matter_number": self.matter["number"],
                "file_id": o.file_id,
                "file": meta["name"],
                "by": ev["by"],
                "kind": ev["kind"],
                "amount": ev["amount"],
                "date": ev["date"],
                "reason": o.reason,
                "channel": o.channel or "triage",
                "held_by": "code",
                "retry": False,
            }
        )
        if theirs and ev["kind"] in rows_mod.NOTICE_KINDS:
            self.counts["offers_held_final"] += 1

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
            party = {"by": o.party, "kind": o.kind, "answers_date": o.answers_date}
            self.notify(o.file_id, _key(o), {**base, "type": "acceptance", "event": party})
        elif o.side == "theirs" and o.kind in rows_mod.NOTICE_KINDS:
            ev = {
                "by": o.party,
                "kind": o.kind,
                "amount": (o.cents or 0) / 100,
                "amount_confirmed": True,
                "date": o.date,
            }
            self.notify(o.file_id, _key(o), {**base, "type": "offer", "event": ev}, ev)


def _retry(pm: _Matter, fid: str, outs: list[Outcome]) -> list[Outcome]:
    """The three-run retry of a document with an unsettled event: the outcomes final now."""
    key = f"{state_mod.HELD_KEY}{fid}"
    unsettled = [o for o in outs if o.status == "surfaced" and not o.side]
    if not unsettled:
        pm.attempts[key] = None
        return [o for o in outs if o.status == "surfaced"]
    n = int(pm.ctx.attempts.get(key) or 0) + 1
    if n < scan_mod.MAX_ATTEMPTS:
        pm.attempts[key] = n
        pm.kept.add(fid)
        return [o for o in outs if o.status == "surfaced" and o.side]
    pm.attempts[key] = None
    return [o for o in outs if o.status == "surfaced"]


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
    pm.sent.setdefault(fid, [])
    pm.notices.append(
        {"type": "fixed", "status": "not_entered", "text": text, "key": f"{fid}:gave_up", "matter": pm.matter}
    )


def _no_tab(o: Outcome) -> Outcome:
    if o.status == "enter":
        o.status, o.reason, o.channel = "surfaced", NO_TAB, FIRM_EMAIL if o.side == "theirs" else "triage"
    return o


def _decided(
    ctx: Context,
    tabs: list[dict[str, Any]],
    by_fid: dict[str, dict[str, Any]],
    docs: dict[str, decide.Doc],
    other: decide.Other,
) -> tuple[list[Outcome], dict[int, tuple[dict[str, Any], bool]]]:
    """Every event decided, in decide order, and for each one entered the tab it goes on and whether it is
    joint. One tab: every event on it. Several: each tab decided on its own plan with the events two of the
    three reads place there (``joint``); an event they do not agree on is surfaced, never entered."""
    ordered = sorted(tabs, key=lambda t: int(t.get("plaintiff_index") or 0))
    if len(ordered) < 2:
        tab = ordered[0] if ordered else {}
        reads: dict[str, Sequence[Sequence[decide.Named]]] = {
            fid: decide.named_from_json(by_fid[fid]["reads"]) for fid in docs
        }
        _plan, outs = decide.decide_batch(list(docs.values()), reads, tab, ctx.firm, other)
        outs = [o if ordered else _no_tab(o) for o in outs]
        return outs, {id(o): (tab, False) for o in outs}
    routed = {fid: joint.routes(by_fid[fid]["reads"], ordered) for fid in docs}
    outcomes: list[Outcome] = []
    where: dict[int, tuple[dict[str, Any], bool]] = {}
    for tab in ordered:
        # One plan per tab: its own events and the joint ones it holds are placed together, so no two rows of
        # one tab are given the same row.
        pidx = int(tab.get("plaintiff_index") or 0)
        cut_reads: dict[str, Sequence[Sequence[decide.Named]]] = {}
        for fid, rs in routed.items():
            keep = {m for m, r in rs.items() if r.pidx == pidx}
            cut_reads[fid] = decide.named_from_json(joint.only(by_fid[fid]["reads"], keep))
        if not any(any(r) for r in cut_reads.values()):
            continue
        _plan, outs = decide.decide_batch(list(docs.values()), cut_reads, tab, ctx.firm, other)
        outcomes += outs
        where.update({id(o): (tab, routed[o.file_id][o.message].joint) for o in outs})
    for fid, rs in routed.items():
        for m, r in sorted(rs.items()):
            if r.pidx is None:
                outcomes.append(Outcome("surfaced", fid, m, reason=UNNAMED_PLAINTIFF, channel="triage"))
    return outcomes, where


def matter_plan(
    ctx: Context,
    m: scan_mod.Matter,
    tabs: list[dict[str, Any]],
    rm: dict[str, Any],
    docs: dict[str, decide.Doc],
    other: decide.Other,
) -> dict[str, Any]:
    """One matter's writes, notices, state and cursor (JSON)."""
    pm = _Matter(ctx, m, len(tabs) > 1)
    pm.counts["matters_seeded"] += int(m.seed)
    by_fid = {d["file_id"]: d for d in rm["docs"]}
    outcomes, where = _decided(ctx, tabs, by_fid, docs, other)
    listed = {str(f["id"]): f for f in m.files}
    # Oldest saved first, as ``decide.decide_batch`` placed them: a file's rows are written before a later one's.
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
            pm.surface(o, by_fid[fid], docs[fid], meta)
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
