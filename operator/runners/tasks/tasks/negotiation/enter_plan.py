"""What the seat makes of the firm's workspace's record for one negotiation watch run, read fresh: every
check, then every write it would make (``enter_by_workspace``'s ``plan``). Writes nothing.

In this order, each refusal writing nothing:

1. THE SAME RUN. The seat works the run out again (``view.task_view``: the files to read, their bytes, the
   tabs of their matters); what the workspace saw (``seen``) must be it, or ``Changed`` (it reads again).
2. THE FLOOR. Every planned file is in the record, read, failed or left for later, and nothing else; every matter with one
   that was read has its readers' lists, and no other matter has. Otherwise ``Refused``.
3. THE BYTES. Each document read is the file the seat fetched again by id (its sha256), or ``Changed``.
   Its text is the seat's own (``doc_text``, no model); a scan's comes from its kept transcriptions.
4. THE DECISION, on the seat (``votes``): an event enough readers gave identically, each entry held to the
   papers. A record made under other instructions than this seat's (``votes.ASKS``) decides nothing: its
   documents stay new. An answer about an email (``look``) is taken only for one this run asked about; an earlier
   one (``View.back``) that moves money, and the papers saved beside it, are in the papers each entry is held to,
   as the workspace's readers had them.

What each decision becomes (rows, notices, the kind's state, the cursor) is ``enter_outcomes``. A
hold-and-check run of given documents (``dry_given``) decides the same way and writes nothing at all.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import arrivals
from ..hand_delivery import Refused
from ..workspace_plan import PlanRefused
from ..workspace_write import Changed, Transient
from . import (
    enter_outcomes,
    look,
    messages,
    plan_budget,
    plan_by_workspace,
    quotes,
    scan as scan_mod,
    state as state_mod,
)
from . import view as view_mod, votes


def staff_names(seat: Any) -> list[str]:
    """Each of the firm's people by first and last name from the seat's staff list, for the readers: a letter
    to the firm is often addressed to a person. One that cannot be read now is ``Transient`` (the same command
    again goes on)."""
    try:
        rows = arrivals.paged(arrivals.getter(seat), "/staff", pause=0)
    except Exception as exc:
        raise Transient(f"the firm's staff list could not be read now ({type(exc).__name__})") from exc
    names = (" ".join(str((p or {}).get(k) or "").strip() for k in ("firstName", "lastName")).strip() for p in rows)
    return list(dict.fromkeys(n for n in names if n))


def firm_of(env: dict[str, Any], seat: Any = None) -> quotes.Firm:
    """Who the firm is. Its own mail domains, the whole-domain grants of its organization roster, which the
    broker reads from the seat's customer.yaml (the envelope's ``firm_domains``, or the broker's root view
    for a run with no task): code holds a read to them, so a run that names none refuses. And, with ``seat``
    (the plan read), the names the readers are shown: the ones the seat authors (``firm_names``) and its
    staff's."""
    domains = frozenset(str(d).strip().lower() for d in env.get("firm_domains") or [] if str(d).strip())
    if not domains:
        raise PlanRefused(
            "no_firm_domain",
            "the run names no firm mail domain (the seat's organization roster grants no @domain, or the run "
            "was queued before the broker carried it), so no read of who sent a message can be checked",
        )
    names = [str(n) for n in env.get("firm_names") or [] if str(n).strip()]
    names += staff_names(seat) if seat is not None else []
    return quotes.Firm(domains=domains, names=tuple(dict.fromkeys(names)))


def _floor(v: view_mod.View, fields: dict[str, Any]) -> dict[str, str]:
    """Step 2: ``{file: matter}`` of the planned files, when the record is of exactly this run."""
    where = {fid: mid for mid, fid in v.planned}
    given = {d["file_id"]: d for d in fields["documents"]}
    if set(given) != set(where):
        missing, more = sorted(set(where) - set(given)), sorted(set(given) - set(where))
        raise Refused(
            f"the record leaves out {len(missing)} planned file(s) and has {len(more)} not planned "
            f"({(missing or more)[0]} first): every planned file is in it, and no other"
        )
    read = {where[fid] for fid, d in given.items() if "sha256" in d}
    listed = {m["matter"] for m in fields["matters"]}
    if fields["asks"] == votes.ASKS and listed != read:
        raise Refused(f"the readers' lists are of {len(listed)} matter(s); {len(read)} have a document that was read")
    return where


def _docs(v: view_mod.View, recs: list[dict[str, Any]]) -> dict[str, quotes.Doc]:
    """Step 3: each document read, as the seat reads it, its bytes the record's."""
    out = {}
    for d in recs:
        fid = d["file_id"]
        got = v.docs[fid]
        if "sha256" not in d:
            continue
        if "unreadable" in got:
            raise Refused(f"document {fid} gives the seat no text ({got['unreadable']}); send it as failed")
        if got["sha256"] != d["sha256"]:
            raise Changed(f"document {fid} changed since the workspace read it; read it again")
        out[fid] = view_mod.doc_text.as_doc(got)
    return out


def _papers(
    v: view_mod.View, mid: str, new: dict[str, quotes.Doc], firm: quotes.Firm, yes: frozenset[str], asked: set[str]
) -> votes.Papers:
    """``yes``: the earlier emails that move money. Each, and a paper beside one, is an earlier paper. Neither these nor
    those of a run before (``asked``) were ever read as new, so the firm has not heard of what they show: they are
    with the papers ``near``."""
    back = [d for d in v.back if d["matter_id"] == mid and yes & set(d["when"])]
    earlier = [*(v.earlier.get(mid) or []), *back]
    docs = {**{d["file_id"]: view_mod.doc_text.as_doc(d) for d in earlier}, **new}
    split = {fid: messages.split(d.text, d.ext) for fid, d in docs.items()}
    m = v.matters[mid]
    near = frozenset(str(f["id"]) for f in m.files if str(f["id"]) in docs and not m.offer_paper(f)) - set(new)
    near |= {d["file_id"] for d in back} | (asked & set(docs))
    return votes.Papers(docs, split, frozenset(new), view_mod.in_order(v.tabs.get(mid) or []), firm, near)


def decided(work_kind: Any, v: view_mod.View, fields: dict[str, Any], firm: quotes.Firm) -> list[dict[str, Any]]:
    """Steps 2 to 4, per matter the run looked at: its writes, notices, state, cursor and outcomes."""
    recs, where = fields["documents"], _floor(v, fields)
    docs = _docs(v, recs)
    reads = {m["matter"]: m["reads"] for m in fields["matters"]}
    state = state_mod.state_dir(getattr(work_kind, "state_dir", None))
    ctx = enter_outcomes.Context(state=state, today=view_mod.today(), notified=scan_mod.retrying(state))
    ctx.first_look = str(state_mod.moves(state).get(state_mod.SINCE) or ctx.today)
    ctx.stale = fields["asks"] != votes.ASKS
    looked = {mid: _looked(v, m, fields["looked"], reads.get(mid) or [], ctx.attempts) for mid, m in v.matters.items()}
    new = {mid: {f: d for f, d in docs.items() if where[f] == mid} for mid in v.matters}
    papers = {
        mid: _papers(v, mid, new[mid], firm, looked[mid].back_yes, state_mod.asked_back(state, mid))
        for mid in v.matters
    }

    def planned() -> list[dict[str, Any]]:
        return [
            enter_outcomes.matter_plan(
                ctx,
                m,
                [d for d in recs if where[d["file_id"]] == mid],
                reads.get(mid) or [],
                papers[mid],
                looked[mid],
            )
            for mid, m in v.matters.items()
        ]

    out = planned()
    while more := _twice(recs, where, out) - ctx.twice:  # another event may take a held one's place
        ctx.twice |= more
        out = planned()
    return out


def _looked(
    v: view_mod.View, m: scan_mod.Matter, answers: dict[str, bool | None], reads: list[dict[str, Any]],
    tries: dict[str, int],
) -> look.Looked:  # fmt: skip
    """What came of the emails of ``m`` this run looks at. One with no answer to its third look is a yes. So is one
    that a reader, given it as background, finds an event in and in no other paper: nothing rests on it this run."""
    mine = {str(f["id"]) for f in m.emails} & set(v.emails)
    gone = mine & v.gone
    unread = {fid for fid in mine if "unreadable" in v.emails[fid]}
    asked = {fid: answers[fid] for fid in mine - unread if fid in answers}
    missed = {fid for fid, moves in asked.items() if moves is None}
    last = {fid for fid in missed if int(tries.get(state_mod.LOOK + fid) or 0) + 1 >= scan_mod.MAX_ATTEMPTS}
    shown = [{f for f, _n in votes.sources_of(e)} for r in reads for e in r["events"]]
    found = last | {fid for files in shown if files <= mine for fid in files}
    given = {fid: fid in found or bool(moves) for fid, moves in asked.items() if fid in found or moves is not None}
    back = _looked_back(v, m, answers, tries)
    return look.Looked(given, frozenset(missed - set(given)), frozenset(unread - gone), frozenset(gone), **back)


def _looked_back(
    v: view_mod.View, m: scan_mod.Matter, answers: dict[str, bool | None], tries: dict[str, int]
) -> dict[str, frozenset[str]]:
    """What came of the earlier emails of ``m`` this run asks about (``look.Looked``'s ``back_`` fields). One that gave
    no answer, or could not be fetched, has three tries in all. At the third, a silent one is read at the matter's next
    reading, for no reader of this run was given it; one not fetched is let go, and no one is told. One the record does
    not name is left as it is."""
    shown = {d["file_id"] for d in v.back if "look" in d and d["matter_id"] == m.id}
    said = {fid: answers[fid] for fid in shown if fid in answers}
    silent = {fid for fid, moves in said.items() if moves is None}
    chosen = {str(f["id"]) for f in m.back}
    never = chosen & v.back_gone
    unfetched = chosen - shown - never - {d["file_id"] for d in v.earlier.get(m.id) or []}
    last = {fid for fid in silent | unfetched if int(tries.get(state_mod.LOOK + fid) or 0) + 1 >= scan_mod.MAX_ATTEMPTS}
    return {
        "back_yes": frozenset(fid for fid, moves in said.items() if moves),
        "back_no": frozenset(fid for fid, moves in said.items() if moves is False),
        "back_again": frozenset((silent | unfetched) - last),
        "back_silent": frozenset(silent & last),
        "back_gone": frozenset(never | (unfetched & last)),
    }


def _twice(
    recs: list[dict[str, Any]], where: dict[str, str], out: list[dict[str, Any]]
) -> frozenset[enter_outcomes.Figure]:
    """The figures that files of the same bytes, saved to two matters, would enter on both: one event is one matter's,
    so neither is entered and SMD says which. Two figures in one such email are two events, one to each. Only this
    run's files are compared: a copy that comes to its second matter in a later run is not caught here."""
    sha = {d["file_id"]: d["sha256"] for d in recs if "sha256" in d}
    at: dict[tuple[str, str, int | None], set[enter_outcomes.Figure]] = {}
    for o in (o for mp in out for o in mp["outcomes"] if o["status"] == "enter"):
        for fid in (f for f in o["files"] if f in sha):
            at.setdefault((sha[fid], o["side"], o["cents"]), set()).add((fid, o["side"], o["cents"]))
    return frozenset(x for same in at.values() if len({where[f] for f, _s, _c in same}) > 1 for x in same)


def plan(work_kind: Any, task_id: str, env: dict[str, Any], fields: dict[str, Any], scratch: Path) -> dict[str, Any]:
    """Every check, then every write the seat would make (JSON, no bytes)."""
    seat = plan_by_workspace.open_seat(work_kind)
    firm = firm_of(env)
    # The plan read's kept reads, read only: the listings come back from them, and what the check below rests
    # on (the planned documents, their matters' tabs) is read fresh (``view.task_view``, ``plan_budget``).
    ck = plan_budget.Checkpoint(plan_budget.root_of(work_kind, task_id), write=False)
    v = view_mod.task_view(work_kind, env, seat, scratch, ck)
    if v.seen != fields["seen"]:
        raise Changed(
            "what this run reads changed since the workspace read it (its files or tabs); read the plan again"
        )
    matters = decided(work_kind, v, fields, firm)
    waiting = sum(mp["counts"].get("emails_waiting", 0) for mp in matters)
    micros = fields["look_micros"]
    return {
        "matters": matters,
        "cents": fields["cents"],
        #: On the day it was decided, whenever it is written.
        "look_spend": {"day": view_mod.today(), "micros": micros} if micros is not None else None,
        "counts": {"matters_total": len(v.matters) + len(v.skipped), "left": v.left, "emails_waiting": waiting},
    }


def dry_given(work_kind: Any, fields: dict[str, Any], scratch: Path) -> dict[str, Any]:
    """A hold-and-check run of given documents, with no task: decided as a run would decide them, against
    the tabs as they are now. Writes nothing, anywhere."""
    env = view_mod.env_of_seat(work_kind)
    seat = plan_by_workspace.open_seat(work_kind)
    firm = firm_of(env)
    ids = [d["file_id"] for d in fields["documents"]]
    v = view_mod.given_view(work_kind, env, seat, scratch, ids, known=False)
    if v.not_found:
        raise Refused(f"{len(v.not_found)} file(s) are on no matter the seat looked at ({v.not_found[0]} first)")
    return {"matters": decided(work_kind, v, fields, firm)}


__all__ = ["decided", "dry_given", "firm_of", "plan"]
