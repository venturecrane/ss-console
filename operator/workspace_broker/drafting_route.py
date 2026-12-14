"""REVISE OR DRAFT: ``drafting_job_submit``'s routing step (``drafting_verbs``
check 7), decided from the job store, never by the model.

A request is a revision when a draft of its class was DELIVERED on its matter
and the request email is in that delivery's email thread (the same Graph
conversation as the email that asked for the draft). Root may name the
delivered job (``revise_of``: the ops workspace's rehearsal). A thread that
could not be read refuses: queuing a fresh draft on a guess is the $56 re-read
of 2026-11-04.

A discovery response, and a propounded set (below), revises EVERY document its
request filed, one unit per file id (``drafting_revise_units``, 2026-11-21);
any other class revises its one filed draft, and a delivery of several drafts
of another class drafts afresh, as before.

A REPLY ON FILED PROPOUNDED SETS REVISES THEM (2026-11-26). A delivered
propounded-discovery job (``discovery_set``), the Operator's own or one SMD
recorded as delivered by hand (``jobs.drafting.deliver_by_smd``, its
``DELIVERY_PROVEN`` row), is revised whole like a response: every set the
thread's deliveries filed, by file id, to the propounded runner
(``revise/propounded_run.py``). ``prior_several_drafts`` remains only for a
delivery of more sets than one revision takes.

SMD'S HAND, NOT A FRESH DRAFT (2026-11-24). Two replies on one day in the thread
of propounded special interrogatories SMD had filed by hand (the Operator's own
job for them had failed, and the hand filing was never recorded as its delivery)
found no delivered draft in the thread and went on as fresh requests: one pulled
502 files to draft the sets again, the next had its words carried only into that
running redraft, and the filed sets the attorney was reading were never touched.
So a reply in the thread of a FAILED job of its class on the matter, with nothing
delivered there, is held for SMD (``prior_filed_by_smd``), and so was a reply to a
propounded-discovery delivery of several sets (``prior_several_drafts``, until
the propounded runner took them, above). Both are SMD's causes: recorded as owed in the same step, the
requester given the one sentence SMD's own work gets. SMD revises the filed
documents, or records the hand filing (``jobs.drafting.deliver_by_smd``) so the
next reply in the thread revises them in place.

A CHANGE ASKED IN A NEW THREAD (2026-12-02). An attorney who writes fresh
("please revise the responses to ...") rather than replying finds no delivery in
the thread, and the ask went on as a fresh draft of a document already filed. So
an email in no delivery's thread that asks for a change (``words.CHANGE_ASK``) revises
the matter's one delivery of its class when every delivery of that class sits in
one thread (``asked_delivery``). With two or more threads of deliveries it revises
the one request whose filed documents the email names (the kind of set and its
number, else the file's words), and when none or several are named SMD makes the
change (``prior_which_delivery``): a change ask is never drafted afresh
(2026-12-08: such an ask began drafting new responses to papers already
answered). A hand delivery SMD
recorded (``deliver_by_smd``) is a delivery here like any other. "Amended",
"updated" and "correct" name new work as often as a change ("prepare responses
to the amended set"), so in a new thread they are a change only when the email
also names the delivered document (``words.names_delivery``).

A REPLY THAT MAY ASK FOR MORE IS READ BY ITS OWN JOB (2026-12-13, the two-read
design of #4611). A reply in a delivery's thread that the first cut
(``drafting_new_ask``) lets through is queued as a fresh discovery job that
carries the delivery it replied to and code's facts about the thread
(``FreshReply``: ``reply_of`` and ``reply_facts``). That job's first step reads
what the reply asks (packs/law_ca/documents/reply_read.py); a change comes back
to the revision of that delivery by root's hand-back
(``drafting_hand_back``), which routes it here as ``revise_of`` and so never
meets the first cut again.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable

from . import drafting_ask_words as words, drafting_new_ask, drafting_reply_facts, drafting_revise_units as revise_units
from .drafting_threads import ThreadUnknown
from .job_lanes import LANE_SKILL
from .lane_takers import taken_by_workspace


class RouteRefused(str):
    """A routing refusal: its sentence, and the closed code it carries."""

    code: str

    def __new__(cls, reason: str, code: str) -> RouteRefused:
        out = super().__new__(cls, reason)
        out.code = code
        return out


def _unanswered() -> RouteRefused:
    return RouteRefused(
        "this email could not be matched to the email thread of the draft already filed on the matter "
        "(the mailbox did not answer), so it is not known whether it asks to revise that draft; "
        "nothing was queued",
        "mailbox_unanswered",
    )


class FreshReply(dict):
    """A fresh job for a reply in a delivery's thread that may ask for more (``drafting_new_ask``): its queue
    record carries ``reply_of`` (the delivered job it replied to) and ``reply_facts`` (``drafting_reply_facts``)."""

    @property
    def reply_of(self) -> str:
        return str(self["reply_of"])


def _fresh_reply(prior: dict[str, Any], delivered: list[dict[str, Any]]) -> FreshReply:
    """The reply's job, with the facts of every delivery of the class on the matter (a reply may change a set
    another request filed, as a revision may: ``_route_set``), the replied-to delivery first."""
    rows = [prior, *(r for r in delivered if r["id"] != prior["id"])]
    return FreshReply(reply_of=str(prior["id"]), reply_facts=drafting_reply_facts.facts(rows))


#: A reply SMD takes by hand (both are in ``drafting_verbs.REFUSAL_OUR_CODES``).
FILED_BY_SMD = "prior_filed_by_smd"
SEVERAL_DRAFTS = "prior_several_drafts"
#: A reply to a delivery that filed exhibit PDFs and their index: SMD makes the
#: change until the change lane applies ``jobs.drafting.exhibit_change``. WHY
#: (review 2026-12-02): revising the responses alone would leave the filed
#: exhibits and their index as they were, silently.
EXHIBITS_BY_SMD = "prior_exhibits_by_smd"
#: A change asked outside every delivery's thread, on a matter with several
#: requests' deliveries of the class, naming none of them alone: SMD makes it.
WHICH_DELIVERY = "prior_which_delivery"
#: The failed jobs of a class on a matter read for a thread match, newest first.
_FAILED_SQL = (
    "SELECT * FROM drafting_jobs WHERE matter_id=? AND document_class=? AND state='failed' "
    "ORDER BY created_at DESC LIMIT 10"
)


def _failed_on_matter(db: Any, matter_id: str, klass: str) -> list[dict[str, Any]]:
    conn = db._connect()
    try:
        return [dict(r) for r in conn.execute(_FAILED_SQL, (matter_id, klass))]
    finally:
        conn.close()


def _smd_filed(db: Any, row: dict[str, Any]) -> bool:
    """SMD filed this failed job's documents by hand: its delivery proof was
    written (``jobs.drafting.deliver_by_smd``, the hand path), SMD stopped it to
    take it over (``stopped_by_smd:``), or an owed item names it. Otherwise a
    later email is a retry of an unfiled failure, and drafts afresh."""
    if str(row.get("reason") or "").startswith("stopped_by_smd"):
        return True
    job_id = str(row["id"])
    conn = db._connect()
    try:
        for sql in _HAND_SQL:
            try:
                if conn.execute(sql, (job_id,) if "json_extract" in sql else (f"%{job_id}%",)).fetchone():
                    return True
            except sqlite3.OperationalError:
                continue  # a table not created on this seat yet records nothing
    finally:
        conn.close()
    return False


_HAND_SQL = (
    "SELECT 1 FROM audit_log WHERE action_type='DELIVERY_PROVEN' AND json_extract(metadata,'$.lane')='drafting' "
    "AND json_extract(metadata,'$.job_id')=? LIMIT 1",
    "SELECT 1 FROM smd_owed WHERE detail LIKE ? LIMIT 1",
)


def _filed_by_smd(job_id: str) -> RouteRefused:
    return RouteRefused(
        f"this email is in the thread of drafting job {job_id}, which failed and whose documents SMD filed by "
        "hand; nothing delivered by the Operator is on record to revise, so SMD revises the filed documents "
        f"(or records the hand filing: python -m jobs.drafting.deliver_by_smd {job_id}); nothing was queued",
        FILED_BY_SMD,
    )


def _which_delivery(threads: int) -> RouteRefused:
    return RouteRefused(
        f"this email asks to change a document already filed on the matter, which holds deliveries of this kind "
        f"from {threads} separate requests, and the email does not name one of them alone; SMD makes the change "
        "to the filed document; nothing was queued",
        WHICH_DELIVERY,
    )


def asked_delivery(
    delivered: list[dict[str, Any]], thread_of: Callable[[str], str] | None, text: str, attached: bool = False
) -> dict[str, Any] | RouteRefused | None:
    """A CHANGE ASKED OUTSIDE THE THREAD (2026-12-02, three of the firm's
    revision asks ran as fresh drafts): an email not in any delivery's thread
    that asks to change a document (``words.CHANGE_ASK``) and asks for no new ones
    (``drafting_new_ask``, checked after). New paper to answer (a drafting verb
    with "served" or a document attached, or a set number never delivered) is
    never a change: None, a fresh draft.

    Every delivery of the class on the matter one request's (one thread): that
    request's newest delivery, revised in place. Several requests' deliveries:
    the one request whose filed documents the email names most closely
    (``words.how_named``) is revised; when none or several do, SMD makes the change
    (``WHICH_DELIVERY``). A change ask is never drafted afresh: a second answer
    to papers already answered is the wrong document (2026-12-08, a "revise"
    ask for one of several delivered sets began drafting new responses)."""
    if not delivered or thread_of is None or not words.asks_change(text, delivered, attached):
        return None
    thread = {str(r["id"]): thread_of(r["request_ref"]) or f"?{r['id']}" for r in delivered}
    if len(set(thread.values())) == 1:
        return delivered[0]
    named = {rid: words.how_named(text, r) for rid, r in zip(thread, delivered, strict=True)}
    best = max(named.values())
    chosen = {thread[rid] for rid, n in named.items() if n == best}
    if best == 0 or len(chosen) != 1:
        return _which_delivery(len(set(thread.values())))
    return next(r for r in delivered if thread[str(r["id"])] in chosen)


def _exhibits_by_smd(db: Any, prior: dict[str, Any], got: Any) -> RouteRefused | None:
    """A whole-set reply whose filed jobs include one that filed exhibit PDFs:
    SMD's (``EXHIBITS_BY_SMD``); None otherwise."""
    if not isinstance(got, dict):
        return None
    jobs = sorted({str(prior["id"]), *(str(u.get("prior_job_id") or "") for u in got["units"])} - {""})
    with_exhibits = [j for j in jobs if any(f.get("role") == "exhibit" for f in db.proven_files(j) or [])]
    if not with_exhibits:
        return None
    return RouteRefused(
        f"this email is about the responses filed as job {with_exhibits[0]}, which filed exhibits "
        "and their index; SMD makes the change to the filed documents; nothing was queued",
        EXHIBITS_BY_SMD,
    )


def _workspace_takes(klass: str, taken: Callable[[str], bool]) -> bool:
    """The firm's workspace takes this class's revisions on this seat (``lane_takers``: the seat closed
    ``document-drafter.revise_<class>`` with ``taken_by: workrunner``, the runner gate's key)."""
    return taken(f"{LANE_SKILL['drafting']}.revise_{klass}")


def _for_workspace(db: Any, delivered: list[dict[str, Any]], prior: dict[str, Any], got: dict[str, Any]) -> dict:
    """A set revision the workspace makes: the block as routed, with the filed exhibits beside the
    sets (``files``, by file id and role) when any delivery it names filed them."""
    jobs = {str(prior["id"]), *(str(u.get("prior_job_id") or "") for u in got["units"])} - {""}
    exhibits = revise_units.exhibit_files(db, delivered, jobs)
    return {**got, "files": exhibits} if exhibits else got


def _asked_elsewhere(
    delivered: list[dict[str, Any]], thread_of: Callable[[str], str], envelope: dict[str, Any]
) -> dict[str, Any] | RouteRefused | None:
    """An email in no delivery's thread (``asked_delivery``): the delivery it changes, None for a
    fresh draft, or a refusal. More documents asked for, on every delivery's terms, stay a new
    job (``route``'s check after this) rather than SMD's change."""
    text = envelope["request_text"]
    try:
        asked = asked_delivery(delivered, thread_of, text, bool(envelope.get("attachments")))
    except ThreadUnknown:
        return _unanswered()
    if isinstance(asked, RouteRefused) and asked.code == WHICH_DELIVERY and drafting_new_ask.asks_new(text, delivered):
        return None
    return asked


def route(
    db: Any,
    lookup: Callable[[], Callable[[str], str] | None],
    envelope: dict[str, Any],
    revise_of: str,
    peer_uid: int | None,
    taken: Callable[[str], bool] = taken_by_workspace,
) -> dict[str, Any] | RouteRefused | None:
    """The runner's ``revise`` block, None for a fresh draft, or a refusal.
    ``lookup`` gives the mailbox's conversation-id lookup as it stands now.

    THE OLD ROUTE'S LIMITS ARE NOT THE WORKSPACE'S (2026-12-07). Responses filed with
    exhibits and a delivery of more sets than the old runner revises at once are
    SMD's by hand on the seat's own route. When the firm's workspace takes the
    class's revisions (``_workspace_takes``), it revises them itself, exhibits and
    index included, so the request is queued as the revision that waits for it. The
    switch is read only when one of those rules would refuse, so every other request
    routes byte for byte as before."""
    whole_set = envelope["document_class"] in revise_units.SET_CLASSES
    delivered = db.delivered_on_matter(
        envelope["matter"]["id"], envelope["document_class"], revise_units.MAX_JOBS if whole_set else 10
    )
    failed = [] if revise_of else _failed_on_matter(db, envelope["matter"]["id"], envelope["document_class"])
    thread_of = lookup() if (delivered or failed) else None
    if revise_of:
        if peer_uid != 0:
            return RouteRefused("revise_of is accepted from root only; nothing was queued", "revise_of_root_only")
        prior = next((r for r in delivered if r["id"] == revise_of), None)
        if prior is None:
            return RouteRefused(
                f"job {revise_of} is not a delivered draft of this class on this matter; nothing was queued",
                "revise_of_unknown",
            )
    else:
        if thread_of is None:
            return None
        try:
            here = thread_of(envelope["request_ref"])
            prior = next((r for r in delivered if here and thread_of(r["request_ref"]) == here), None)
            # The failed job's own email asked again is that request, as before
            # (a failed job does not hold its email): only a LATER email is about it.
            later = [r for r in failed if r["request_ref"] != envelope["request_ref"]]
            hand = (
                next((r for r in later if here and thread_of(r["request_ref"]) == here), None)
                if prior is None
                else None
            )
        except ThreadUnknown:
            return _unanswered()
        text = envelope["request_text"]
        if prior is None and hand is None:
            asked = _asked_elsewhere(delivered, thread_of, envelope)
            if isinstance(asked, RouteRefused):
                return asked
            prior = asked
        # Every delivery of the class on the matter, whichever thread filed it: a set filed there is never "never
        # filed" ("correct all RFP, RFA and SROG" in the SROG thread changes them all, ``_route_set``).
        if drafting_new_ask.asks_new(text, [*(r for r in (prior, hand) if r is not None), *delivered]):
            # More documents may be asked for in the same thread ("also prepare sets
            # to the school district"): a new job, never a change to the filed ones.
            # A filed discovery set's reply carries the delivery, so the job's reply
            # step reads what it asks (and hands any change back to the revision).
            if prior is not None and envelope["document_class"] == drafting_new_ask.REPLY_READ_CLASS and here:
                return _fresh_reply(prior, delivered)
            return None
        if prior is None:
            # A failed job's thread with nothing delivered in it: when SMD filed
            # its documents by hand, the reply is about them, never a fresh
            # redraft; an unfiled failure asked again drafts afresh.
            return _filed_by_smd(str(hand["id"])) if hand is not None and _smd_filed(db, hand) else None
    if whole_set:
        return _whole_set(
            db,
            delivered,
            prior,
            thread_of,
            lambda: _workspace_takes(envelope["document_class"], taken),
            envelope["request_text"],
        )
    files = db.proven_files(prior["id"])
    if not files or not prior.get("folder_id"):
        return RouteRefused(
            f"the draft filed as job {prior['id']} cannot be identified on the matter by file id, so it cannot be "
            "revised in place; nothing was queued",
            "prior_unidentified",
        )
    if sum(1 for f in files if f.get("role") == "draft") != 1:
        # This runner edits ONE filed draft (revise/run.py). Several drafts in one
        # delivery of a set class are revised whole by _route_set, above.
        return None
    return {"prior_job_id": prior["id"], "folder_id": prior["folder_id"], "files": files}


def _whole_set(
    db: Any,
    delivered: list[dict[str, Any]],
    prior: dict[str, Any],
    thread_of: Callable[[str], str] | None,
    workspace: Callable[[], bool],
    text: str = "",
) -> dict[str, Any] | RouteRefused:
    """A set class's revision: every filed set by file id, or the old route's refusal for SMD; never
    that refusal when the firm's workspace takes the class's revisions (``workspace``, read only then)."""
    got = _route_set(db, delivered, prior, thread_of, text)
    refused = _exhibits_by_smd(db, prior, got)
    sets = len(got["units"]) if isinstance(got, dict) else 0
    over = sets > revise_units.MAX_UNITS
    if isinstance(got, dict) and (refused is not None or over) and workspace():
        return _for_workspace(db, delivered, prior, got)
    if refused is not None:
        return refused
    if over:
        return RouteRefused(
            f"this email asks about the {sets} sets filed as job {prior['id']}, more than one "
            f"revision takes ({revise_units.MAX_UNITS}), so SMD revises the sets; nothing was queued",
            SEVERAL_DRAFTS,
        )
    return got


def _unidentified(bad: str, prior: dict[str, Any]) -> RouteRefused:
    return RouteRefused(
        f"the draft filed as job {bad} cannot be identified on the matter by file id, so the filed "
        f"{'sets' if prior.get('document_class') == 'discovery_set' else 'responses'} cannot be revised in "
        "place; nothing was queued",
        "prior_unidentified",
    )


def _route_set(
    db: Any,
    delivered: list[dict[str, Any]],
    prior: dict[str, Any],
    thread_of: Callable[[str], str] | None,
    text: str = "",
) -> dict[str, Any] | RouteRefused:
    """Every document the request filed, by file id (``drafting_revise_units``),
    and every draft the thread's deliveries named as already on the matter. A change
    that names kinds of paper takes every filed paper of those kinds on the matter
    (``revise_units.every_filed``), whichever thread filed it."""
    try:
        here = thread_of(prior["request_ref"]) if thread_of is not None else ""

        def in_thread(r: dict[str, Any]) -> bool:
            return r["id"] == prior["id"] or bool(here and thread_of and thread_of(r["request_ref"]) == here)

        threaded = [r for r in delivered if in_thread(r)]
        holders = _prior_holders(db, delivered, threaded)
        if isinstance(holders, RouteRefused):
            return holders
        block, bad = revise_units.collect(
            db, delivered, lambda r: in_thread(r) or str(r["id"]) in holders, notes_from=in_thread
        )
    except ThreadUnknown:
        return _unanswered()
    if block is None:
        return _unidentified(bad, prior)
    if holders:
        # Only the named draft of a holder job: its other files were not this request's.
        block["units"] = [
            u
            for u in block["units"]
            if u["prior_job_id"] not in holders or _stem(u["name"]) in holders[u["prior_job_id"]]
        ]
        block["prior_job_id"], block["folder_id"] = str(threaded[0]["id"]), str(threaded[0]["folder_id"])
    kinds = words.kinds_asked(text)
    if kinds is None or kinds:
        wide, bad = revise_units.every_filed(db, delivered, block, kinds)
        return _unidentified(bad, prior) if wide is None else wide
    return block


#: A served-set row the runner wrote for a set whose draft was already on the
#: matter (the runner's ``served.PRIOR``): named in the reply, not drafted again.
PRIOR = "prior_draft"


def _stem(name: str) -> str:
    n = " ".join(str(name).split())
    return (n[:-5] if n.lower().endswith(".docx") else n).casefold()


def _named_priors(rows: list[dict[str, Any]]) -> dict[str, set[str]]:
    """The delivered job id each named prior draft came from -> those drafts' names."""
    out: dict[str, set[str]] = {}
    for row in rows:
        try:
            sets = (json.loads(row.get("delivery_json") or "{}") or {}).get("served_sets") or []
        except ValueError:
            continue
        for s in sets:
            if isinstance(s, dict) and s.get(PRIOR) is True and s.get("document"):
                out.setdefault(str(s.get("prior_job") or ""), set()).add(_stem(s["document"]))
    return out


def _prior_holders(
    db: Any, delivered: list[dict[str, Any]], threaded: list[dict[str, Any]]
) -> dict[str, set[str]] | RouteRefused:
    """Job id -> the named drafts it filed: each delivery the thread's
    deliveries named, by its job id, as having filed a set's draft already on the
    matter (the runner names only an Operator delivery's draft, 2026-11-23). A
    named job that is not a delivery of this class on the matter, or whose proof
    does not hold that draft, refuses for SMD: revising the rest and dropping
    his change to it, silently, is not what was asked."""
    named = _named_priors(threaded)
    ids = {str(r["id"]) for r in delivered}
    for job, names in named.items():
        mine = (
            {_stem(f["name"]) for f in db.proven_files(job) or [] if f.get("role") == "draft"} if job in ids else set()
        )
        if not names <= mine:
            return RouteRefused(
                f"a draft the delivery named as already on the matter ({sorted(names - mine)[0]}) is not a proven "
                f"draft of job {job or '(none)'}, so it cannot be revised in place; nothing was queued",
                "prior_unidentified",
            )
    return {job: names for job, names in named.items() if job not in {str(r["id"]) for r in threaded}}


__all__ = ["EXHIBITS_BY_SMD", "FILED_BY_SMD", "SEVERAL_DRAFTS", "FreshReply", "RouteRefused", "route"]
