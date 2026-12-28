"""What the seat makes of the firm's workspace's record for one negotiation watch run, read fresh: every
check, then every write it would make (``enter_by_workspace``'s ``plan``). Writes nothing.

In this order, each refusal writing nothing:

1. THE SAME RUN. The seat works the run out again (``view.job_view``: the files to read, their bytes, the
   tabs of their matters); what the workspace saw (``seen``) must be it, or ``Changed`` (it reads again).
2. THE FLOOR. Every planned file is in the record, read or failed; a file the workspace added is one of its
   matter's other new files, and a run reads at most ``scan.MAX_DOCS``. Otherwise ``Refused``.
3. THE BYTES. Each document read is the file the seat fetched again by id (its sha256), or ``Changed``.
   Its text is the seat's own (``doc_text``, no model); a scan's comes from its kept transcriptions.
4. THE DECISION, on the seat (``decide``, ``place``): an event two of the three reads agree on in every
   answer, each held to the document, and the row it goes on. A record whose reads answered other
   instructions than this seat's (``named.ASKS``) decides nothing: its documents stay new.

What each decision becomes (rows, notices, the lane's state, the cursor) is ``enter_outcomes``. A
hold-and-check run of given documents (``dry_given``) decides the same way and writes nothing at all.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import arrivals
from ..hand_delivery import Refused
from ..workspace_plan import PlanRefused
from ..workspace_write import Changed, Transient
from . import decide, enter_outcomes, plan_budget, plan_by_workspace, scan as scan_mod, state as state_mod
from . import view as view_mod
from .named import ASKS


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


def firm_of(env: dict[str, Any], seat: Any = None) -> decide.Firm:
    """Who the firm is. Its own mail domains, the whole-domain grants of its organization roster, which the
    broker reads from the seat's customer.yaml (the envelope's ``firm_domains``, or the broker's root view
    for a run with no job): code holds a read to them, so a run that names none refuses. And, with ``seat``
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
    return decide.Firm(domains=domains, names=tuple(dict.fromkeys(names)))


def _floor(v: view_mod.View, docs: list[dict[str, Any]]) -> dict[str, str]:
    """Step 2: every planned file in the record; each added one a new file of its matter. ``{file: matter}``."""
    planned = {fid: mid for mid, fid in v.planned}
    given = {d["file_id"] for d in docs}
    missing = sorted(set(planned) - given)
    if missing:
        raise Refused(f"the record leaves out {len(missing)} planned file(s) ({missing[0]} first): every one is read")
    if len(docs) > scan_mod.MAX_DOCS:
        raise Refused(f"a run reads at most {scan_mod.MAX_DOCS} documents; the record has {len(docs)}")
    where = dict(planned)
    for fid in sorted(given - set(planned)):
        mid = next((m.id for m in v.matters.values() if fid in {str(f["id"]) for f in m.unnamed}), None)
        if mid is None:
            raise Refused(f"file {fid} is not one of a matter's new files in this run")
        where[fid] = mid
    return where


def _docs(
    v: view_mod.View, recs: list[dict[str, Any]], where: dict[str, str], seat: Any, scratch: Path
) -> dict[str, decide.Doc]:
    """Step 3: each document read, as the seat reads it, its bytes the record's."""
    out = {}
    for d in recs:
        fid = d["file_id"]
        if fid not in v.docs:
            v.docs[fid] = view_mod.read_doc(seat, v.matters[where[fid]], fid, scratch)
        got = v.docs[fid]
        if "failed" in d:
            continue
        if "unreadable" in got:
            raise Refused(f"document {fid} gives the seat no text ({got['unreadable']}); send it as failed")
        if got["sha256"] != d["sha256"]:
            raise Changed(f"document {fid} changed since the workspace read it; read it again")
        out[fid] = view_mod.doc_text.as_doc(got)
    return out


def decided(
    lane: Any,
    v: view_mod.View,
    recs: list[dict[str, Any]],
    where: dict[str, str],
    docs: dict[str, decide.Doc],
    firm: decide.Firm,
    asks: str,
) -> list[dict[str, Any]]:
    """Step 4, per matter the run looked at: its writes, notices, state, cursor and outcomes."""
    state = state_mod.state_dir(getattr(lane, "state_dir", None))
    ctx = enter_outcomes.Context(state=state, firm=firm, today=view_mod.today(), notified=scan_mod.retrying(state))
    ctx.stale = asks != ASKS

    def planned() -> list[dict[str, Any]]:
        out = []
        for m in v.matters.values():
            rm = {"docs": [d for d in recs if where.get(d["file_id"]) == m.id]}
            mine = {fid: doc for fid, doc in docs.items() if where.get(fid) == m.id}
            out.append(enter_outcomes.matter_plan(ctx, m, v.tabs.get(m.id) or [], rm, mine))
        return out

    out = planned()
    while more := _twice(recs, where, out) - ctx.twice:  # another file of the same event may take a held one's place
        ctx.twice |= more
        out = planned()
    return out


def _twice(recs: list[dict[str, Any]], where: dict[str, str], out: list[dict[str, Any]]) -> frozenset[str]:
    """The files whose same bytes, saved to two matters, would enter an event on both: one event is one
    matter's, so neither is entered and SMD says which. Only this run's files are compared: a copy that comes
    to its second matter in a later run is not caught here."""
    entered = {o["file_id"] for mp in out for o in mp["outcomes"] if o["status"] == "enter"}
    matters: dict[str, set[str]] = {}
    for d in recs:
        if d["file_id"] in entered:
            matters.setdefault(str(d["sha256"]), set()).add(where[d["file_id"]])
    return frozenset(d["file_id"] for d in recs if len(matters.get(str(d.get("sha256")), ())) > 1)


def plan(lane: Any, job_id: str, env: dict[str, Any], fields: dict[str, Any], scratch: Path) -> dict[str, Any]:
    """Every check, then every write the seat would make (JSON, no bytes)."""
    seat = plan_by_workspace.open_seat(lane)
    firm = firm_of(env)
    # The plan read's kept reads, read only: the listings come back from them, and what the check below rests
    # on (the planned documents, their matters' tabs) is read fresh (``view.job_view``, ``plan_budget``).
    ck = plan_budget.Checkpoint(plan_budget.root_of(lane, job_id), write=False)
    v = view_mod.job_view(lane, env, seat, scratch, ck)
    if v.seen != fields["seen"]:
        raise Changed(
            "what this run reads changed since the workspace read it (its files or tabs); read the plan again"
        )
    where = _floor(v, fields["documents"])
    if ck.root is not None:  # a matter of a document the workspace added is decided against its tabs as they are
        view_mod.refresh_tabs(v, seat, env, set(where.values()) - {mid for mid, _ in v.planned})
    docs = _docs(v, fields["documents"], where, seat, scratch)
    return {
        "matters": decided(lane, v, fields["documents"], where, docs, firm, fields["asks"]),
        "cents": fields["cents"],
        "counts": {"matters_total": len(v.matters) + len(v.skipped), "left": v.left},
    }


def dry_given(lane: Any, fields: dict[str, Any], scratch: Path) -> dict[str, Any]:
    """A hold-and-check run of given documents, with no job: decided as a run would decide them, against
    the tabs as they are now. Writes nothing, anywhere."""
    recs = fields["documents"]
    env = view_mod.env_of_seat(lane)
    seat = plan_by_workspace.open_seat(lane)
    firm = firm_of(env)
    v = view_mod.given_view(lane, env, seat, scratch, [d["file_id"] for d in recs], known=False)
    if v.not_found:
        raise Refused(f"{len(v.not_found)} file(s) are on no matter the seat looked at ({v.not_found[0]} first)")
    where = {fid: mid for mid, fid in v.planned}
    docs = _docs(v, recs, where, seat, scratch)
    return {"matters": decided(lane, v, recs, where, docs, firm, fields["asks"])}


__all__ = ["decided", "dry_given", "firm_of", "plan"]
