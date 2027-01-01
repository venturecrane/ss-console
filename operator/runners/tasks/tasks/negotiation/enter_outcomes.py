"""What the readers' lists for one matter become: the rows to write, the notices the firm is sent, what SMD
is told, the kind's state and the matter's cursor. Pure: the seat plan (``enter_plan``) reads, ``votes``
settles, this decides, the apply (``enter_apply``) writes.

WHAT EACH ENDING SAYS, AND TO WHOM:

* AGREED AND NEW: one row in the tab's next free one. The other side's: the firm gets its one notice
  (``notice.compose``, ``notice.acceptance``). Our own figure, and what a never-seen matter's offer files from
  before the watch show, are entered with none; so is an old one that only a quoted thread shows (``_old_news``).
* AGREED AND ALREADY ROW N, which holds that amount: it is on the tab, whatever its date. Nothing is written and
  the firm is told nothing; SMD is told once when the dates differ, with both.
* AGREED, NOT ENTERABLE (row N lacks the amount; another row already holds that amount and date; ours, shown
  sent only at second hand, ``votes._in_the_way``; no tab, a tab the firm keeps, ten rows full): nothing is written.
  SMD is told, and the firm gets "not entered, please check the letter" when it is the other side's and no row holds
  that amount and date.
* NOT AGREED, OR SET ASIDE WITH A QUESTION (``votes.Question``): nothing is written and SMD is told. The firm
  is told as well when enough readers give the same figure of the other side's for the same tab, and do not
  name a row that holds it.
* ONLY MENTIONED, NOT MADE, IN THESE PAPERS: SMD is told once per matter, side and amount, however many papers
  mention it.
* NOT ENTERED, WITH AN EARLIER PAPER AMONG ITS SOURCES (``_earlier``): the firm is sent nothing, it heard when that
  paper was new. Of one no run read as new (``Papers.near``) it heard only what an event citing it was told or entered
  with: an email a look found keeps those figures (``state.asked``), whatever day a later paper gives them. SMD
  is told, an agreed event once or set aside once (``had.heard``); what the readers do not agree on may be a new thing
  about the same papers, so it is told each time. The firm is sent "not entered" once for a figure and a day of it
  (``had.told``).
* A NEW DOCUMENT WITH A PAGE OR ATTACHMENT NOBODY COULD READ, not a source of a row entered: held for SMD, also
  when an event of it is held for another reason; the firm told nothing. An EARLIER one is not told: it was judged
  when it was new, and whether it gave a row then is not known here.
* AGREED, WITH THE AMOUNT AND DATE OF A ROW SMD TOOK BACK from that plaintiff's tab (``take_back``): not entered, the
  firm told nothing, SMD told once.
* ONE FILE THAT WOULD ENTER ONE FIGURE ON TWO MATTERS (``Context.twice``): held for SMD, the firm told nothing. KNOWN
  LIMIT: one email saved to two matters in different runs, or as files whose bytes differ, is entered on both.
* A DOCUMENT THAT COULD NOT BE READ: its own three tries (``attempts.json``), then the firm and SMD are told.

THE EMAILS LOOKED AT (``look``): a yes makes an email an offer paper from the next run on, and it stays new until then.
A no lets it go. One asked about and not answered three times is a yes; one that could not be fetched has a paper's
three tries; one not asked about yet waits. No one is told of any of them but one left unasked ``look.WAITS`` runs in a
row: SMD hears of it once, by count (``looks_waiting``), and its count ends when it is asked.

THE EARLIER EMAILS NOBODY HAD LOOKED AT (``Looked``'s ``back_`` fields): none is ever new, so an answer about one
moves no cursor, keeps nothing new and is no news to the firm. A yes is one of the matter's earlier papers, in this run
and from then on; what it alone shows ends as any earlier paper's does (``_missed``). Each is asked about once
(``state.ASKED_BACK``); one with no answer, or not fetched, has three tries (``enter_plan``).

One sitting decides: a document that was read is never read again as new, whatever came of it. What rests
only on papers saved earlier is never entered, and the firm is told nothing: they were judged when they were new.

* AGREED, FROM EARLIER PAPERS ALONE, AND NO ROW OF ITS TAB HOLDS IT (``_missed``, ``EARLIER_ONLY``): held for SMD once per
  matter, tab, side, amount and day, unless SMD already heard of that figure in any way (``had.surfaced``) or took it
  back. A mention, and what the readers do not agree on, is told to no one. KNOWN LIMIT: a row once entered that the
  firm then deletes, or gives another amount, is told once.

SMD hears by count, with the matter's number (``events_for_smd``, of which ``papers_for_smd`` are papers that
could not be read, which the delivered verdict's proof block carries to the hourly triage:
``offer_check.proof``); what each one is about is kept in ``held.json``.

A DOCUMENT LEFT FOR THE NEXT SITTING (``later``: this one's reads would have passed the task's spend limit) stays
NEW, no try is counted, and SMD hears once per document.

A RECORD READ UNDER OTHER INSTRUCTIONS (``votes.ASKS``) decides nothing: its documents stay NEW, no try is
counted, nothing is entered or sent to the firm, and SMD hears once per document.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from smokeball_connector.layout_sections import ROWS

from .. import arrivals
from . import (
    had,
    look,
    messages,
    notice as notice_mod,
    quotes,
    rows as rows_mod,
    scan as scan_mod,
    state as state_mod,
    votes,
)
from .had import EARLIER_ONLY, TAKEN_BACK
from .votes import ACCEPTANCE, Agreed, Papers, Question

GAVE_UP = "the Operator could not read it after three tries"
NO_TAB = "this file has no Negotiation Details tab"
FIRM_KEEPS = "the firm keeps this tab itself"
FULL = f"all {ROWS} rows of the tab are filled"
TWICE = "the same file is saved to two matters and would be entered on both"
NO_TEXT = "a page or attachment has no readable text"
#: What the firm is told of a figure the readers agree on but not on its day or its row.
UNSETTLED = "its date, or the row it belongs on, could not be settled"
#: The keys a kept document carries once SMD was told that it was read under other instructions, or not read
#: for the task's spend limit.
_STALE, _LATER = "smd:stale", "smd:later"


#: One file's figure: (file id, side, cents).
Figure = tuple[str, str, int | None]


@dataclass
class Context:
    state: Path
    today: str
    #: ``retrying.json`` as it stood before this run.
    notified: dict[str, Any] = field(default_factory=dict)
    #: The record's lists answer other instructions than this seat's.
    stale: bool = False
    #: The figures whose files' same bytes would enter them on two matters of this run (``enter_plan.decided``).
    twice: frozenset[Figure] = frozenset()
    #: The day emails were first looked at (``state.MOVES``).
    first_look: str = ""

    @property
    def holds(self) -> list[dict[str, Any]]:
        got = state_mod.load(self.state / state_mod.HELD, [])
        return [h for h in got if isinstance(h, dict)] if isinstance(got, list) else []

    @property
    def attempts(self) -> dict[str, int]:
        got = state_mod.load(self.state / state_mod.ATTEMPTS, {})
        return got if isinstance(got, dict) else {}


@dataclass
class _Matter:
    """One matter's plan as it is built."""

    ctx: Context
    m: scan_mod.Matter
    attempts: dict[str, int | None] = field(default_factory=dict)
    groups: list[dict[str, Any]] = field(default_factory=list)
    notices: list[dict[str, Any]] = field(default_factory=list)
    held: list[dict[str, Any]] = field(default_factory=list)
    kept: set[str] = field(default_factory=set)
    sent: dict[str, list[str]] = field(default_factory=dict)
    counts: Counter[str] = field(default_factory=Counter)
    outcomes: list[dict[str, Any]] = field(default_factory=list)
    #: The earlier emails asked about, as this run leaves them (``state.asked``).
    asked: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def matter(self) -> dict[str, Any]:
        row = self.m.row
        return {"id": self.m.id, "number": str(row.get("number") or ""), "title": str(row.get("title") or "")}

    def meta(self, fid: str) -> dict[str, Any]:
        f = next((x for x in self.m.files if str(x["id"]) == fid), None)
        return {k: v for k, v in scan_mod.doc_of(f).items() if k in ("name", "ext")} if f else {"name": "", "ext": ""}

    def before(self, fid: str) -> list[str]:
        return list(((self.ctx.notified.get(self.m.id) or {}).get("files") or {}).get(fid) or [])

    def told(self, sources: list[votes.Source], cents: int | None) -> bool:
        """The firm was already sent this figure, by the release before this one, from a document it then kept
        new (``retrying.json``: ``<file>:<message>:<kind>:<cents>``)."""
        want = {(f, str(n), str(cents)) for f, n in sources}
        keys = [k.split(":") for f, _n in sources for k in self.before(f)]
        return any((k[0], k[1], k[-1]) in want for k in keys if len(k) == 4)

    def heard(self, sources: list[votes.Source], about: dict[str, Any]) -> bool:
        """The firm was told of this figure, or it was entered, from a paper that cites the same earlier email."""
        return any(_figure(about) in self.asked[f]["heard"] for f, _n in sources if f in self.asked)

    def hear(self, sources: list[votes.Source], about: dict[str, Any]) -> None:
        for row in (self.asked[f] for f in {f for f, _n in sources} & set(self.asked)):
            row["heard"] = sorted({*row["heard"], _figure(about)})

    def hold(self, fid: str, about: dict[str, Any], reason: str, files: list[str]) -> None:
        """One thing SMD looks at (``held.json``), counted for the run's proof block."""
        self.counts["events_for_smd"] += 1
        self.counts["papers_for_smd"] += int(about["kind"] == "unread")
        self.held.append({"matter_id": self.m.id, "matter_number": self.matter["number"], "file_id": fid,
                          "file": self.meta(fid)["name"], "files": files, **about, "reason": reason,
                          "held_by": "code"})  # fmt: skip

    def outcome(self, status: str, about: dict[str, Any], sources: list[votes.Source], reason: str = "") -> None:
        fid, message = sources[0] if sources else ("", -1)
        self.outcomes.append({"status": status, "matter_id": self.m.id, "file_id": fid, "message": message,
                              "files": sorted({f for f, _n in sources}), **about, "reason": reason})  # fmt: skip


def _figure(about: dict[str, Any]) -> str:
    """An event whatever its day, as ``had.told`` tells two apart."""
    return ":".join(str(x) for x in (about["tab"], about["side"], about["cents"], about["kind"] == ACCEPTANCE))


def _event(who: str, kind: str, cents: int | None, date: str, settled: bool = True) -> dict[str, Any]:
    """The event as the firm's notice states it; ``settled``: its day is one the readers agree on."""
    amount = cents / 100 if cents is not None else None
    return {"by": who, "kind": kind, "amount": amount, "date": date, "settled": settled}


def _payer(said: list[dict[str, Any]], p: Papers) -> str:
    """The paying side as the papers print it, when the readers name one: each name printed in a message its
    reader named, and all of them one name or a longer form of it; else ""."""
    names = []
    for e in said:
        at = [x for s in votes.sources_of(e) if (x := p.at(s)) is not None]
        want = quotes.squash(e["payer"])
        if len(want) > 1 and any(want in quotes.squash(f"{x.sender} {x.to} {x.body}") for x in at):
            names.append(e["payer"].strip())
    short = min(names, key=len, default="")
    return rows_mod.party(short) if all(quotes.squash(short) in quotes.squash(n) for n in names) else ""


def _one(values: list[Any]) -> Any:
    """The value they all give, or None."""
    return values[0] if len(set(values)) == 1 else None


@dataclass
class _Tab:
    """One tab as this run leaves it: what it holds now, and the rows planned on it."""

    tab: dict[str, Any]
    rows: dict[int, dict[str, Any]]
    planned: bool = False

    @classmethod
    def of(cls, tab: dict[str, Any]) -> _Tab:
        return cls(tab, {int(r["row"]): r for r in tab.get("rows") or []})

    def holder(self, side: str, cents: int | None, when: str) -> int | None:
        return next((n for n, r in sorted(self.rows.items()) if rows_mod.holds(r, side, cents, when)), None)


def _blocked(pm: _Matter, a: Agreed, t: _Tab | None, p: Papers) -> str:
    """Why an agreed new event is not entered, or ""."""
    e = a.entries[0]
    if t is None:
        return NO_TAB
    if any((f, e.said["side"], e.cents) in pm.ctx.twice for f, _n in a.sources):
        return TWICE
    if had.taken_back(pm.ctx.state, pm.m.id, t.tab, e.said["side"], e.cents, e.said["date"]):
        return TAKEN_BACK
    if not rows_mod.operator_kept(t.tab):
        return FIRM_KEEPS
    at = t.holder(e.said["side"], e.cents, e.said["date"])
    if at is not None:
        return f"row {at + 1} of the tab already holds that amount and date"
    if a.barred:
        return a.barred
    return FULL if max(t.rows, default=-1) + 1 >= ROWS else ""


def _enter(pm: _Matter, a: Agreed, t: _Tab, p: Papers) -> dict[str, Any]:
    """The event's row on ``t`` (one group, one entry, each event), and the firm's notice of the other side's."""
    e, said = a.entries[0], [x.said for x in a.entries]
    side, cents, when = e.said["side"], e.cents, e.said["date"]
    kinds = Counter(x["kind"] for x in said).most_common(1)[0]
    kind = kinds[0] if kinds[1] * 2 > len(said) else ""
    who, joint = _payer(said, p), e.said["tab"] == "all" and len(p.tabs) > 1
    answers = _one([x["answers_row"] for x in said])
    demand = t.rows.get(answers - 1) if answers is not None else None
    if demand is not None and not (demand.get("demand_amount") or demand.get("demand_date")):
        demand = None
    fid = a.sources[0][0]
    doc, pidx = pm.meta(fid), int(t.tab.get("plaintiff_index") or 0)
    limits = all(x["limits"] for x in said)
    note = rows_mod.note(side, kind, who, cents, limits, demand if side == "theirs" else None, doc, joint)
    row = {"row": max(t.rows, default=-1) + 1, **rows_mod.figures(side, cents, when), "note": note}
    key = f"{pm.m.id}:{fid}:{pidx}:{row['row']}"
    details = "" if t.planned else rows_mod.details_for(t.tab, pm.ctx.today)
    t.rows[row["row"]], t.planned = row, True
    fields = {k: v for k, v in row.items() if k != "row"}
    pm.groups.append({"key": key, "file_id": fid, "pidx": pidx, "details": details,
                      "entries": [{"row": row["row"], "fields": fields}]})  # fmt: skip
    if side == "theirs" and not _quiet(pm, a.sources, p, when) and not pm.told(a.sources, cents):
        plaintiff = "" if len(p.tabs) < 2 else "all plaintiffs" if joint else str(t.tab.get("name") or "")
        event = _event(who, kind, cents, when)
        if kind == ACCEPTANCE:
            event["answers_date"] = str(demand.get("demand_date") or "")[:10] if demand else None
        pm.notices.append({"group": key, "entry": 0, "doc": doc, "plaintiff": plaintiff, "matter": pm.matter,
                           "type": ACCEPTANCE if kind == ACCEPTANCE else "offer", "event": event,
                           "earlier": _earlier(pm, a.sources, p, _about(a))})  # fmt: skip
    pm.hear(a.sources, _about(a))
    return row


def _quiet(pm: _Matter, sources: list[votes.Source], p: Papers, when: str) -> bool:
    """Its new papers are a never-seen matter's files from before the watch, which the firm has had: never
    announced as new. Nor is old news."""
    new = {f for f, _n in sources} & p.new
    return bool(new) and (new <= pm.m.quiet or _old_news(pm, sources, p, when))


def _old_news(pm: _Matter, sources: list[votes.Source], p: Papers, when: str) -> bool:
    """An event from before emails were looked at, whose terms this run's papers state only in the thread a looked-at
    email quotes: the firm had it in its day. The first new source is the one that states them: an email's own message
    that only speaks of the event makes it no newer. One such an email itself makes, or encloses, came late and is
    announced; so is one an offer-named paper states."""
    first = _first_new(sources, p)
    past = bool(when) and when < pm.ctx.first_look
    return past and first is not None and first[0] in pm.m.moved and _quoted(sources, p)


def _first_new(sources: list[votes.Source], p: Papers) -> votes.Source | None:
    return next(((f, n) for f, n in sources if f in p.new), None)


def _quoted(sources: list[votes.Source], p: Papers) -> bool:
    """This run's papers only quote it: the first new one it comes from is an older message under a newer."""
    first = _first_new(sources, p)
    return first is not None and first[1] in messages.quoted(p.docs[first[0]].text, p.docs[first[0]].ext)


def _earlier(pm: _Matter, sources: list[votes.Source], p: Papers, about: dict[str, Any]) -> bool:
    """One of its papers was new in an earlier run, or showed this figure to the firm since: it heard of the event then."""
    return any(p.judged(f) for f, _n in sources) or pm.heard(sources, about)


def _say(pm: _Matter, p: Papers, sources: list[votes.Source], about: dict[str, Any], reason: str,
         event: dict[str, Any] | None = None, firm_reason: str = "", days: Collection[str] = ()) -> None:  # fmt: skip
    """SMD told once, and the firm as well when ``event`` is given: "not entered, please check".
    ``days``: every day a reader gives it, when they give more than one."""
    fid = sources[0][0] if sources else ""
    pm.hold(fid, about, reason, sorted({f for f, _n in sources}))
    if (
        event is None
        or _earlier(pm, sources, p, about)
        or _quiet(pm, sources, p, about["date"])
        or pm.told(sources, about["cents"])
        or had.told(pm.ctx.holds, pm.m.id, about, days or [about["date"]])
    ):
        return
    pm.held[-1]["told"] = sorted(days or [about["date"]])
    pm.hear(sources, about)
    rec = {"event": event, "status": "not_entered", "reason": firm_reason or reason}
    fn = notice_mod.acceptance if event["kind"] == ACCEPTANCE else None
    doc = pm.meta(fid)
    text = fn(pm.matter, doc, event, rec) if fn else notice_mod.compose(pm.matter, doc, rec)
    pm.notices.append({"type": "fixed", "text": text, "matter": pm.matter})


def _about(a: Agreed) -> dict[str, Any]:
    """The event as an outcome and a hold keep it."""
    e = a.entries[0]
    return {"tab": e.key[0] if e.key else None, "side": e.said["side"], "kind": e.said["kind"], "cents": e.cents,
            "date": e.said["date"], "row": e.said["row"]}  # fmt: skip


def _day_of(row: dict[str, Any], side: str) -> str:
    return str(row.get(f"{'demand' if side == 'ours' else 'offer'}_date") or "")[:10]


def _is_row(row: dict[str, Any], about: dict[str, Any]) -> bool:
    """The row holds the event's amount, whatever its day, or, with no amount stated, its day."""
    same_day = about["cents"] is None and _day_of(row, about["side"]) == about["date"]
    return same_day or rows_mod.same_amount(row, about["side"], about["cents"])


def _settled(pm: _Matter, a: Agreed, tabs: dict[int, _Tab], p: Papers) -> None:
    """One agreed event: entered, already there, or told."""
    e = a.entries[0]
    side, cents, when = e.said["side"], e.cents, e.said["date"]
    about = _about(a)
    t = tabs.get(id(votes.tab_of(about["tab"], p)))
    if e.said["row"] is not None and t is not None:
        row = t.rows.get(e.said["row"] - 1) or {}
        if _is_row(row, about):
            has = _day_of(row, side)
            why = (
                "" if has == when else f"row {e.said['row']} of the tab dates it {has or 'nowhere'}, its papers {when}"
            )
            pm.outcome("already_present", about, a.sources, why)
            if why and not had.heard(pm.ctx.holds, pm.m.id, about, why, a.sources, _quoted(a.sources, p)):
                _say(pm, p, a.sources, about, why)
            return
        why = f"it is row {e.said['row']} of the tab, which lacks its amount"
    else:
        why = _blocked(pm, a, t, p)
    if not why and t is not None:
        row = _enter(pm, a, t, p)
        pm.outcome("enter", {**about, "row": row["row"] + 1}, a.sources)
        return
    pm.outcome("surfaced", about, a.sources, why)
    if had.heard(pm.ctx.holds, pm.m.id, about, why, a.sources, _quoted(a.sources, p)):
        return
    event = _event(_payer([x.said for x in a.entries], p), e.said["kind"], cents, when)
    there = t is not None and t.holder(side, cents, when) is not None
    _say(
        pm,
        p,
        a.sources,
        about,
        why,
        event if side == "theirs" and why not in (TWICE, TAKEN_BACK) and not there else None,
    )


def _missed(pm: _Matter, earlier: list[Agreed], tabs: dict[int, _Tab], p: Papers, coming: set[str]) -> None:
    """The agreed events of earlier papers alone: one that no row holds, this run's own among them, and SMD never heard
    of is held for SMD. ``coming``: the files that stay new; what one of them shows is judged when it is read."""
    for a in earlier:
        about = _about(a)
        side, cents, when = about["side"], about["cents"], about["date"]
        on = [t for t in tabs.values() if about["tab"] == "all" or t.tab is votes.tab_of(about["tab"], p)]
        if (
            coming & {f for f, _n in a.sources}
            or any(_is_row(r, about) for t in on for r in t.rows.values())
            or any(had.taken_back(pm.ctx.state, pm.m.id, t.tab, side, cents, when) for t in on)
            or had.surfaced([*pm.ctx.holds, *pm.held], pm.m.id, about)
        ):
            continue
        pm.outcome("surfaced", about, a.sources, EARLIER_ONLY)
        pm.hold(a.sources[0][0], about, EARLIER_ONLY, sorted({f for f, _n in a.sources}))


def _asked(pm: _Matter, q: Question, p: Papers) -> None:
    said, why = q.said, "; ".join(q.why)
    kind = "mention" if q.mention else said.get("kind", "")
    about = {"tab": q.tab, "side": said.get("side", ""), "kind": kind, "cents": q.cents, "date": q.date, "row": None}
    pm.outcome("surfaced", about, q.sources, why)
    holds, again = pm.ctx.holds, q.aside and _quoted(q.sources, p)  # a set-aside carries no day to tell two apart
    if q.mention and had.asked(holds, pm.m.id, about):
        return
    if again and had.heard(holds, pm.m.id, about, why, q.sources, True):
        return
    firm = q.firm and not _firm_had(pm, q, about, p)
    event = _event(_payer([said], p), said["kind"], q.cents, q.date, bool(q.date)) if firm else None
    _say(pm, p, q.sources, about, why, event, UNSETTLED, q.days)


def _firm_had(pm: _Matter, q: Question, about: dict[str, Any], p: Papers) -> bool:
    """A figure the readers do not settle that is not for the firm to check: SMD took it back, the tab holds it on a
    day a reader gives, or it is old news by the latest of those days."""
    side, tab, terms = about["side"], votes.tab_of(q.tab, p), [*votes.sources_of(q.said), *q.sources]
    return (
        any(had.taken_back(pm.ctx.state, pm.m.id, tab, side, q.cents, day) for day in q.days)
        or any(rows_mod.holds(r, side, q.cents, day) for r in tab.get("rows") or [] for day in q.days)
        or _old_news(pm, terms, p, max(q.days, default=""))
    )


def _unread(pm: _Matter, read: list[str], p: Papers) -> None:
    """Each document read in this run that has a page or attachment without text, unless this run entered a row
    from it."""
    gave = {f for o in pm.outcomes if o["status"] == "enter" for f in o["files"]}
    for fid in read:
        if fid not in gave and p.docs[fid].unread:
            pm.hold(fid, {"side": "", "kind": "unread", "cents": None, "date": "", "row": None}, NO_TEXT, [fid])


def _failed(pm: _Matter, fid: str) -> None:
    pm.counts["docs_failed"] += 1
    n = int(pm.ctx.attempts.get(fid) or 0) + 1
    if n < scan_mod.MAX_ATTEMPTS:
        pm.attempts[fid] = n
        pm.kept.add(fid)
        return
    pm.attempts[fid] = None
    pm.hold(fid, {"side": "", "kind": "unread", "cents": None, "date": "", "row": None}, GAVE_UP, [fid])
    if fid not in pm.m.quiet:
        rec = {"unread": True, "status": "not_entered", "reason": GAVE_UP}
        text = notice_mod.compose(pm.matter, pm.meta(fid), rec)
        pm.notices.append({"type": "fixed", "text": text, "matter": pm.matter})


def _kept_new(pm: _Matter, fids: list[str], key: str) -> None:
    """The documents stay new, SMD told once of each."""
    pm.kept |= set(fids)
    fresh = [fid for fid in fids if key not in pm.before(fid)]
    pm.sent |= {fid: [key] for fid in fresh}
    pm.counts["events_for_smd"] += len(fresh)


def matter_plan(
    ctx: Context, m: scan_mod.Matter, docs: list[dict[str, Any]], reads: list[dict[str, Any]], p: Papers,
    looked: look.Looked = look.NONE,
) -> dict[str, Any]:  # fmt: skip
    """One matter's writes, notices, state and cursor (JSON). ``docs``: its documents of the record;
    ``reads``: its readers' lists; ``looked``: what came of its emails."""
    pm = _Matter(ctx, m, asked=state_mod.asked(ctx.state, m.id))
    pm.asked |= {fid: {"yes": fid in looked.back_moved, "heard": []} for fid in looked.back_done}
    for h in ctx.holds:  # whichever release told the firm, its hold says so
        if h.get("matter_id") == m.id and h.get("told") and {"tab", "side", "cents", "kind"} <= set(h):
            pm.hear([(f, 0) for f in state_mod.held_files(h)], h)
    pm.counts["matters_seeded"] += int(m.seed)
    fids = [d["file_id"] for d in docs]
    # Tries an earlier release counted for events its reads had not settled: one sitting decides now.
    pm.attempts |= {k: None for k in ctx.attempts if state_mod.held_file(k) in fids}
    _emails(pm, looked)
    if ctx.stale:
        _kept_new(pm, fids, _STALE)
        return _finish(pm, set(fids), looked, p)
    _kept_new(pm, [d["file_id"] for d in docs if "later" in d], _LATER)
    for d in docs:
        if "failed" in d:
            _failed(pm, d["file_id"])
        elif "later" not in d:
            pm.counts["docs_read"] += 1
            pm.attempts[d["file_id"]] = None
    agreed, earlier, questions = votes.settle(reads, p)
    tabs = {id(t): _Tab.of(t) for t in p.tabs}
    for a in agreed:
        _settled(pm, a, tabs, p)
    for q in questions:
        _asked(pm, q, p)
    _missed(pm, earlier, tabs, p, pm.kept.union(*_unread_yet(pm, set(fids), looked)))
    _unread(pm, [d["file_id"] for d in docs if "failed" not in d and "later" not in d], p)
    return _finish(pm, set(fids), looked, p)


def _emails(pm: _Matter, looked: look.Looked) -> None:
    """A yes keeps the email new for the next run; one not fetched for now, or asked about and not answered, counts
    its try, each kind its own, and is asked for again."""
    tries = pm.ctx.attempts
    again = [*looked.again, *(state_mod.LOOK + fid for fid in looked.unanswered)]
    over = {*looked.answers, *looked.gone, *looked.unanswered}
    pm.kept |= looked.yes | looked.again | looked.unanswered
    pm.attempts |= {k: None for k in tries if k in over or k.removeprefix(state_mod.LOOK) in over - looked.unanswered}
    pm.attempts |= {k: None for k in tries if k.removeprefix(state_mod.LOOK) in looked.back_done}
    pm.attempts |= {k: int(tries.get(k) or 0) + 1 for k in [*again, *(state_mod.LOOK + f for f in looked.back_again)]}
    _waits(pm, looked)


def _waits(pm: _Matter, looked: look.Looked) -> None:
    """Each new email this run asked nothing about counts one more run of waiting; every other count ends. A record with
    no answers at all counts too: it is what the workspace sends when the day's look money is gone."""
    tries, mine = pm.ctx.attempts, state_mod.wait_key(pm.m.id, "")
    asked = {*looked.answers, *looked.unanswered, *looked.again, *looked.gone}
    waits = {
        k: int(tries.get(k) or 0) + 1 for f in pm.m.emails if (k := mine + str(f["id"])) and str(f["id"]) not in asked
    }
    pm.attempts |= {k: None for k in tries if k.startswith(mine)} | waits
    if due := sum(n == look.WAITS for n in waits.values()):
        pm.counts["looks_waiting"] += due
        pm.counts["matters_waiting"] += 1


def _unread_yet(pm: _Matter, read: set[str], looked: look.Looked) -> tuple[set[str], set[str]]:
    """Its new files this run did not get to: the offer papers past the most a run reads, and the emails not looked at."""
    past_cap = {str(f["id"]) for f in pm.m.named} - read
    return past_cap, {str(f["id"]) for f in pm.m.emails} - set(looked.answers) - looked.gone


def _finish(pm: _Matter, read: set[str], looked: look.Looked, p: Papers) -> dict[str, Any]:
    """The matter's cursor, its quiet files, its retry record and the files it did not read."""
    m = pm.m
    past_cap, waiting = _unread_yet(pm, read, looked)
    pm.counts["emails_waiting"] += len(waiting)
    kept = pm.kept | past_cap | waiting
    base = m.prior if m.prior is not None else arrivals.manifest_of(m.seeded)
    live = arrivals.manifest_of(m.files)
    rows = [{"id": fid, "modified": stamp} for fid, stamp in live.items() if fid not in kept]
    rows += [{"id": fid, "modified": base[fid]} for fid in sorted(kept) if fid in base]
    files = {fid: sorted({*pm.before(fid), *pm.sent.get(fid, [])}) for fid in sorted(pm.kept | past_cap)}
    heard = (set(pm.asked) & p.new) - kept  # asked about once, and read as new now: one of the rest from here on
    out = set(state_mod.wrongly_moved(pm.ctx.state, m.id)) - heard
    return {
        "matter": pm.matter,
        "groups": pm.groups,
        "notices": pm.notices,
        "held": pm.held,
        "attempts": pm.attempts,
        "cursor": rows,
        "quiet": sorted(m.quiet & kept),
        "retrying": {"number": pm.matter["number"], "title": pm.matter["title"], "files": files} if files else None,
        "not_read": sorted({str(f["id"]) for f in m.unnamed} - kept),
        "moves": {"since": pm.ctx.first_look, "files": sorted(looked.yes | heard), "out": sorted(out)}
        if looked.answers or looked.unanswered or looked.back_moved or looked.back_no or heard or out
        else None,
        "asked_back": pm.asked,
        "counts": dict(pm.counts),
        "outcomes": pm.outcomes,
    }


__all__ = [
    "EARLIER_ONLY",
    "FIRM_KEEPS",
    "FULL",
    "GAVE_UP",
    "NO_TAB",
    "NO_TEXT",
    "TAKEN_BACK",
    "TWICE",
    "UNSETTLED",
    "Context",
    "matter_plan",
]
