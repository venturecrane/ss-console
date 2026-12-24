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

ONE NOTICE PER OFFER (2026-12-23). The firm was emailed twice about one offer, four hours apart: the
per-document key above is all that stood between a second document holding the same offer (the firm's own
reply quoting it), a re-saved document, or a re-read that moved the message index, and a second email. Every
notice that names an offer now carries the offer's key (``state.offer_key``: whose, its class, its amount,
its own date), and is not sent when the matter's record (``announced.json``) or its Negotiation Details
already hold that offer (``state.same_offer``), or when this run already plans it. A matter's first run
under the record SEEDS it with no email: the offers on its tabs, and the offers named by the notice keys
``retrying.json`` kept for its documents waiting for a retry (their figure, any date). An offer in any
document, old or new, that matches a seeded key is silent; one that matches none, such as a new offer added
to an old thread, is announced. The apply writes the record (``enter_apply``).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import arrivals
from . import decide, joint, messages as msgs, notice as notice_mod, rows as rows_mod
from . import scan as scan_mod, state as state_mod, told as told_mod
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

    def record(self, matter_id: str) -> dict[str, Any]:
        """The matter's record of the offers the firm was told of (``state.announced``)."""
        return told_mod.announced(self.state, matter_id)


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


def _offer(ev: dict[str, Any], who: Any) -> dict[str, Any]:
    """The record's key of an other-side event as the firm's notice states it, made to ``who``."""
    return told_mod.offer_key("theirs", ev.get("kind"), ev.get("amount"), ev.get("date"), who)


def _told_before(kept: dict[str, Any], who: Any, on: str) -> list[dict[str, Any]]:
    """The offers the per-document notice keys of ``retrying.json`` name (``_key``: file, message, kind,
    cents): what the firm was told from documents still waiting for a retry, for the seed. They carry no date
    or plaintiff: each is taken as kept ``on`` this run, made to ``who`` (the one tab, else none proven)."""
    out = []
    for keys in (kept.get("files") or {}).values():
        for k in keys or []:
            parts = str(k).rsplit(":", 3)
            if len(parts) != 4 or not parts[3].isdigit():
                continue
            kind = "acceptance" if parts[2] == decide.ACCEPTANCE else parts[2]
            out.append(told_mod.offer_key("theirs", kind, int(parts[3]) / 100, None, who, on))
    return out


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
    #: The offers the matter's tabs hold as this run read them (``state.tab_offers``).
    on_tab: list[dict[str, Any]] = field(default_factory=list)
    rec: dict[str, Any] = field(default_factory=dict)
    #: Offers recorded without an email: the matter's first run under the record (``seeding``).
    seed: list[dict[str, Any]] = field(default_factory=list)
    #: Offers this run's notices name, so a second document of the same run is not a second email.
    planned: list[dict[str, Any]] = field(default_factory=list)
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

    @property
    def seeding(self) -> bool:
        """The matter's first run under the record: nothing says yet what the firm was told before it."""
        return not self.rec.get("seeded")

    def known(self, offer: dict[str, Any]) -> bool:
        """The firm was told of this offer, or it is on the matter's Negotiation Details, or this run already
        plans it."""
        seen = [*(self.rec.get("offers") or []), *self.planned, *self.seed]
        if any(told_mod.same_offer(offer, k) for k in seen):
            return True
        return any(told_mod.same_offer(offer, k) for k in self.on_tab)

    def who(self, o: Outcome, where: dict[int, tuple[dict[str, Any], bool]]) -> Any:
        """The plaintiff an outcome's offer was made to: the one tab, else the tab it was placed on (``"all"``
        when joint), else None (no one tab proven)."""
        if not self.multi:
            return 0
        got = where.get(id(o))
        if got is None:
            return None
        tab, is_joint = got
        return told_mod.JOINT if is_joint else int(tab.get("plaintiff_index") or 0)

    def saved(self, fid: str) -> str:
        """The day the document was saved: an undated reading's date (``told`` ``at``)."""
        f = next((f for f in self.m.files if str(f.get("id")) == fid), None)
        return scan_mod.doc_of(f)["saved"] if f is not None else ""

    def before(self, fid: str) -> list[str]:
        return list(((self.ctx.notified.get(self.m.id) or {}).get("files") or {}).get(fid) or [])

    def notify(self, fid: str, key: str, spec: dict[str, Any], offer: dict[str, Any] | None = None) -> None:
        """One notice to the firm per offer, ever: never for an offer the matter's record or tabs hold or this
        run already plans (``offer``), nor for a key this document already sent. A quiet seed's offer is recorded
        with no email."""
        if key in self.before(fid) or key in self.sent.get(fid, []):
            return
        if offer is not None:
            offer = {**offer, "at": offer.get("at") or rows_mod.real_date(self.saved(fid)[:10])}
            if self.known(offer):
                return
            if fid in self.m.quiet:
                self.seed.append(offer)
                return
        elif fid in self.m.quiet:
            return
        self.sent.setdefault(fid, []).append(key)
        if offer is not None:
            self.planned.append(offer)
        self.notices.append({**spec, "key": key, "matter": self.matter, "offer": offer})

    def surface(self, o: Outcome, rd: dict[str, Any], doc: decide.Doc, meta: dict[str, Any], who: Any) -> None:
        """A final surfacing: the firm's "not entered" notice (an other-side event two reads call real),
        and the hold kept for SMD (and for the hourly triage)."""
        ev = _event(o, rd, doc)
        theirs = _theirs(ev, o)
        self.counts["events_surfaced"] += 1
        if o.channel == FIRM_EMAIL and theirs:
            rec = {"event": ev, "status": "not_entered", "reason": o.reason}
            text = notice_mod.acceptance(self.matter, meta, ev, rec) if ev["kind"] == decide.ACCEPTANCE else None
            text = text or notice_mod.compose(self.matter, meta, rec)
            self.notify(o.file_id, _key(o), {"type": "fixed", "status": "not_entered", "text": text}, _offer(ev, who))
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
        who = (told_mod.JOINT if is_joint else pidx) if self.multi else 0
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
            amount = o.cents / 100 if o.cents is not None else None
            offer = told_mod.offer_key("theirs", decide.ACCEPTANCE, amount, o.date, who)
            self.notify(o.file_id, _key(o), {**base, "type": "acceptance", "event": party}, offer)
        elif o.side == "theirs" and o.kind in rows_mod.NOTICE_KINDS:
            ev = {
                "by": o.party,
                "kind": o.kind,
                "amount": (o.cents or 0) / 100,
                "amount_confirmed": True,
                "date": o.date,
            }
            self.notify(o.file_id, _key(o), {**base, "type": "offer", "event": ev}, _offer(ev, who))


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
    try:
        rec = ctx.record(m.id)
    except told_mod.Unreadable as exc:
        return _waits(ctx, m, str(exc))
    multi = len(tabs) > 1
    pm = _Matter(ctx, m, multi, on_tab=told_mod.tab_offers(tabs, ctx.today), rec=rec)
    if pm.seeding:
        pm.seed += pm.on_tab + _told_before(ctx.notified.get(m.id) or {}, None if multi else 0, ctx.today)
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
            pm.surface(o, by_fid[fid], docs[fid], meta, pm.who(o, where))
    return {**_finish(pm, rm), "outcomes": [o.to_json() for o in outcomes]}


#: Why a matter waits: its record of what the firm was told cannot be read. Nothing is entered, sent or moved
#: on it, the file is never written over, and SMD is paged every run until it is mended.
RECORD_UNREADABLE = "the record of what the firm was told on this matter could not be read"


def _waits(ctx: Context, m: scan_mod.Matter, why: str) -> dict[str, Any]:
    """A matter whose record cannot be read (``told.Unreadable``): its state left as it stands (the cursor at its
    prior stamps, so every new file is planned again), no notice, no record write, and a hold that pages SMD."""
    matter = {"id": m.id, "number": str(m.row.get("number") or ""), "title": str(m.row.get("title") or "")}
    base = m.prior if m.prior is not None else {}
    held = {"matter_id": m.id, "matter_number": matter["number"], "file_id": "", "file": "", "by": "",
            "kind": "record", "amount": None, "date": None, "reason": f"{RECORD_UNREADABLE} ({why})",
            "channel": "triage", "held_by": "code", "retry": False}  # fmt: skip
    return {
        "matter": matter, "groups": [], "notices": [], "held": [held], "attempts": {},
        "cursor": [{"id": fid, "modified": stamp} for fid, stamp in sorted(base.items())],
        "quiet": sorted(m.quiet) or None, "retrying": ctx.notified.get(m.id) or None, "not_read": [],
        "announce": None, "write_attempts": {}, "counts": {"offers_held_final": 1, "matters_waiting": 1},
        "outcomes": [],
    }  # fmt: skip


def _finish(pm: _Matter, rm: dict[str, Any]) -> dict[str, Any]:
    """The matter's cursor, its quiet files, its retry record and the files it did not read."""
    m = pm.m
    read = {d["file_id"] for d in rm["docs"]} | m.unchanged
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
        "announce": {
            "seed": pm.seed,
            # Each document decided to the end (read, not kept for a retry): its bytes are never read again.
            "read": sorted(
                {
                    str(d["sha256"])
                    for d in rm["docs"]
                    if d.get("sha256") and "failed" not in d and d["file_id"] not in kept
                }
            ),  # fmt: skip
            "files": {str(d["sha256"]): d["file_id"] for d in rm["docs"] if d.get("sha256") and "failed" not in d},
        },
        "write_attempts": {
            g["file_id"]: int(pm.ctx.attempts.get(f"{state_mod.WRITE_KEY}{g['file_id']}") or 0) for g in pm.groups
        },
        "counts": dict(pm.counts),
    }


__all__ = ["GAVE_UP", "NO_TAB", "RECORD_UNREADABLE", "UNNAMED_PLAINTIFF", "Context", "matter_plan"]
