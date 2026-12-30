"""What the readers' lists for one matter become: the rows to write, the notices the firm is sent, what SMD
is told, the lane's state and the matter's cursor. Pure: the seat plan (``enter_plan``) reads, ``votes``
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
  paper was new. SMD is told, an agreed event once (``_Matter.heard``); what is not agreed may be a new thing about
  the same papers, so it is told each time.
* A NEW DOCUMENT WITH A PAGE OR ATTACHMENT NOBODY COULD READ, not a source of a row entered: held for SMD, also
  when an event of it is held for another reason; the firm told nothing. An EARLIER one is not told: it was judged
  when it was new, and whether it gave a row then is not known here.
* AGREED, WITH THE AMOUNT AND DATE OF A ROW SMD TOOK BACK from that plaintiff's tab (``take_back``): not entered, the
  firm told nothing, SMD told once.
* ONE FILE THAT WOULD ENTER ONE FIGURE ON TWO MATTERS (``Context.twice``): held for SMD, the firm told nothing. KNOWN
  LIMIT: one email saved to two matters in different runs, or as files whose bytes differ, is entered on both.
* A DOCUMENT THAT COULD NOT BE READ: its own three tries (``attempts.json``), then the firm and SMD are told.

THE EMAILS LOOKED AT (``look``): a yes makes an email an offer paper from the next run on, and it stays new until then.
A no lets it go. One with no answer stays new, and one that could not be fetched has a paper's three tries. No one is
told of any of them.

One sitting decides: a document that was read is never read again as new, whatever came of it. What rests
only on papers saved earlier is not entered and told to no one: they were judged when they were new.

SMD hears by count, with the matter's number (``events_for_smd``, of which ``papers_for_smd`` are papers that
could not be read, which the delivered verdict's proof block carries to the hourly triage:
``offer_check.proof``); what each one is about is kept in ``held.json``.

A DOCUMENT LEFT FOR THE NEXT SITTING (``later``: this one's reads would have passed the job's spend limit) stays
NEW, no try is counted, and SMD hears once per document.

A RECORD READ UNDER OTHER INSTRUCTIONS (``votes.ASKS``) decides nothing: its documents stay NEW, no try is
counted, nothing is entered or sent to the firm, and SMD hears once per document.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from smokeball_connector.layout_sections import ROWS

from .. import arrivals
from . import (
    look,
    messages,
    notice as notice_mod,
    quotes,
    rows as rows_mod,
    scan as scan_mod,
    state as state_mod,
    votes,
)
from .votes import ACCEPTANCE, Agreed, Papers, Question

GAVE_UP = "the Operator could not read it after three tries"
NO_TAB = "this file has no Negotiation Details tab"
FIRM_KEEPS = "the firm keeps this tab itself"
FULL = f"all {ROWS} rows of the tab are filled"
TWICE = "the same file is saved to two matters and would be entered on both"
TAKEN_BACK = "SMD took this very amount and date off the tab"
NO_TEXT = "a page or attachment has no readable text"
#: What the firm is told of a figure the readers agree on but not on its day or its row.
UNSETTLED = "its date, or the row it belongs on, could not be settled"
#: The keys a kept document carries once SMD was told that it was read under other instructions, or not read
#: for the job's spend limit.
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

    def hold(self, fid: str, about: dict[str, Any], reason: str, files: list[str]) -> None:
        """One thing SMD looks at (``held.json``), counted for the run's proof block."""
        self.counts["events_for_smd"] += 1
        self.counts["papers_for_smd"] += int(about["kind"] == "unread")
        self.held.append({"matter_id": self.m.id, "matter_number": self.matter["number"], "file_id": fid,
                          "file": self.meta(fid)["name"], "files": files, **about, "reason": reason,
                          "held_by": "code"})  # fmt: skip

    def heard(self, about: dict[str, Any], reason: str, sources: list[votes.Source]) -> bool:
        """SMD was already told of this very event, for this reason, from one of these papers (``held.json``); of one
        it took back itself, from any paper."""
        files, same = {f for f, _n in sources}, ("tab", "side", "cents", "date", "row")
        return any(
            h.get("matter_id") == self.m.id and h.get("reason") == reason
            and (reason == TAKEN_BACK or files & set(state_mod.held_files(h)))
            and (h.get("kind") == ACCEPTANCE) == (about["kind"] == ACCEPTANCE)
            and all(h.get(k) == about[k] for k in same)
            for h in self.ctx.holds
        )  # fmt: skip

    def asked(self, about: dict[str, Any]) -> bool:
        """SMD was already told of a mention of this side's figure on this matter, whatever paper mentions it."""
        same = {"matter_id": self.m.id, **{k: about[k] for k in ("kind", "side", "cents")}}
        return any(all(h.get(k) == v for k, v in same.items()) for h in self.ctx.holds)

    def outcome(self, status: str, about: dict[str, Any], sources: list[votes.Source], reason: str = "") -> None:
        fid, message = sources[0] if sources else ("", -1)
        self.outcomes.append({"status": status, "matter_id": self.m.id, "file_id": fid, "message": message,
                              "files": sorted({f for f, _n in sources}), **about, "reason": reason})  # fmt: skip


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
    if _taken_back(pm, t, e):
        return TAKEN_BACK
    if not rows_mod.operator_kept(t.tab):
        return FIRM_KEEPS
    at = t.holder(e.said["side"], e.cents, e.said["date"])
    if at is not None:
        return f"row {at + 1} of the tab already holds that amount and date"
    if a.barred:
        return a.barred
    return FULL if max(t.rows, default=-1) + 1 >= ROWS else ""


def _taken_back(pm: _Matter, t: _Tab, e: votes.Entry) -> bool:
    """SMD took a row with this side's amount and date off this plaintiff's tab (``take_back``)."""
    kept = state_mod.load(pm.ctx.state / state_mod.TAKEN_BACK, {}).get(pm.m.id) or []
    return any(
        x.get("clears") and x["status"] != "refused" and int(x["plaintiff_index"] or 0) == int(t.tab.get("plaintiff_index") or 0)
        and rows_mod.holds(x["clears"], e.said["side"], e.cents, e.said["date"])
        for x in kept
    )  # fmt: skip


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
                           "earlier": _earlier(a.sources, p)})  # fmt: skip
    return row


def _quiet(pm: _Matter, sources: list[votes.Source], p: Papers, when: str) -> bool:
    """Its new papers are a never-seen matter's files from before the watch, which the firm has had: never
    announced as new. Nor is old news."""
    new = {f for f, _n in sources} & p.new
    return bool(new) and (new <= pm.m.quiet or _old_news(pm, sources, p, when))


def _old_news(pm: _Matter, sources: list[votes.Source], p: Papers, when: str) -> bool:
    """An event from before emails were looked at, which this run's papers show only in the thread some looked-at
    email quotes: the firm had it in its day. One that such an email itself makes, or encloses, came late and is
    announced; so is one an offer-named paper shows."""
    new = [(f, n) for f, n in sources if f in p.new]
    past = bool(when) and when < pm.ctx.first_look
    return past and all(f in pm.m.moved and n in messages.quoted(p.docs[f].text, p.docs[f].ext) for f, n in new)


def _earlier(sources: list[votes.Source], p: Papers) -> bool:
    """One of its papers is an earlier one: the firm heard of the event when that paper was new."""
    return any(p.judged(f) for f, _n in sources)


def _say(pm: _Matter, p: Papers, sources: list[votes.Source], about: dict[str, Any], reason: str,
         event: dict[str, Any] | None = None, firm_reason: str = "") -> None:  # fmt: skip
    """SMD told once, and the firm as well when ``event`` is given: "not entered, please check"."""
    fid = sources[0][0] if sources else ""
    pm.hold(fid, about, reason, sorted({f for f, _n in sources}))
    if (
        event is None
        or _earlier(sources, p)
        or _quiet(pm, sources, p, about["date"])
        or pm.told(sources, about["cents"])
    ):
        return
    rec = {"event": event, "status": "not_entered", "reason": firm_reason or reason}
    fn = notice_mod.acceptance if event["kind"] == ACCEPTANCE else None
    doc = pm.meta(fid)
    text = fn(pm.matter, doc, event, rec) if fn else notice_mod.compose(pm.matter, doc, rec)
    pm.notices.append({"type": "fixed", "text": text, "matter": pm.matter})


def _settled(pm: _Matter, a: Agreed, tabs: dict[int, _Tab], p: Papers) -> None:
    """One agreed event: entered, already there, or told."""
    e = a.entries[0]
    side, cents, when = e.said["side"], e.cents, e.said["date"]
    tab = e.key[0] if e.key else None
    t = tabs.get(id(votes.tab_of(tab, p)))
    about = {"tab": tab, "side": side, "kind": e.said["kind"], "cents": cents, "date": when, "row": e.said["row"]}
    if e.said["row"] is not None and t is not None:
        row = t.rows.get(e.said["row"] - 1) or {}
        same_day = cents is None and str(row.get(f"{'demand' if side == 'ours' else 'offer'}_date") or "")[:10] == when
        if same_day or rows_mod.same_amount(row, side, cents):
            has = str(row.get(f"{'demand' if side == 'ours' else 'offer'}_date") or "")[:10]
            why = (
                "" if has == when else f"row {e.said['row']} of the tab dates it {has or 'nowhere'}, its papers {when}"
            )
            pm.outcome("already_present", about, a.sources, why)
            if why and not pm.heard(about, why, a.sources):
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
    if pm.heard(about, why, a.sources):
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


def _asked(pm: _Matter, q: Question, p: Papers) -> None:
    said, why = q.said, "; ".join(q.why)
    kind = "mention" if q.mention else said.get("kind", "")
    about = {"tab": q.tab, "side": said.get("side", ""), "kind": kind, "cents": q.cents, "date": q.date, "row": None}
    pm.outcome("surfaced", about, q.sources, why)
    if q.mention and pm.asked(about):
        return
    event = _event(_payer([said], p), said["kind"], q.cents, q.date, bool(q.date)) if q.firm else None
    _say(pm, p, q.sources, about, why, event, UNSETTLED)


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
    pm = _Matter(ctx, m)
    pm.counts["matters_seeded"] += int(m.seed)
    fids = [d["file_id"] for d in docs]
    # Tries an earlier release counted for events its reads had not settled: one sitting decides now.
    pm.attempts |= {k: None for k in ctx.attempts if state_mod.held_file(k) in fids}
    _emails(pm, looked)
    if ctx.stale:
        _kept_new(pm, fids, _STALE)
        return _finish(pm, set(fids), looked)
    _kept_new(pm, [d["file_id"] for d in docs if "later" in d], _LATER)
    for d in docs:
        if "failed" in d:
            _failed(pm, d["file_id"])
        elif "later" not in d:
            pm.counts["docs_read"] += 1
            pm.attempts[d["file_id"]] = None
    agreed, questions = votes.settle(reads, p)
    tabs = {id(t): _Tab.of(t) for t in p.tabs}
    for a in agreed:
        _settled(pm, a, tabs, p)
    for q in questions:
        _asked(pm, q, p)
    _unread(pm, [d["file_id"] for d in docs if "failed" not in d and "later" not in d], p)
    return _finish(pm, set(fids), looked)


def _emails(pm: _Matter, looked: look.Looked) -> None:
    """A yes keeps the email new for the next run; one not fetched for now counts its try and is asked for again."""
    pm.kept |= looked.yes | looked.again
    pm.attempts |= {fid: int(pm.ctx.attempts.get(fid) or 0) + 1 for fid in looked.again}
    pm.attempts |= {fid: None for fid in {*looked.answers, *looked.gone} & set(pm.ctx.attempts)}


def _finish(pm: _Matter, read: set[str], looked: look.Looked) -> dict[str, Any]:
    """The matter's cursor, its quiet files, its retry record and the files it did not read."""
    m = pm.m
    past_cap = {str(f["id"]) for f in m.named} - read
    waiting = {str(f["id"]) for f in m.emails} - set(looked.answers) - looked.gone
    pm.counts["emails_waiting"] += len(waiting)
    kept = pm.kept | past_cap | waiting
    base = m.prior if m.prior is not None else arrivals.manifest_of(m.seeded)
    live = arrivals.manifest_of(m.files)
    rows = [{"id": fid, "modified": stamp} for fid, stamp in live.items() if fid not in kept]
    rows += [{"id": fid, "modified": base[fid]} for fid in sorted(kept) if fid in base]
    files = {fid: sorted({*pm.before(fid), *pm.sent.get(fid, [])}) for fid in sorted(pm.kept)}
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
        "moves": {"since": pm.ctx.first_look, "files": sorted(looked.yes)} if looked.answers else None,
        "counts": dict(pm.counts),
        "outcomes": pm.outcomes,
    }


__all__ = [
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
