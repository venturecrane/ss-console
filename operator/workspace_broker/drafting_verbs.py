"""The ``drafting_*`` broker verbs: the request edge of the drafting job (a
mediation brief, propounded discovery, discovery responses, a memo or a
deposition outline a firm administrator asks the Operator to draft).

A parallel copy of ``demand_verbs`` minus the re-run, registered the same way:
``verbs.py`` declares each verb's peer classes and checks them before handing
the request here, and asserts at import that its drafting rows and ``VERBS``
below agree. Like the ledger, it imports nothing from the demand lane: the two
intake helpers both lanes use are this lane's own copies in
``drafting_intake.py``, pinned to demand's behavior by a parity test.

Peer gating, per verb (identical to demand):

    drafting_job_submit    gateway PID (the agent's tool call; the overlay sets
                           requested_by / request_ref from the turn's verified
                           inbound, never from the model) OR uid 0
    drafting_job_status    gateway PID, agent uid, or uid 0. Root gets the full
                           row; everyone else the projection.
    drafting_allowance     gateway PID, agent uid, or uid 0.
    drafting_job_record    uid 0 only (the runner daemon)
    drafting_job_resume    uid 0 only, with NO agent tool.
    drafting_job_add_to_request  gateway PID (the words are read from the seat's
                           request index for the turn's verified email, never
                           from the model) OR uid 0; see drafting_additions.py.

THE SUBMIT CHECKS, in order, none of which spends anything:
1. the envelope is exactly ``drafting_ledger.validate_envelope``'s shape;
2. the skill ``document-drafter`` is LISTED and ENABLED on this seat;
3. a per-cycle allowance is authored (``drafting_allowance_per_cycle``);
4. the requester is a Named Administrator (``scope.admins``);
5. the document class is in the skill's ``enabled_classes`` (a class not
   listed is refused with a sentence the skill relays to the requester;
   checked after the requester, so a non-admin learns nothing of it);
6. the filing target is the matter itself or the authored rehearsal matter;
7. REVISE OR DRAFT (``_route``, 2026-11-04): a request email in the thread of
   a draft of its class DELIVERED on the matter revises that draft in place
   (the queue file carries ``revise``: the filed files by id, from the
   delivery proof); a thread the mailbox cannot read refuses, never a guess;
   a discovery response revises EVERY document its request filed, one unit
   per file id (``drafting_revise_units``, 2026-11-21);
8. the cycle's allowance has a draft left (a revision counts no draft);
9. no unfinished draft of the same class on the matter (re-checked in the
   ledger's write transaction, with the request-email duplicate).

Audit rows carry ids, counts, classes and states, never the request text.
"""

from __future__ import annotations

import functools
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from . import job_measures
from . import delivery_proof, drafting_additions, drafting_finish, drafting_progress, library_setup_verbs
from . import drafting_hand_back, drafting_lane_held, drafting_waiting, handover, page_store_meta, smd_owed
from .audit_ledger import _iso_utc
from .broker_context import BrokerContext
from .cycle_window import AnchorInvalid
from .drafting_intake import operator_library_number, resolve_request_graph_id
from .drafting_route import (
    EXHIBITS_BY_SMD,
    FILED_BY_SMD,
    SEVERAL_DRAFTS,
    WHICH_DELIVERY,
    FreshReply,
    RouteRefused,
    route,
)
from .drafting_threads import ThreadUnknown, graph_thread_of
from .drafting_ledger import (
    ALLOWANCE_KEY,
    AUDIT_TYPE,
    CAP_KEY,
    CLASS_LABEL,
    CLASSES_KEY,
    DOCUMENT_CLASSES,
    HAND_BACK_KEY,
    REPORT_LISTS,
    SKILL_NAME,
    STATES,
    DraftingLedger,
    EnvelopeError,
    SubmitRefused,
    incoming_delivery,
    validate_envelope,
)
from .medchron_ledger import admins_from_customer_yaml, cycle_from_customer_yaml
from . import seat_config

#: The audit types, spelled as literals here so a reader (and the producer
#: manifest's token check) finds them in this file; pinned to the ledger's.
AUDIT_TYPES = {
    "submitted": "DRAFTING_JOB_SUBMITTED",
    "running": "DRAFTING_JOB_RUNNING",
    "held": "DRAFTING_JOB_HELD",
    "delivered": "DRAFTING_JOB_DELIVERED",
    "failed": "DRAFTING_JOB_FAILED",
}
#: A person asked the runner to re-run a failed job. NOT a transition.
RESUME_AUDIT_TYPE = "DRAFTING_JOB_RESUME_REQUESTED"
#: A running job's progress note moved its stage or count. NOT a transition.
PROGRESS_AUDIT_TYPE = "DRAFTING_JOB_PROGRESS"
if AUDIT_TYPES != AUDIT_TYPE:
    raise RuntimeError("drafting_verbs.AUDIT_TYPES and drafting_ledger.AUDIT_TYPE disagree")
if PROGRESS_AUDIT_TYPE != drafting_progress.AUDIT_TYPE:
    raise RuntimeError("drafting_verbs.PROGRESS_AUDIT_TYPE and drafting_progress.AUDIT_TYPE disagree")

#: The skill setting naming the library matter's id (the same key and value
#: the demand lane authors), the one matter a rehearsal may file on.
REHEARSAL_MATTER_KEY = "rehearsal_matter_id"

_PACIFIC = ZoneInfo("America/Los_Angeles")

VERBS = (
    "drafting_job_submit",
    "drafting_job_status",
    "drafting_allowance",
    "drafting_job_record",
    "drafting_job_resume",
    "drafting_job_add_to_request",
)


def drafting_skill_settings(path: str | Path) -> dict[str, Any] | None:
    """The drafting skill's authored settings, or None unless the seat LISTS
    the skill and does not disable it. Omission is refusal (ADR 0035)."""
    try:
        doc = seat_config.load(Path(path), encoding="utf-8", on_missing="raise") or {}
    except Exception:  # noqa: BLE001 - an unreadable seat config enables nothing
        return None
    for persona in doc.get("personas") or []:
        for skill in (persona or {}).get("skills") or []:
            if not isinstance(skill, dict) or skill.get("name") != SKILL_NAME:
                continue
            if skill.get("enabled") is False:
                return None
            settings = skill.get("settings")
            return settings if isinstance(settings, dict) else {}
    return None


def allowance_of(settings: dict[str, Any] | None) -> int | None:
    value = (settings or {}).get(ALLOWANCE_KEY)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def enabled_classes_of(settings: dict[str, Any] | None) -> frozenset[str]:
    """The classes the seat switched on. Authored as a comma-separated string
    (skill settings are scalars, ADR 0075); a YAML list is read the same way.
    Unauthored is none; an unknown name switches nothing on."""
    value = (settings or {}).get(CLASSES_KEY)
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        return frozenset()
    return frozenset(c.strip() for c in value if isinstance(c, str) and c.strip() in DOCUMENT_CLASSES)


#: A change email that met a revision of the same filed documents still running
#: (2026-11-26): owed to SMD. Since 2026-12-02 the broker no longer answers it:
#: the change waits for that revision and runs after it (``drafting_waiting``).
#: A change a running job could not take and that could not wait for it: SMD's.
ADDITION_LEFT = "addition_not_kept"
#: Kept so an owed item recorded under it still reads, and the overlay's list.
REVISION_UNDERWAY = "revision_underway"
#: The same email's revision failed after filing some new versions: SMD resumes
#: it; a fresh job would make the same edits twice.
PARTLY_FILED = "revision_partly_filed"
#: The closed ``code`` each submit refusal carries beside its ``reason``, so the
#: overlay answers the firm from a code, never from the reason's prose. The
#: firm's own causes (the overlay words each one plainly for the requester):
REFUSAL_FIRM_CODES = frozenset({"not_admin", "class_not_enabled", "allowance_spent", "underway"})
#: SMD's side: the request is with SMD to put right. ``_refused`` records it as
#: work SMD owes in the same step (``smd_owed``; the shortfall pipe pages and the
#: hourly triage lists it until closed) and says so (``smd_told``); only then is
#: the requester given the normal acknowledgment, never told of our failure.
REFUSAL_OUR_CODES = frozenset(
    {
        "envelope_invalid",
        "lane_not_enabled",
        "cycle_unreadable",
        "allowance_unauthored",
        "admins_unreadable",
        "filing_target",
        "revise_of_root_only",
        "cap_root_only",
        "revise_of_unknown",
        "mailbox_unanswered",
        "prior_unidentified",
        "request_graph_unresolved",
        FILED_BY_SMD,
        SEVERAL_DRAFTS,
        REVISION_UNDERWAY,
        PARTLY_FILED,
    }
) | {EXHIBITS_BY_SMD, WHICH_DELIVERY}
#: SMD's hand work on filed documents (``drafting_route``): the refusal's sentence,
#: which names job ids only, rides on the owed item so SMD sees which job.
REFUSAL_HAND_CODES = frozenset(
    {FILED_BY_SMD, SEVERAL_DRAFTS, EXHIBITS_BY_SMD, WHICH_DELIVERY, REVISION_UNDERWAY, PARTLY_FILED}
)
#: The same request email already queued a job: not a refusal of the request.
REFUSAL_DUPLICATE_CODE = "already_queued"
REFUSAL_CODES = REFUSAL_FIRM_CODES | REFUSAL_OUR_CODES | {REFUSAL_DUPLICATE_CODE}


class DraftingVerbs:
    def __init__(
        self,
        ledger: DraftingLedger | None,
        *,
        customer_yaml: str,
        audit_append: Any,
        thread_of: Callable[[str], str] | None = None,
        thread_source: Callable[[], Callable[[str], str] | None] | None = None,
    ) -> None:
        self.ledger = ledger
        self.customer_yaml = customer_yaml
        self._audit_append = audit_append
        #: Revise-mode routing (2026-11-04): an email's conversation id.
        self.thread_of = thread_of
        #: The same lookup, resolved when a request is routed, not when the
        #: broker is built. The broker builds these verbs BEFORE it connects
        #: its mailbox (server.py), so a lookup captured at build time was None
        #: for the broker's whole life: from 11-05 to 11-21 no request on the
        #: A&P seat was ever routed as a revision.
        self._thread_source = thread_source
        #: How long ``drafting_job_add_to_request`` waits for the runner's daemon.
        self.add_wait_seconds = drafting_additions.WAIT_SECONDS

    @classmethod
    def build(cls, broker: BrokerContext, *, audit_db_path: str | None, queue_dir: str | None) -> DraftingVerbs:
        """Enabled only when the audit ledger is and the entrypoint exported
        the drafting queue dir (SMD_DRAFTING_QUEUE_DIR)."""
        writer = broker.ledger
        ledger = (
            DraftingLedger(audit_db_path, queue_dir) if audit_db_path and queue_dir and writer is not None else None
        )

        def audit_append(row: dict[str, Any]) -> Any:
            if writer is None:
                raise ValueError("drafting verbs have no audit ledger on this broker")
            return writer.append(row)

        return cls(
            ledger,
            customer_yaml=str(broker.customer_path),
            audit_append=audit_append,
            thread_source=lambda: graph_thread_of(getattr(broker, "msgraph", None)),
        )

    def _thread_lookup(self) -> Callable[[str], str] | None:
        """The conversation-id lookup as the broker stands NOW (None: no mailbox)."""
        if self.thread_of is not None:
            return self.thread_of
        return self._thread_source() if self._thread_source is not None else None

    @property
    def _db(self) -> DraftingLedger:
        if self.ledger is None:
            raise ValueError("drafting ledger not configured on this broker")
        return self.ledger

    def _audit(self, action_type: str, metadata: dict[str, Any], matter_ref: str | None) -> None:
        self._audit_append(
            {
                "action_type": action_type,
                "actor": "workspace-broker",
                "actor_role": "broker",
                "skill_name": SKILL_NAME,
                "matter_ref": matter_ref,
                "metadata": json.dumps(metadata, sort_keys=True, separators=(",", ":")),
            }
        )

    # -- dispatch ------------------------------------------------------------
    def handle(self, action: str, request: dict[str, Any], peer_uid: int | None) -> dict[str, Any]:
        if self.ledger is None:
            raise ValueError("drafting ledger not configured on this broker")
        if action == "drafting_allowance":
            return self._allowance(request)
        if action == "drafting_job_status":
            return self._status(request, full=peer_uid == 0)
        if action == "drafting_job_submit":
            return self._submit(request, peer_uid)
        if action == "drafting_job_record":
            return self._record(request)
        if action == "drafting_job_resume":
            return self._resume(request)
        if action == "drafting_job_add_to_request":
            return drafting_additions.add_to_request(
                self._db, self._audit, request, wait=self.add_wait_seconds, now=_iso_utc, owe=self._owe_addition,
                owe_left=lambda env: smd_owed.owe_drafting(self._db._db_path, self._audit_append, env, ADDITION_LEFT),
                keep=functools.partial(drafting_waiting.keep, self),
            )  # fmt: skip
        raise ValueError(f"unsupported drafting action: {action}")

    # -- allowance ------------------------------------------------------------
    def _allowance(self, request: dict[str, Any]) -> dict[str, Any]:
        try:
            anchor, effective_from = cycle_from_customer_yaml(self.customer_yaml)
        except AnchorInvalid as exc:
            return {"ok": True, "authored": False, "invalid": True, "reason": str(exc)}
        # The clock read once, before the allowance's own writes move a test's clock.
        exclude, now = str(request.get("exclude_job_id") or ""), self._now()
        settings = drafting_skill_settings(self.customer_yaml)
        state = self._db.allowance(
            allowance_of(settings), anchor_day=anchor, effective_from=effective_from, exclude=exclude
        )
        month, cents = self._cents_this_month(exclude, now)
        return {
            "ok": True,
            **state,
            "enabled_classes": sorted(enabled_classes_of(settings)),
            "cents_used": cents,
            "cents_month": month,
            # What happens past the allowance, read as the submit reads it (``job_measures.overage``).
            "overage": job_measures.overage(),
        }

    #: The clock the spend month is read on (a test fixes it on the instance).
    _now = staticmethod(lambda: datetime.now(timezone.utc))

    def _cents_this_month(self, exclude: str, now: datetime | None = None) -> tuple[str, int]:
        """("YYYY-MM", cents) written in the current Pacific calendar month,
        without ``exclude`` (the runner's monthly spend budget's window)."""
        local = (now or self._now()).astimezone(_PACIFIC)
        start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        nxt = (start + timedelta(days=32)).replace(day=1)

        def utc(dt: datetime) -> str:
            wall = datetime(dt.year, dt.month, 1, tzinfo=_PACIFIC)
            return wall.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

        return start.strftime("%Y-%m"), self._db.spend_between(utc(start), utc(nxt), exclude)

    # -- status ---------------------------------------------------------------
    def _status(self, request: dict[str, Any], *, full: bool) -> dict[str, Any]:
        job_id = str(request.get("job_id") or "")
        if job_id:
            row = self._db.read(job_id)
            if row is None:
                return {"ok": True, "job": None}
            return {"ok": True, "job": row if full else DraftingLedger.project(row)}
        return {"ok": True, "jobs": [DraftingLedger.project(r) for r in self._db.recent(20)]}

    # -- submit ---------------------------------------------------------------
    def _filing_target_ok(self, envelope: dict[str, Any], settings: dict[str, Any]) -> bool:
        """The job files on the matter it reads, or on the authored rehearsal
        matter (its id in the skill's settings AND the firm's library number)."""
        file_to = envelope["file_to"]
        if file_to is None or file_to["id"] == envelope["matter"]["id"]:
            return True
        library = operator_library_number(self.customer_yaml)
        library_id = str(settings.get(REHEARSAL_MATTER_KEY) or "").strip().lower()
        return bool(
            library and library_id and file_to["number"] == library and file_to["id"].strip().lower() == library_id
        )

    def _route(
        self, envelope: dict[str, Any], revise_of: str, peer_uid: int | None
    ) -> dict[str, Any] | RouteRefused | None:
        """REVISE OR DRAFT (``drafting_route``): the runner's ``revise`` block,
        None for a fresh draft, or a refusal sentence carrying its code."""
        return route(self._db, self._thread_lookup, envelope, revise_of, peer_uid)

    def _owe_addition(self, row: dict[str, Any], request_ref: str, state: str) -> bool:
        """An addition to a draft whose job had ended: work SMD owes, recorded
        in the same step (``smd_owed``); the requester is never told of it."""
        return smd_owed.owe_addition(
            self._db._db_path,
            self._audit_append,
            job_id=str(row["id"]),
            request_ref=request_ref,
            document_class=str(row["document_class"]),
            matter_number=str(row["matter_number"]),
            state=state,
        )

    def _refused(self, raw: Any, reason: str, code: str, **extra: Any) -> dict[str, Any]:
        """A refusal. An our-side cause is recorded as work SMD owes in this same
        step (``smd_owed``), and the answer says whether it was (``smd_told``):
        the overlay answers it with the normal acknowledgment only then."""
        db_path = self.ledger._db_path if self.ledger is not None else None
        ref = str(raw.get("request_ref") or "") if isinstance(raw, dict) else ""
        if code == "envelope_invalid" and smd_owed.first_invalid(db_path, ref):
            # The model's own call was malformed: it is told what is wrong and
            # corrects it. Owed only when the same email fails validation again.
            extra["correct_call"] = True
        elif code in REFUSAL_OUR_CODES:
            note = reason if code in REFUSAL_HAND_CODES else ""
            extra["smd_told"] = smd_owed.owe_drafting(db_path, self._audit_append, raw, code, note=note)
        return {"ok": True, "accepted": False, "reason": reason, "code": code, **extra}

    def _submit(self, request: dict[str, Any], peer_uid: int | None = None, *, waited: bool = False) -> dict[str, Any]:
        raw = request.get("envelope") or {}
        refused = functools.partial(self._refused, raw)
        try:
            envelope = validate_envelope(raw)
        except EnvelopeError as exc:
            return refused(str(exc), "envelope_invalid")
        revise_of = str(raw.get("revise_of") or "") if isinstance(raw, dict) else ""
        hand_back = str(raw.get(HAND_BACK_KEY) or "") if isinstance(raw, dict) else ""
        if hand_back:
            handed = self._hand_back(envelope, revise_of, hand_back, peer_uid)
            if handed is not None:
                return handed if handed.get("ok") else refused(handed["reason"], handed["code"])
        # SMD's per-job cost cap is SMD's act: the overlay's envelope never
        # carries it, and a caller that is not root may not set one (a cap set
        # by the agent could stop a firm's job short).
        if CAP_KEY in envelope and peer_uid != 0:
            return refused(f"{CAP_KEY} is accepted from root only; nothing was queued", "cap_root_only")
        settings = drafting_skill_settings(self.customer_yaml)
        if settings is None:
            return refused(
                "the drafting lane is not enabled on this seat (document-drafter is not listed); nothing was queued",
                "lane_not_enabled",
            )
        klass = envelope["document_class"]
        try:
            anchor, effective_from = cycle_from_customer_yaml(self.customer_yaml)
        except AnchorInvalid as exc:
            return refused(str(exc), "cycle_unreadable")
        state = self._db.allowance(allowance_of(settings), anchor_day=anchor, effective_from=effective_from)
        if not state["authored"]:
            return refused(
                f"no drafting allowance is authored for this seat ({ALLOWANCE_KEY}); nothing was queued",
                "allowance_unauthored",
            )
        admins = admins_from_customer_yaml(self.customer_yaml)
        if not admins:
            return refused(
                "the seat's administrator list (scope.admins) is empty or could not be read, so who may "
                "request a draft cannot be established; nothing was queued",
                "admins_unreadable",
            )
        if envelope["requested_by"] not in admins:
            return refused(
                "a draft may only be requested by one of the firm's Named Administrators, and the "
                "requester on this submission is not one of them; nothing was queued",
                "not_admin",
            )
        # After the requester check, so someone who may not ask never learns
        # which classes the firm has switched on.
        if klass not in enabled_classes_of(settings):
            label = CLASS_LABEL[klass]
            return refused(
                f"{label[0].upper()}{label[1:]} isn't switched on for your firm; nothing was queued",
                "class_not_enabled",
            )
        if not self._filing_target_ok(envelope, settings):
            return refused(
                "a draft is filed on the matter it reads, or on the firm's own authored "
                "library matter for a rehearsal; that filing target is neither, so nothing was queued",
                "filing_target",
            )
        # A draft of this class still running on the matter: an email about the
        # filed documents reaches it too (the overlay carries the words there,
        # ``underway_job_id``), whether the filed ones are revised or SMD's.
        also = {"underway_job_id": r} if (r := self._db.active_on_matter(envelope["matter"]["id"], klass)) else {}
        revise = self._route(envelope, revise_of, peer_uid)
        if isinstance(revise, RouteRefused):
            return refused(str(revise), revise.code, **(also if revise.code in REFUSAL_HAND_CODES else {}))
        # A reply its own job reads first (``drafting_route.FreshReply``): a fresh job, not a revision.
        reply, revise = (revise, None) if isinstance(revise, FreshReply) else (None, revise)
        # A hand-back is the attorney's own change, never SMD's redo (``drafting_hand_back``).
        started_by = "" if hand_back else drafting_finish.smd_started(request, revise_of, peer_uid, waited)
        asked = envelope  # as he sent it: a change kept waiting is carried again when it runs
        if revise is not None:
            envelope = drafting_additions.with_carried_words(envelope, self._db.read(revise["prior_job_id"]))
        # A revision is the delivered draft finished as asked: no draft is
        # counted, so a spent allowance never blocks it (its spend is capped).
        # A reply's own job may draft nothing (it may only change the filed sets): it counts once it delivers.
        if revise is None and reply is None and state["remaining"] <= 0 and not job_measures.lifted():
            return refused(
                f"this cycle's drafting allowance is spent ({state['used']} of {state['allowance']} in "
                f"{state['cycle']}); nothing was queued",
                "allowance_spent",
            )
        try:
            job_id = self._db.submit(
                envelope, allowance=state["allowance"], anchor_day=anchor, effective_from=effective_from,
                revise=revise, reply=reply, hand_back=hand_back,
            )  # fmt: skip
        except SubmitRefused as exc:
            # A hand-back never waits as the email's change: the work runner asks again when the other revision ends.
            return self._ledger_refused(refused, exc, asked if revise is not None and not hand_back else None)
        # A job for the same email and class answers an owed item recorded for it.
        smd_owed.close_for_job(self._db._db_path, envelope["request_ref"], klass, envelope["matter"]["number"], job_id)
        out = self._accepted(job_id, envelope, state["remaining"], revise, started_by)
        return {**out, **also} if revise is not None else out

    def _hand_back(
        self, envelope: dict[str, Any], revise_of: str, source: str, peer_uid: int | None
    ) -> dict[str, Any] | None:
        """Root's hand-back of a reply's change (``drafting_hand_back``): None to go on and route it as
        ``revise_of``; the job already handed back (``repeat``); or why it is refused."""
        if peer_uid != 0:
            return {"ok": False, "reason": "a hand-back is accepted from root only; nothing was queued",
                    "code": "revise_of_root_only"}  # fmt: skip
        conn = self._db._connect()
        try:
            done = drafting_hand_back.existing(conn, source)
        finally:
            conn.close()
        if done is not None:
            return {"ok": True, "accepted": True, "job_id": done, "repeat": True, "mode": "revise"}
        why = drafting_hand_back.check(self._db.read(source), envelope, revise_of)
        return {"ok": False, "reason": f"{why}; nothing was queued", "code": "envelope_invalid"} if why else None

    def _ledger_refused(
        self, refused: Callable[..., dict[str, Any]], exc: SubmitRefused, revision: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """The ledger's own refusal, decided in its write transaction.
        ``revision``: the change email as he sent it, when it was routed as one."""
        if exc.underway and revision is not None:
            # Another revision of the same filed documents is running: this
            # change waits for it and runs on what it files (``drafting_waiting``).
            return drafting_waiting.accepted(
                drafting_waiting.keep(self, revision, str(exc.job_id)), revision, exc.job_id
            )
        extra: dict[str, Any] = {"job_id": exc.job_id} if exc.job_id else {}
        if exc.partly_filed:
            return refused(f"{exc}; nothing new was queued", PARTLY_FILED)
        if exc.underway:
            code = "underway"
            extra["underway"] = True
        elif exc.job_id:
            code = REFUSAL_DUPLICATE_CODE
            # The matter that email's draft is queued on: the same matter is
            # the same request, another is a second request one email cannot
            # start (the overlay says which; the ledger's rule is unchanged).
            extra.update(drafting_waiting.queued_facts(self._db, exc.job_id))
        else:
            code = "allowance_spent"  # the ledger's own re-check
        return refused(f"{exc}; nothing new was queued", code, **extra)

    def _accepted(
        self, job_id: str, envelope: dict[str, Any], remaining: int, revise: dict[str, Any] | None, by: str = ""
    ) -> dict[str, Any]:
        """The submitted row's audit (``by``: ``drafting_finish.smd_started``, as ``started_by``) and the agent's answer."""
        klass = envelope["document_class"]
        mode = {"mode": "revise" if revise else "draft", **({"revise_of": revise["prior_job_id"]} if revise else {})}
        self._audit(
            AUDIT_TYPES["submitted"],
            {
                "job_id": job_id,
                "matter_number": envelope["matter"]["number"],
                "file_to_other_matter": envelope["file_to"] is not None,
                "document_class": klass,
                "allowance_remaining": remaining,
                "requested_by": envelope["requested_by"],
                "request_ref": envelope["request_ref"],
                **mode,
                **({"started_by": by} if by else {}),
            },
            envelope["matter"]["id"],
        )
        return {
            "ok": True,
            "accepted": True,
            "job_id": job_id,
            "state": "submitted",
            "document_class": klass,
            # The number the envelope validated, echoed so the overlay's
            # acknowledgment names the matter the job was queued on.
            "matter_number": envelope["matter"]["number"],
            "allowance_remaining": remaining,
            **mode,
        }

    # -- the runner's report and a person's resume ---------------------------------
    def _record(self, request: dict[str, Any]) -> dict[str, Any]:
        job_id = str(request.get("job_id") or "")
        state = str(request.get("state") or "")
        fields = request.get("fields")
        if not job_id or state not in STATES or not isinstance(fields, dict):
            raise ValueError("drafting_job_record requires job_id, a known state, and a fields object")
        fields = dict(fields)
        if drafting_progress.is_note(state, fields):
            # Where a running job is (``drafting_progress``): an audit row only
            # when the stage or the count moved, so a frozen count reads as a stall.
            row = self._db.record(job_id, state, fields)
            if row.get("moved"):
                note = {"job_id": job_id, "stage": row.get("stage"), "progress": row.get("progress")}
                self._audit(PROGRESS_AUDIT_TYPE, note, row["matter_id"])
            return {"ok": True, "job": DraftingLedger.project(row)}
        store = page_store_meta.take(fields)  # audit-only: the job's page-store counts
        by = drafting_finish.take_finished_by(state, fields)  # audit-only (drafting_finish.py)
        row = self._db.record(job_id, state, dict(fields))
        if row.get("prev_state") == state:
            drafting_lane_held.audit(self, job_id, state, row, fields)  # the lane gate's hold note
            drafting_waiting.run_after(self, row)  # a retried record finishes a release a raise cut short
            return {"ok": True, "job": DraftingLedger.project(row)}
        meta: dict[str, Any] = {
            "job_id": job_id,
            "state": state,
            "document_class": row["document_class"],
            "cents": row["cents"],
            "reason": row["reason"],
            "folder_id": row["folder_id"],
        }
        # The STORED report after this record (merged in the ledger), counted
        # only when this record carried one.
        stored = json.loads(row["delivery_json"]) if row.get("delivery_json") else None
        delivery = stored if incoming_delivery(dict(fields)) is not None else None
        if isinstance(delivery, dict):
            meta["files"] = [
                {"name": f.get("name"), "size": f.get("size"), "role": f.get("role")}
                for f in (delivery.get("files") or [])
                if isinstance(f, dict)
            ][:20]
            # Counts only: a marker or a caption line can carry a client fact.
            for key in REPORT_LISTS:
                if isinstance(delivery.get(key), list):
                    meta[f"{key}_count"] = len(delivery[key])
        self._audit(AUDIT_TYPES[state], page_store_meta.add({**meta, **by}, store), row["matter_id"])
        if state in ("held", "failed"):
            handover.on_job_ended(self._db._db_path, row)  # an admitted stop, its reason on: a hand-over row
        drafting_waiting.run_after(self, row)
        return {"ok": True, "job": DraftingLedger.project(row)}

    def _resume(self, request: dict[str, Any]) -> dict[str, Any]:
        """Write the resume marker the runner daemon reads; the row moves when
        the daemon actually starts (it records ``running``)."""
        job_id = str(request.get("job_id") or "")
        reason = str(request.get("reason") or "").strip()
        if not job_id:
            raise ValueError("drafting_job_resume requires job_id")
        if not reason:
            raise ValueError(
                "drafting_job_resume requires a reason: what was fixed, and why the done stages still hold"
            )
        row = self._db.read(job_id)
        if row is None:
            raise ValueError(f"no such job {job_id}")
        if row["state"] != "failed":
            raise ValueError(f"job {job_id} is {row['state']}, not failed; only a failed job resumes")
        drafting_finish.refuse_partial(job_id, row)  # a finisher version on the matter, unrecorded
        twin = self._db.active_on_matter(row["matter_id"], row["document_class"])
        if twin is not None and twin != job_id:
            raise ValueError(f"job {twin} is already underway on this matter; resuming {job_id} would run it twice")
        again = self._db.live_for_ref(row["request_ref"], row["document_class"], job_id)
        if again is not None:
            raise ValueError(
                f"job {again} was submitted since for the same request email; resuming {job_id} would answer it twice"
            )
        by = drafting_finish.who(request, "drafting_job_resume")
        held = _release_held(request, row)
        extras = {k: v for k, v in request.items() if k != "release_held"}
        self._db.queue_dir.mkdir(parents=True, exist_ok=True)
        marker = self._db.queue_dir / f".resume-{job_id}.json"
        marker.write_text(
            json.dumps(
                {"job_id": job_id, "reason": reason[:500], "by": by, **delivery_proof.resume_extras(extras), **held},
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        self._audit(RESUME_AUDIT_TYPE, {"job_id": job_id, "reason": reason[:500], "by": by, **held}, row["matter_id"])
        drafting_waiting.resumed(self._db, job_id)  # its waiting changes run again when it delivers
        return {"ok": True, "job_id": job_id, "queued": True}


def _release_held(request: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    """``release_held``: SMD read a ledger brief held before it filed
    (``held_for_smd``) and files it as it stands. Root only, like every resume,
    so no email can talk a turn into it; who released it is named."""
    v = request.get("release_held", False)
    if not isinstance(v, bool):
        raise ValueError("release_held must be true or false")
    if not v:
        return {}
    if not str(row.get("reason") or "").startswith("held_for_smd:"):
        raise ValueError(f"job {row.get('id')} is not held for SMD before filing; release_held does not apply")
    by = drafting_finish.who(request, "release_held")
    if request.get("release_review") or request.get("redo_review"):
        raise ValueError("release_held is its own decision; do not combine it with a review release or redo")
    return {"release_held": True, "by": by}


def drafting_dispatch(
    broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, peer_uid: int | None
) -> dict[str, Any]:
    verbs = broker.drafting
    if verbs is None:
        raise ValueError("drafting verbs not configured on this broker")
    if action in ("drafting_job_status", "drafting_job_record") and library_setup_verbs.owns(verbs, request):
        # A "set up our ..." job: the drafting lane's second kind, its own table.
        return library_setup_verbs.handle(verbs, action, request, peer_uid)
    envelope = request.get("envelope")
    if action == "drafting_job_submit" and isinstance(envelope, dict) and "request_graph_id" in envelope:
        # Root only; the drafting lane's copy of the demand lane's resolution.
        resolved = resolve_request_graph_id(broker, envelope, peer_uid)
        if "refused" in resolved:
            return verbs._refused(envelope, resolved["refused"], "request_graph_unresolved")
        request = {**request, "envelope": resolved["envelope"]}
    return verbs.handle(action, request, peer_uid)


__all__ = [
    "REFUSAL_CODES",
    "REFUSAL_DUPLICATE_CODE",
    "REFUSAL_FIRM_CODES",
    "REFUSAL_OUR_CODES",
    "VERBS",
    "DraftingVerbs",
    "RouteRefused",
    "ThreadUnknown",
    "allowance_of",
    "drafting_dispatch",
    "drafting_skill_settings",
    "enabled_classes_of",
]
