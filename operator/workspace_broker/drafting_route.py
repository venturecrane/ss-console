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
an email in no delivery's thread that asks for a change (``_CHANGE_ASK``) revises
the matter's one delivery of its class when every delivery of that class sits in
one thread (``sole_delivery``); two or more threads of deliveries draft afresh
as before, since which one he means is not in the store. A hand delivery SMD
recorded (``deliver_by_smd``) is a delivery here like any other. "Amended",
"updated" and "correct" name new work as often as a change ("prepare responses
to the amended set"), so in a new thread they are a change only when the email
also names the delivered document (``_names_delivery``).

A CHANGE EMAIL WITH AN "ALSO" IN IT (2026-12-02). A reply asking for changes to
filed discovery responses had one sentence of thirteen with "also" a few words
before "interrogatory" and no change word of its own, so ``drafting_new_ask``
read it as a new ask and a fresh first draft ran beside the filed responses.
Now an email matched to a delivery (or to SMD's hand filing) that asks for a
change (``_change_words``) and also has a sentence that reads as a new ask is
held for SMD whole (``change_beside_new_ask``): revising would drop the new ask
("their second set came in this morning") and drafting would drop the change.
The one exception revises, with or without a change verb: every such sentence
only says the filed answers or responses are faulty, from a closed list of
fault words, with no word that brings or asks for more paper
(``_faulty_existing``). An email with no change in it that asks for new
documents drafts afresh, as before.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Callable

from . import drafting_new_ask, drafting_revise_units as revise_units
from .drafting_threads import ThreadUnknown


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


#: A reply SMD takes by hand (both are in ``drafting_verbs.REFUSAL_OUR_CODES``).
FILED_BY_SMD = "prior_filed_by_smd"
SEVERAL_DRAFTS = "prior_several_drafts"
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


#: A change asked of what is already there (``sole_delivery``): the attorney's
#: own verb for changing a document, read by code, never by the model.
_CHANGE_ASK = re.compile(
    r"(?i)\b(?:revis(?:e|ed|ing|ion|ions)|edit(?:s|ed|ing)?|"
    r"chang(?:e|es|ed|ing)|fix(?:ed|ing)?|modif(?:y|ied|ying)|redo)\b"
)
#: Words a fresh request uses of NEW work as often as of a change ("the amended
#: complaint", "updated records", "the correct address"): a change only when the
#: email also names the delivered document (``_names_delivery``; review, 2026-12-02).
_LOOSE_ASK = re.compile(r"(?i)\b(?:amend(?:ed|ing|ment)?|updat(?:e|ed|ing)|correct(?:ed|ing|ion|ions)?)\b")
#: Words of a delivered file's name that name no document of its own.
_NAME_NOISE = frozenset({"draft", "attorney", "review", "notes", "docx", "with", "from", "plaintiff", "defendant"})


def _name_words(row: dict[str, Any]) -> set[str]:
    try:
        files = (json.loads(row.get("delivery_json") or "{}") or {}).get("files") or []
    except (TypeError, ValueError):
        return set()
    out: set[str] = set()
    for f in files:
        if isinstance(f, dict) and f.get("role", "draft") == "draft":
            words = re.findall(r"[a-z]{4,}", str(f.get("name") or "").lower())
            out |= {w[:6] for w in words if w not in _NAME_NOISE}
    return out


def _names_delivery(text: str, delivered: list[dict[str, Any]]) -> bool:
    """The email names a delivered document: two words of its file name (one
    when the name has one), compared on their first six letters."""
    said = {w[:6] for w in re.findall(r"[a-z]{4,}", (text or "").lower())}
    for row in delivered:
        words = _name_words(row)
        if words and len(words & said) >= min(2, len(words)):
            return True
    return False


#: New paper served, to be answered ("served amended interrogatories; please
#: prepare responses"): fresh work in a new thread, whatever change word it uses.
_SERVED = re.compile(r"(?i)\b(?:serv(?:e|ed|ing)|propound(?:ed|ing)?)\b")
_DRAFT_ASK = re.compile(r"(?i)\b(?:prepar(?:e|ing)|draft(?:ing)?)\b")
_SET_NO = re.compile(r"(?i)\bset\s+(one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\b")


def _set_numbers(names: list[str]) -> set[str]:
    return {m.lower() for n in names for m in _SET_NO.findall(n)}


def _another_set(text: str, delivered: list[dict[str, Any]]) -> bool:
    """The email names a set number no delivered file carries ("Set Two")."""
    said = _set_numbers([text or ""])
    if not said:
        return False
    names: list[str] = []
    for row in delivered:
        try:
            files = (json.loads(row.get("delivery_json") or "{}") or {}).get("files") or []
        except (TypeError, ValueError):
            continue
        names += [str(f.get("name") or "") for f in files if isinstance(f, dict)]
    return bool(said - _set_numbers(names))


def _change_words(text: str, delivered: list[dict[str, Any]]) -> bool:
    """The email asks to change a document: a change verb, or a loose one that
    names the delivered document."""
    if _CHANGE_ASK.search(text or ""):
        return True
    return bool(_LOOSE_ASK.search(text or "")) and _names_delivery(text, delivered)


def _asks_change(text: str, delivered: list[dict[str, Any]], attached: bool = False) -> bool:
    new_paper = _DRAFT_ASK.search(text or "") and (attached or _SERVED.search(text or ""))
    if new_paper or _another_set(text, delivered):
        return False  # new paper to answer (review r9, 2026-12-02), never a change to the filed set
    return _change_words(text, delivered)


#: A sentence that says the filed answers are faulty ("Also, the interrogatory
#: answers about the dates are off"): the existing paper, a closed list of fault
#: words, and none of the words that bring or ask for more paper.
_EXISTING = re.compile(r"(?i)\b(?:answers?|responses?)\b")
_FAULT = re.compile(r"(?i)\b(?:off|wrong|incorrect|missing|long|short|unclear|inaccurate)\b")
_MORE_PAPER = re.compile(
    r"(?i)\b(?:came|come|comes|sent|got|arrived?|mailed|received|serv(?:e|ed|ing)|new|more|additional|another|"
    r"second|third|fourth|fifth|\d+(?:st|nd|rd|th)|set\s+(?:no\.?\s*)?(?:\d+|one|two|three|four|five)|"
    r"respond(?:s|ed|ing)?|answer(?:ed|ing)|to\s+answer|prepar\w*|draft\w*)\b"
)


def _faulty_existing(sentence: str) -> bool:
    return bool(_EXISTING.search(sentence) and _FAULT.search(sentence) and not _MORE_PAPER.search(sentence))


def _only_faults(found: list[tuple[str, str]]) -> bool:
    """Every sentence that read as a new ask (``drafting_new_ask``) only says the
    filed answers are faulty: the email is about the filed paper."""
    return all(kind == "cue" and _faulty_existing(sentence) for kind, sentence in found)


def asks_new_job(text: str, rows: list[dict[str, Any]]) -> bool:
    """An email to a draft (``drafting_additions``) asks for a job of its own (or
    SMD's hold, ``route``): a new ask (``drafting_new_ask``) unless every
    new-reading sentence only says the filed answers are faulty."""
    found = drafting_new_ask.reasons(text, rows)
    return bool(found) and not _only_faults(found)


#: An email that asks to change the filed documents AND for new ones (SMD's,
#: ``drafting_verbs.REFUSAL_HAND_CODES``): never a silent revision that drops
#: the new ask, never a fresh draft that drops the change.
BOTH_ASKED = "change_beside_new_ask"


def _both_asked(job_id: str) -> RouteRefused:
    return RouteRefused(
        f"this email is in the thread of drafting job {job_id} and asks both to change its filed documents and "
        "for new documents; one job does not do both, so SMD takes the email; nothing was queued",
        BOTH_ASKED,
    )


def sole_delivery(
    delivered: list[dict[str, Any]], thread_of: Callable[[str], str] | None, text: str, attached: bool = False
) -> dict[str, Any] | None:
    """A CHANGE ASKED OUTSIDE THE THREAD (2026-12-02, three of the firm's
    revision asks ran as fresh drafts): an email not in any delivery's thread
    that asks to change a document (``_CHANGE_ASK``), asks for no new ones
    (``drafting_new_ask``, checked before), when every delivery of its class on
    the matter is one request's (one email thread): that request's newest
    delivery, revised in place. Two requests' deliveries on the matter: which
    one he means is not known, and the email drafts afresh as before. New
    paper to answer (a drafting verb with "served" or a document attached, or
    a set number never delivered) is never a change."""
    if not delivered or thread_of is None or not _asks_change(text, delivered, attached):
        return None
    threads = {thread_of(r["request_ref"]) or f"?{r['id']}" for r in delivered}
    return delivered[0] if len(threads) == 1 else None


def route(
    db: Any,
    lookup: Callable[[], Callable[[str], str] | None],
    envelope: dict[str, Any],
    revise_of: str,
    peer_uid: int | None,
) -> dict[str, Any] | RouteRefused | None:
    """The runner's ``revise`` block, None for a fresh draft, or a refusal.
    ``lookup`` gives the mailbox's conversation-id lookup as it stands now."""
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
            try:
                # a change asked outside the thread
                prior = sole_delivery(delivered, thread_of, text, bool(envelope.get("attachments")))
            except ThreadUnknown:
                return _unanswered()
        matched = [r for r in (prior, hand) if r is not None]
        found = drafting_new_ask.reasons(text, matched)
        if found:
            # More documents asked for in the same thread ("also prepare sets to
            # the school district"): a new job, never a change to the filed ones.
            # Unless every such sentence only says the filed answers are faulty
            # (2026-12-02): that email is about them. And an email that also asks
            # to change them is held for SMD whole: either job alone loses one ask.
            if not matched:
                return None
            if not _only_faults(found):
                return _both_asked(str(matched[0]["id"])) if _change_words(text, delivered) else None
        if prior is None:
            # A failed job's thread with nothing delivered in it: when SMD filed
            # its documents by hand, the reply is about them, never a fresh
            # redraft; an unfiled failure asked again drafts afresh.
            return _filed_by_smd(str(hand["id"])) if hand is not None and _smd_filed(db, hand) else None
    if whole_set:
        got = _route_set(db, delivered, prior, thread_of)
        if isinstance(got, dict) and len(got["units"]) > revise_units.MAX_UNITS:
            return RouteRefused(
                f"this email asks about the {len(got['units'])} sets filed as job {prior['id']}, more than one "
                f"revision takes ({revise_units.MAX_UNITS}), so SMD revises the sets; nothing was queued",
                SEVERAL_DRAFTS,
            )
        return got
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


def _route_set(
    db: Any, delivered: list[dict[str, Any]], prior: dict[str, Any], thread_of: Callable[[str], str] | None
) -> dict[str, Any] | RouteRefused:
    """Every document the request filed, by file id (``drafting_revise_units``),
    and every draft the thread's deliveries named as already on the matter."""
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
        return RouteRefused(
            f"the draft filed as job {bad} cannot be identified on the matter by file id, so the filed "
            f"{'sets' if prior.get('document_class') == 'discovery_set' else 'responses'} cannot be revised in "
            "place; nothing was queued",
            "prior_unidentified",
        )
    if holders:
        # Only the named draft of a holder job: its other files were not this request's.
        block["units"] = [
            u
            for u in block["units"]
            if u["prior_job_id"] not in holders or _stem(u["name"]) in holders[u["prior_job_id"]]
        ]
        block["prior_job_id"], block["folder_id"] = str(threaded[0]["id"]), str(threaded[0]["folder_id"])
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


__all__ = ["FILED_BY_SMD", "SEVERAL_DRAFTS", "RouteRefused", "route"]
