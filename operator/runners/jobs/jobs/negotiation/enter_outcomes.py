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
from . import decide, messages as msgs, notice as notice_mod, plaintiff as plaintiff_mod, rows as rows_mod
from . import scan as scan_mod, state as state_mod
from .place import FIRM_EMAIL, Outcome

GAVE_UP = "the Operator could not read it after three tries"
NO_TAB = "this file has no Negotiation Details tab"
OTHER_PLAINTIFF = "the read names a plaintiff other than the first; only the first plaintiff's tab is written"
UNNAMED_PLAINTIFF = (
    "on a matter with more than one plaintiff an event is entered only when the reads name its plaintiff"
    " and the name matches one plaintiff's tab"
)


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


def _reads(
    rd: dict[str, Any], host: dict[str, Any], tabs: list[dict[str, Any]], multi: bool
) -> tuple[list[list[decide.Named]], dict[int, str]]:
    """All three reads as ``decide`` takes them (``decide.named_from_json``), and on a matter with more than
    one plaintiff's tab why each message a read named was set aside. There a naming is kept only when its
    ``plaintiff`` names exactly one tab and that tab is the first (the only one written: plaintiff.py), so
    ``decide``'s two of three counts only reads that placed the event on that tab. A message set aside is
    surfaced, never entered on the wrong tab (``matter_plan``)."""
    aside: dict[int, str] = {}
    kept = []
    for read in rd["reads"]:
        keep = []
        for n in read:
            if multi:
                tab = plaintiff_mod.tab_of(n.get("plaintiff"), tabs)
                if tab is None or tab.get("plaintiff_index") != host.get("plaintiff_index"):
                    if isinstance(n.get("message"), int):
                        aside.setdefault(n["message"], OTHER_PLAINTIFF if tab is not None else UNNAMED_PLAINTIFF)
                    continue
            keep.append(n)
        kept.append(keep)
    return decide.named_from_json(kept), aside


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
    tab: dict[str, Any]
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

    def notify(self, fid: str, key: str, spec: dict[str, Any]) -> None:
        if fid in self.m.quiet or key in self.before(fid) or key in self.sent.get(fid, []):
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
            self.notify(o.file_id, _key(o), {"type": "fixed", "status": "not_entered", "text": text})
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

    def enter(self, o: Outcome, meta: dict[str, Any], plaintiff: str) -> None:
        """A row code entered: its group's entry, and its notice when it is the other side's."""
        key = f"{self.m.id}:{o.file_id}"
        group = next((g for g in self.groups if g["key"] == key), None)
        if group is None:
            details = rows_mod.details_for(self.tab, self.ctx.today) if not self.groups else ""
            group = {
                "key": key,
                "file_id": o.file_id,
                "pidx": self.tab.get("plaintiff_index", 0),
                "details": details,
                "entries": [],
            }
            self.groups.append(group)
        group["entries"].append({"row": o.row, "fields": dict(o.fields)})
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
            self.notify(o.file_id, _key(o), {**base, "type": "offer", "event": ev})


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


def _plaintiff(pm: _Matter, rd: dict[str, Any], o: Outcome) -> str:
    # On a matter with more than one plaintiff an entered event was matched to the first plaintiff's tab.
    return str(pm.tab.get("name") or "") if pm.multi else ""


def _no_tab(o: Outcome) -> Outcome:
    if o.status == "enter":
        o.status, o.reason, o.channel = "surfaced", NO_TAB, FIRM_EMAIL if o.side == "theirs" else "triage"
    return o


def matter_plan(
    ctx: Context,
    m: scan_mod.Matter,
    tabs: list[dict[str, Any]],
    rm: dict[str, Any],
    docs: dict[str, decide.Doc],
    other: decide.Other,
) -> dict[str, Any]:
    """One matter's writes, notices, state and cursor (JSON)."""
    host = min(tabs, key=lambda t: int(t.get("plaintiff_index") or 0)) if tabs else {}
    pm = _Matter(ctx, m, host, len(tabs) > 1)
    pm.counts["matters_seeded"] += int(m.seed)
    by_fid = {d["file_id"]: d for d in rm["docs"]}
    reads: dict[str, Sequence[Sequence[decide.Named]]] = {}
    aside: dict[str, dict[int, str]] = {}
    for fid, doc in docs.items():
        reads[fid], aside[fid] = _reads(by_fid[fid], host, tabs, pm.multi)
    _plan, outcomes = decide.decide_batch(list(docs.values()), reads, host, ctx.firm, other)
    # A message set aside is surfaced once, with that reason: in place of decide's own reason when decide
    # surfaced it too (fewer than two reads were left), never when it was entered or already present.
    for fid, why in aside.items():
        for mi in sorted(why):
            same = [o for o in outcomes if (o.file_id, o.message) == (fid, mi)]
            if not same:
                outcomes.append(Outcome("surfaced", fid, mi, reason=why[mi], channel="triage", votes=0))
            for o in same:
                if o.status == "surfaced":
                    o.reason, o.channel = why[mi], "triage"
    outcomes = [o if tabs else _no_tab(o) for o in outcomes]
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
                pm.enter(o, meta, _plaintiff(pm, by_fid[fid], o))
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


__all__ = ["GAVE_UP", "NO_TAB", "OTHER_PLAINTIFF", "Context", "matter_plan"]
