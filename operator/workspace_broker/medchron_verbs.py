"""The ``medchron_*`` broker verbs (routine 11, ss#2614).

Registered on the verb table in ``verbs.py``, which declares each verb's
peer classes (the same rows as the list below) and checks them before
handing the request here; ``_gate`` below re-checks with this module's own
message, as defence in depth. ``verbs.py`` asserts at import that its medchron
rows and this module's ``VERBS`` tuple agree, so the two cannot drift.

Peer gating, per verb:

    medchron_job_submit    gateway PID (an agent tool call) OR uid 0 (root on
                           the box: the rehearsal, the Captain-side skill)
    medchron_job_status    gateway PID, agent uid, or uid 0
    medchron_allowance     gateway PID, agent uid, or uid 0
    medchron_job_list      agent uid (the runtime-read gate process) or uid 0
    medchron_job_record    uid 0 only (the runner daemon)
    medchron_backfill_covered
                           uid 0 only, and with NO agent tool at all (ss#2834).
                           It writes what a delivered chronology covered, and an
                           update SKIPS whatever that record names -- so a path
                           the agent could reach is a path a client conversation
                           could use to make a chronology omit medical records.
    medchron_units_backfill
                           uid 0 only, with NO agent tool (2026-10-29). Keeps the
                           units of a job submitted before the broker kept them
                           (``medchron_identity.backfill``), read by
                           ``jobs.medchron.units_backfill`` from the runner's job dir.
                           An update reuses the date of birth it keeps, so the
                           date must come from the job's own envelope on the
                           seat, never from a conversation.
    medchron_covered_recompute
                           uid 0 only, with NO agent tool (2026-10-29). Replaces
                           a DELIVERED job's coverage record with one recomputed
                           from its job dir by ``jobs.medchron.covered_backfill``
                           (``medchron_coverage.recompute``): a joint matter's
                           record had every cited exhibit uncovered. An update
                           skips what the record covers, so a conversation
                           must never reach it.
                           A ``redo`` (``medchron_redo``) is uid 0 only.
    medchron_job_resume    uid 0 only, and with NO agent tool (ss#2903). Asks the
                           runner daemon to re-run a FAILED job from the stages
                           its state file has not finished, instead of paying for
                           a fresh one. Requires a reason and the stages the fix
                           touched; only a person knows a defect is fixed. Also
                           takes a job HELD at the final audit gate (reason
                           `audit coverage: ...`), which re-enters at the audit
                           stage on its cached verdicts; and a job HELD on the
                           cycle page allowance when the request carries SMD's
                           approved overage (``allowance_approved_pages`` +
                           ``allowance_approved_by``, from ``jobs.medchron.allowance
                           approve``), audited on the resume row; and an update
                           HELD by its independent review (``update_held: the
                           independent review ...``), after SMD records the
                           correction with ``jobs.medchron.update_decide``. Every
                           other hold stays refused.
    medchron_allowance_credit
                           uid 0 only, with NO agent tool (2026-10-29). SMD
                           waives pages from the firm's cycle page allowance (a
                           correction of SMD's own miss is not charged). Writes a
                           ``medchron_page_credits`` row and a
                           ``MEDCHRON_ALLOWANCE_CREDITED`` audit row. A credit
                           lowers what the firm is billed, so a client
                           conversation must never be able to reach it.

Every writing verb pins the audit type its transition maps to (``AUDIT_TYPE``),
so none can forge another row. Audit rows carry counts, digests and ids —
never the envelope, never a name.
"""

from __future__ import annotations

import json
import re
from typing import Any

from . import (
    delivery_proof,
    hold_class,
    medchron_coverage,
    medchron_credits,
    medchron_identity,
    medchron_progress,
    medchron_redo,
    page_store_meta,
    run_meta,
)
from .broker_context import BrokerContext
from .cycle_window import AnchorInvalid
from .medchron_ledger import (
    ALLOWANCE_KEY,
    AUDIT_TYPE,
    STATES,
    EnvelopeError,
    MedchronLedger,
    admins_from_customer_yaml,
    allowance_from_customer_yaml,
    cycle_from_customer_yaml,
    validate_envelope,
    work_digest,
)
from .medchron_update import cited_block, delivered_count, delivered_refusal

#: Addresses inside a free-text ``requested_by`` ("Christa Barrera
#: <christa@example.com>", "christa@example.com", "Christa, Firm LLP"). The
#: field is prose composed by the agent from the asking message, so the address
#: is extracted rather than assumed to be the whole value.
_EMAIL_RE = re.compile(r"[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}")

#: A backfilled row's `created_at`. Its own regex rather than the ledger's
#: private one, so a change to envelope date validation cannot quietly loosen
#: what a history write accepts.
_BACKFILL_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

VERBS = (
    "medchron_job_submit",
    "medchron_job_status",
    "medchron_allowance",
    "medchron_job_list",
    "medchron_job_record",
    "medchron_backfill_covered",
    "medchron_units_backfill",
    "medchron_covered_recompute",
    "medchron_job_resume",
    "medchron_allowance_credit",
    "medchron_update_files",
)

#: The coverage arrays, replaced by counts on the LIST paths. A matter can carry
#: several hundred document ids, and `project()` returns them three times over
#: (the raw `covered_json` plus both parsed keys), so twenty rows of them is
#: hundreds of kilobytes landing in a client-facing turn on a 1 vCPU / 1GB seat.
#: The arrays are what an update needs, and an update asks by matter or by job.
# The reason the runner records for a hold at the final audit gate: the audit
# stage's exit-1 text in the runner's `dag.py`, which the daemon passes through
# as the row's reason. Pinned there by `test_audit_gate_hold_reason_is_the_one_the_broker_resumes`.
AUDIT_GATE_HOLD_PREFIX = "audit coverage:"
#: The update's independent review held on a must-fix its finisher could not
#: correct (``dag_update.py``, the ``update_review`` stage's exit-2 text, and
#: ``update_review_settle.hold_line``). Pinned by
#: `test_update_review_hold_reason_is_the_one_the_broker_resumes`.
UPDATE_REVIEW_HOLD_PREFIX = "update_held: the independent review of the update"


def _audit_gate_hold(row: dict[str, Any]) -> bool:
    """A job held at the final audit gate, which a resume re-enters (2026-10-07).

    That hold is OURS: the loop left a claim it exists to weaken or drop, which
    is a pipeline defect, and once the fix ships the audit stage re-runs from its
    cached verdicts for the price of the handful of claims still open. A limit
    hold lifts through the limit, a seat-pause hold self-resumes, and a question
    for the firm (``identity:``) waits for the firm, so none of those resumes."""
    # The pre-delivery review's hold (proof/review.py, 2026-10-13) is the same
    # kind: resumable by SMD, as a redo of the review or a release past it; and
    # so is a dry run that reached the ledger (nothing was filed).
    reason = str(row.get("reason") or "")
    if row.get("state") != "held":
        return False
    if reason.startswith((AUDIT_GATE_HOLD_PREFIX, "review_held", "dry_run_reported")):
        return True
    # The update's independent review held on a finding the finisher could not
    # correct: "SMD finishes it" in its own words. 2026-10-29: Oleksandra's
    # update held there with the reviewer right and the audit wrong, and this
    # rule refused the resume, so SMD had no way to finish what the hold says
    # SMD finishes. The correction is recorded first (``jobs.medchron.update_decide``,
    # root on the seat, which writes its own marker); a bare resume settles the
    # held findings again by today's rules at $0 and holds again if any is left.
    if reason.startswith(UPDATE_REVIEW_HOLD_PREFIX):
        return True
    # A stage refusal is a pipeline integrity stop the hold classifier already
    # pages to SMD as ours (``stage_refused``); once the fix ships, SMD resumes
    # it. 2026-10-24: Pamplona held at strip_falsify on a cited page the
    # classifier called non-record (#3460) and this rule, which still read
    # every refusal as the firm's decision, refused the resume.
    return hold_class.classify("medchron", reason) == (hold_class.SMD_FINISHING, "stage_refused")


def _allowance_overage(request: dict[str, Any], row: dict[str, Any]) -> dict[str, Any] | None:
    """SMD's approval of pages past the cycle allowance (``jobs.medchron.allowance
    approve``, root only, no agent tool): the one resume a page-allowance hold
    takes. None when the request carries no approval; refused when it carries
    a malformed one or the job is not held on the allowance."""
    pages = request.get("allowance_approved_pages")
    if pages is None:
        return None
    if not isinstance(pages, int) or isinstance(pages, bool) or pages <= 0:
        raise ValueError("allowance_approved_pages must be a positive integer")
    by = request.get("allowance_approved_by")
    if not isinstance(by, str) or not by.strip() or len(by) > 120:
        raise ValueError("allowance_approved_by must name who approved (at most 120 characters)")
    if row.get("state") != "held" or not str(row.get("reason") or "").startswith(ALLOWANCE_KEY):
        raise ValueError(f"job {row.get('id')} is not held on the page allowance; an approved overage does not apply")
    return {"allowance_approved_pages": pages, "allowance_approved_by": by.strip()}


def _with_hold_class(job: dict[str, Any], lane: str) -> dict[str, Any]:
    """A held job carries its firm-safe ``hold_class`` beside the reason
    (2026-10-13): the token is what the DELIVER turn may word for the firm; the
    reason is SMD's technical record and is never relayed. Additive: a caller
    that does not read the key is unchanged."""
    if job.get("state") == "held":
        job["hold_class"] = hold_class.classify(lane, job.get("reason"))[0]
    return job


#: `uncovered_reasons` leaves list views too (counts only); the single-job
#: read keeps it, which is where a follow-up about an unread file looks.
_COVERAGE_KEYS = ("covered_json", "covered_document_ids", "uncovered_document_ids", "uncovered_reasons")


def _counted(row: dict[str, Any]) -> dict[str, Any]:
    """One projected row with the id arrays swapped for their sizes.

    `None` stays `None` rather than becoming `0`: "nobody wrote down what was
    covered" and "nothing was covered" lead an update to opposite actions, and
    that distinction is the reason `project()` returns None in the first place.
    """
    out = {k: v for k, v in row.items() if k not in _COVERAGE_KEYS}
    for key, count_key in (
        ("covered_document_ids", "covered_count"),
        ("uncovered_document_ids", "uncovered_count"),
    ):
        ids = row.get(key)
        out[count_key] = None if ids is None else len(ids)
    return out


def medchron_dispatch(
    verbs: MedchronVerbs | None, action: str, request: dict[str, Any], peer_pid: int, peer_uid: int | None
) -> dict[str, Any]:
    """The server's one-line door. A broker built without the verbs (tests via
    ``__new__``, or an image whose entrypoint predates the queue) refuses."""
    if verbs is None:
        raise ValueError("medchron verbs not configured on this broker")
    return verbs.handle(action, request, peer_pid, peer_uid)


class MedchronVerbs:
    def __init__(
        self,
        ledger: MedchronLedger | None,
        *,
        customer_yaml: str,
        customer_slug: str,
        audit_append: Any,
        gateway_pid: int,
        resolve_agent_uid: Any,
    ) -> None:
        self.ledger = ledger
        self.customer_yaml = customer_yaml
        self.customer_slug = customer_slug
        self._audit_append = audit_append
        self.gateway_pid = gateway_pid
        self._resolve_agent_uid = resolve_agent_uid

    @classmethod
    def build(cls, broker: BrokerContext, *, audit_db_path: str | None, queue_dir: str | None) -> MedchronVerbs:
        """From a live Broker. The ledger is enabled only when the audit ledger
        is (a job that cannot be recorded must not be queued) and the entrypoint
        exported the queue dir; otherwise the verbs answer fail-closed."""
        ledger = None
        audit_writer = broker.ledger
        if audit_db_path and queue_dir and audit_writer is not None:
            ledger = MedchronLedger(audit_db_path, queue_dir)

        def audit_append(row: dict[str, Any]) -> Any:
            # Unreachable without a ledger: the job ledger above exists only
            # when the audit ledger does, and every verb refuses first when
            # the job ledger is absent. Refuse rather than AttributeError.
            if audit_writer is None:
                raise ValueError("medchron verbs have no audit ledger on this broker")
            return audit_writer.append(row)

        return cls(
            ledger,
            customer_yaml=str(broker.customer_path),
            customer_slug=broker.customer_slug,
            audit_append=audit_append,
            gateway_pid=broker.gateway_pid,
            resolve_agent_uid=broker._resolve_agent_uid,
        )

    @property
    def _db(self) -> MedchronLedger:
        """The ledger, narrowed.

        ``handle`` refuses before any of these methods run when the ledger is
        absent (a job that cannot be recorded must not be queued), but that
        guard does not narrow ``self.ledger`` for a type checker across a method
        call, so every use read as an attribute on ``None``. Raising here keeps
        the fail-closed behaviour identical if one is ever reached another way.
        """
        if self.ledger is None:
            raise ValueError("medchron ledger not configured on this broker")
        return self.ledger

    # -- gates ---------------------------------------------------------------
    def _is_agent(self, peer_uid: int | None) -> bool:
        agent_uid = self._resolve_agent_uid()
        return agent_uid is not None and peer_uid == agent_uid

    def _gate(self, action: str, peer_pid: int, peer_uid: int | None) -> None:
        is_root = peer_uid == 0
        is_gateway = peer_pid == self.gateway_pid
        ok = {
            "medchron_job_submit": is_gateway or is_root,
            "medchron_job_status": is_gateway or is_root or self._is_agent(peer_uid),
            "medchron_allowance": is_gateway or is_root or self._is_agent(peer_uid),
            "medchron_job_list": is_root or self._is_agent(peer_uid),
            "medchron_job_record": is_root,
            # ROOT only, and deliberately with no agent tool. This verb writes
            # what a delivered chronology covered, and an update SKIPS whatever
            # it says was covered -- so a path the agent could reach is a path a
            # client conversation could use to make a chronology omit medical
            # records. The runner's own reporting verb is root-only for the
            # adjacent reason.
            "medchron_backfill_covered": is_root,
            # ROOT only, no agent tool: an update reuses the date of birth this
            # keeps, so it comes from the job's own envelope on the seat.
            "medchron_units_backfill": is_root,
            # ROOT only, no agent tool: rewrites what a delivered chronology
            # covered, which an update skips (same reason as the backfill above).
            "medchron_covered_recompute": is_root,
            # ROOT only, and deliberately with no agent tool (ss#2903). A resume
            # spends money and writes to the firm's matter, and the judgment it
            # rests on -- "the defect is fixed, the completed stages are still
            # good" -- is one only a person can make. An Operator that could
            # resume its own failures is the loop the daemon already learned
            # about on 2026-08-31, when a cap-refused hold re-ran every tick.
            "medchron_job_resume": is_root,
            # ROOT only, no agent tool: a credit lowers what the firm is billed.
            "medchron_allowance_credit": is_root,
            # Read-only: the documents an update reads (``medchron_progress``).
            "medchron_update_files": is_gateway or is_root or self._is_agent(peer_uid),
        }.get(action, False)
        if not ok:
            raise PermissionError(f"{action} is not permitted for this caller")

    def _audit(self, action_type: str, metadata: dict[str, Any], matter_ref: str | None) -> None:
        self._audit_append(
            {
                "action_type": action_type,
                "actor": "workspace-broker",
                "actor_role": "broker",
                "skill_name": "medical-chronology-maintainer",
                "matter_ref": matter_ref,
                "metadata": json.dumps(metadata, sort_keys=True, separators=(",", ":")),
            }
        )

    # -- dispatch ------------------------------------------------------------
    def allowance_state(self, exclude_job_id: str | None = None) -> dict[str, Any]:
        """The cycle's page allowance, exactly as ``medchron_allowance``
        answers it. Also what a delivered chronology's reply states at bind
        time (``reply_binding``), so the reply and the tool cannot disagree."""
        if self.ledger is None:
            raise ValueError("medchron ledger not configured on this broker")
        try:
            anchor, effective_from = cycle_from_customer_yaml(self.customer_yaml)
        except AnchorInvalid as exc:
            # Authored-but-unreadable is refused, never quietly demoted to
            # the calendar month: a firm metered on a window it did not
            # author is the harm, and the key it must fix is named.
            return {"authored": False, "invalid": True, "reason": str(exc)}
        return self._db.allowance(
            allowance_from_customer_yaml(self.customer_yaml),
            exclude_job_id=exclude_job_id,
            anchor_day=anchor,
            effective_from=effective_from,
        )

    def handle(self, action: str, request: dict[str, Any], peer_pid: int, peer_uid: int | None) -> dict[str, Any]:
        self._gate(action, peer_pid, peer_uid)
        if self.ledger is None:
            raise ValueError("medchron ledger not configured on this broker")
        if action == "medchron_allowance":
            return {"ok": True, **self.allowance_state(str(request.get("exclude_job_id") or "") or None)}
        if action == "medchron_job_status":
            return self._status(request, peer_uid)
        if action == "medchron_job_list":
            return {
                "ok": True,
                "jobs": [_counted(self._db.project(r)) for r in self._db.list_recent(200)],
                # SMD's page credits, so the console's cycle figure subtracts
                # them exactly as `allowance()` does (2026-10-29).
                "credits": self._db.list_credits(200),
            }
        if action == "medchron_allowance_credit":
            return self._credit(request)
        if action == "medchron_job_submit":
            return self._submit(request, peer_uid)
        if action == "medchron_job_record":
            return self._record(request)
        if action == "medchron_backfill_covered":
            return self._backfill(request)
        if action == "medchron_units_backfill":
            return self._units_backfill(request)
        if action == "medchron_covered_recompute":
            return self._covered_recompute(request)
        if action == "medchron_job_resume":
            return self._resume(request)
        if action == "medchron_update_files":
            return medchron_progress.update_files(self._db, request)
        raise ValueError(f"unsupported medchron action: {action}")

    def _credit(self, request: dict[str, Any]) -> dict[str, Any]:
        """SMD waives ``pages`` from the cycle its creation time falls in.
        Refused, never filled in: pages not a positive integer, no ``by``, no
        ``why``, or a ``job_id`` the ledger does not hold."""
        pages, by, why, job_id = medchron_credits.validate(request)
        row = self._db.read(job_id) if job_id else None
        if job_id and row is None:
            raise ValueError(f"no such job {job_id}; nothing was credited")
        credit = self._db.add_credit(pages=pages, by=by, why=why, job_id=job_id)
        # The billing record: pages, who, the job, the credit's id. `why` stays
        # in the ledger row (free text a person typed); billing reads it there
        # by `credit_id`.
        self._audit(
            "MEDCHRON_ALLOWANCE_CREDITED",
            {"credit_id": credit["id"], "pages": pages, "by": by, "job_id": job_id},
            row["matter_id"] if row else None,
        )
        try:
            anchor, effective_from = cycle_from_customer_yaml(self.customer_yaml)
            state = self._db.allowance(
                allowance_from_customer_yaml(self.customer_yaml), anchor_day=anchor, effective_from=effective_from
            )
        except AnchorInvalid as exc:
            state = {"invalid": True, "reason": str(exc)}
        return {"ok": True, "credit": credit, "allowance": state}

    def _status(self, request: dict[str, Any], peer_uid: int | None = None) -> dict[str, Any]:
        """``medchron_job_status``: one job, one matter's coverage, or the recent list."""
        job_id = str(request.get("job_id") or "")
        matter_id = str(request.get("matter_id") or "")
        if job_id and matter_id:
            # Refused rather than resolved by precedence: a caller that sent
            # both does not know which answer it is getting, and silently
            # picking one would hand an update a delta measured against the
            # wrong thing.
            raise ValueError("medchron_job_status takes job_id or matter_id, not both")
        if job_id:
            row = self._db.read(job_id)
            if row is None:
                return {"ok": True, "job": None}
            job = _with_hold_class(medchron_progress.with_clients(self._db, [self._db.project(row)])[0], "medchron")
            # 2026-10-29: the pages SMD waived on this job's work
            # (`jobs.medchron.allowance credit --job`), 0 when none. The
            # Operator says the waiver sentence only when this is > 0.
            job["smd_page_credit_pages"] = self._db.job_credited_pages(job_id)
            if row.get("redo_of"):
                # A redo: the seat sends its reply, and the runner holds it
                # when the firm has had a newer chronology since (``medchron_redo``).
                job.update({"redo_of": row["redo_of"], "redo_newer": medchron_redo.newer_delivery(self._db, job_id)})
            if request.get("redo_base") and peer_uid == 0:
                # Root's redo_form only: the filed chronology to prove the base against.
                job["redo_base"] = medchron_redo.base(self._db, job_id)
            return {"ok": True, "job": job}
        if matter_id:
            matter = self._db.delivered_coverage(matter_id)
            if matter is not None:
                matter["delivered_clients"] = medchron_identity.delivered_clients(self._db, matter_id)
            return {"ok": True, "matter": matter}
        jobs = [_counted(self._db.project(r)) for r in self._db.list_recent(20)]
        return {"ok": True, "jobs": medchron_progress.with_clients(self._db, jobs)}

    def _resume(self, request: dict[str, Any]) -> dict[str, Any]:
        """Ask the runner daemon to re-run a FAILED job, one HELD at the final
        audit gate (`_audit_gate_hold`), or one HELD on the cycle page allowance
        when the request carries SMD's approved overage (`_allowance_overage`),
        from where it stopped.

        This writes a MARKER into the queue dir and nothing else. It cannot do
        the re-queue itself: `jobs/` is root:jobs 0710 and this process is
        workspace-broker (uid 10001, groups workspace-connectors and
        audit-readers), so it can neither read a job's envelope nor tell a wiped
        job dir from a present one. The daemon is root, owns `jobs/`, and is the
        only writer of daemon state -- the same division the sticky-stop release
        already uses. `.resume-` leads with a dot so the daemon's queue scan,
        which skips dotfiles, can never mistake one for an envelope.

        The ledger row is NOT moved here. The daemon records `running` when it
        actually starts, so a marker that never gets resolved (the job dir was
        wiped) leaves the row saying exactly what is true: still failed (or
        still held).
        """
        job_id = str(request.get("job_id") or "")
        reason = str(request.get("reason") or "").strip()
        redo = request.get("redo")
        if not job_id:
            raise ValueError("medchron_job_resume requires job_id")
        # ADR 0088: a park without a reason is the same stranding under a
        # friendlier name. A resume that does not say why is the same again.
        if not reason:
            raise ValueError(
                "medchron_job_resume requires a reason: what was fixed, and why the done stages still hold"
            )
        if not isinstance(redo, list) or any(not isinstance(s, str) or not s.strip() for s in redo):
            raise ValueError("medchron_job_resume requires redo: a list of stage names, [] when the fix reopens none")
        row = self._db.read(job_id)
        if row is None:
            raise ValueError(f"no such job {job_id}")
        overage = _allowance_overage(request, row)
        if overage is None and row["state"] != "failed" and not _audit_gate_hold(row):
            raise ValueError(
                f"job {job_id} is {row['state']}, not failed; only a failed job or one held at the audit gate resumes"
            )
        # The refusal a person cannot reasonably work out alone: a LATER job for
        # the same work may already have delivered it. `active_duplicate` does
        # not cover this -- it exempts terminal rows and is only called on
        # submit -- and resuming the stale one re-uploads onto a matter that
        # already has the package.
        twin = self._db.work_twin(job_id)
        if twin is not None:
            raise ValueError(
                f"job {twin['id']} carries the same work and is {twin['state']}; "
                f"resuming {job_id} would deliver it twice"
            )
        self._db.queue_dir.mkdir(parents=True, exist_ok=True)
        marker = self._db.queue_dir / f".resume-{job_id}.json"
        extras = delivery_proof.resume_extras(request)
        if extras.get("release_review") and not str(row.get("reason") or "").startswith(
            ("review_held", "dry_run_reported")
        ):
            # A release files the work past the pre-delivery review's findings
            # (or past a dry run); a stage refusal has nothing to release past.
            raise ValueError(f"job {job_id} is not held by the pre-delivery review; release_review does not apply")
        stages = [s.strip() for s in redo] + [s for s in extras.pop("redo", []) if s not in redo]
        payload = {"job_id": job_id, "reason": reason[:500], "redo": stages, **extras, **(overage or {})}
        marker.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
        meta: dict[str, Any] = {"job_id": job_id, "resume_requested": True, "reason": reason[:500], "redo": len(redo)}
        if overage is not None:
            # The billable record of SMD's approved overage: pages, who, when
            # (the row's own ts). Counts and a name, never a dollar figure.
            meta["allowance_overage_approved"] = {
                "pages": overage["allowance_approved_pages"],
                "by": overage["allowance_approved_by"],
            }
        self._audit("MEDCHRON_JOB_RUNNING", meta, row["matter_id"])
        return {"ok": True, "job_id": job_id, "queued": True, "redo": [s.strip() for s in redo]}

    def _submit(self, request: dict[str, Any], peer_uid: int | None = None) -> dict[str, Any]:
        refused = medchron_redo.refusal_for_caller(request, peer_uid)
        if refused is not None:
            return {"ok": True, "accepted": False, "reason": refused}
        try:
            # A redo (root only, 2026-12-02) rebuilds the delivered job's
            # envelope from the ledger; ``redo_of`` rides it after validation.
            redo = medchron_redo.parse(request)
            # An update names the client and takes the date of birth from the
            # delivered job's own units (medchron_identity, 2026-10-29).
            raw = medchron_redo.raw_envelope(self._db, redo, request.get("envelope") or {})
            valid = validate_envelope(medchron_identity.fill_update_dobs(self._db, raw))
            envelope = medchron_redo.mark(valid, redo)
            dob_sources = medchron_progress.dob_sources(raw)
        except (EnvelopeError, medchron_redo.RedoRefused) as exc:
            return {"ok": True, "accepted": False, "reason": str(exc)}
        try:
            anchor, effective_from = cycle_from_customer_yaml(self.customer_yaml)
        except AnchorInvalid as exc:
            return {"ok": True, "accepted": False, "reason": str(exc)}
        state = self._db.allowance(
            allowance_from_customer_yaml(self.customer_yaml),
            anchor_day=anchor,
            effective_from=effective_from,
        )
        if not state["authored"]:
            # The key is named because the seat that hits this is usually one
            # whose customer.yaml still carries only the pre-2026-09-09
            # document key: a firm cannot fix a key it is not told about.
            return {
                "ok": True,
                "accepted": False,
                "reason": f"no page allowance is authored for this seat ({ALLOWANCE_KEY}); nothing can be submitted",
            }
        # Order is deliberate. The two checks above say "this seat cannot do
        # this at all", which is ours or the firm's to fix and is worth naming
        # before anything about the requester. The next three say "not you",
        # "not twice" and "not a run: an update". None of them spends anything.
        refusal = self._requester_refusal(envelope)
        if refusal is not None:
            return {"ok": True, "accepted": False, "reason": refusal}
        dup = medchron_progress.duplicate_refusal(self._db.active_duplicate(envelope), self._db.person_cover(envelope))
        if dup is not None:
            return dup
        # A RUN or plain append on a matter that already holds a delivered
        # chronology is an UPDATE the agent mis-routed (2026-10-13: a $150 full
        # run queued on a client matter). Refused with the update shape so the
        # agent resubmits in the same turn. After the duplicate check, so a live
        # twin is still named by its job id.
        routed = delivered_refusal(
            envelope,
            lambda mid, clients: delivered_count(self._db, mid, clients),
            medchron_redo.target_refusal(self._db, redo) if redo is not None else None,
        ) or medchron_redo.update_refusal(self._db, envelope)
        # A redo's check-only submit (``redo_form``, 2026-12-03) ends here too,
        # every check passed and nothing queued (``medchron_redo.not_queued``).
        if routed is not None or (redo is not None and redo["check_only"]):
            return medchron_redo.not_queued(routed, envelope)
        # A redo is not charged to the cycle allowance (its pages are never
        # debited, ``medchron_ledger._DEBITS_SQL``), so a spent allowance does
        # not refuse it.
        if state["remaining"] <= 0 and redo is None:
            return {
                "ok": True,
                "accepted": False,
                "reason": f"the page allowance is spent ({state['used']:,} of "
                f"{state['allowance']:,} pages in {state['month']}); the Operator stops here "
                "and surfaces the item",
            }
        # An update carries the delivered rows' cited sources: the delivered
        # job dirs it would otherwise read them from are wiped after 72 hours.
        envelope = {**envelope, **cited_block(self._db, envelope)}
        earlier = self._earlier_attempt(envelope)
        job_id = self._db.submit(envelope, remaining=state["remaining"])
        medchron_identity.remember(self._db, job_id, envelope)
        medchron_redo.remember_work(self._db, job_id, envelope, redo)
        self._audit_submitted(job_id, envelope, state["remaining"], earlier, dob_sources)
        return {
            "ok": True,
            "accepted": True,
            "job_id": job_id,
            "state": "submitted",
            "unit": state["unit"],
            "allowance_remaining_pages": state["remaining"],
            # Kept for one release: the overlay's pinned tool relays this
            # key by name (ADR 0087 amendment).
            "allowance_remaining_documents": state["remaining"],
        }

    def _audit_submitted(
        self, job_id: str, envelope: dict[str, Any], remaining: int, earlier: str | None, dob_sources: list[str]
    ) -> None:
        """The SUBMITTED row. A resubmission of the same work replaces the earlier
        job: its run record says so, so neither job is counted as needing nobody.
        ``dob_sources``: the document ids a date of birth was read from, when the
        Operator submitted on two documents that agree (never the date)."""
        replaces = run_meta.check({"event": "replaces", "by": "firm", "replaces": earlier}) if earlier else None
        meta: dict[str, Any] = {"dob_sources": dob_sources} if dob_sources else {}
        meta |= {
            "job_id": job_id,
            "matter_number": envelope["matter"]["number"],
            "units": len(envelope["units"]),
            "allowance_remaining_pages": remaining,
            "allowance_remaining_documents": remaining,
            "requested_by": envelope.get("requested_by"),
            "request_ref": envelope.get("request_ref"),
        }
        meta.update(medchron_redo.audit_meta(envelope))
        self._audit(AUDIT_TYPE["submitted"], run_meta.add(meta, replaces), envelope["matter"]["id"])

    def _earlier_attempt(self, envelope: dict[str, Any]) -> str | None:
        """The newest earlier job carrying this envelope's work, in any state."""
        conn = self._db._connect()
        try:
            row = conn.execute(
                "SELECT id FROM medchron_jobs WHERE work_digest = ? ORDER BY created_at DESC LIMIT 1",
                (work_digest(envelope),),
            ).fetchone()
        finally:
            conn.close()
        return str(row["id"]) if row is not None else None

    def _requester_refusal(self, envelope: dict[str, Any]) -> str | None:
        """None when a Named Administrator asked for this; a prose reason otherwise.

        WHY THIS IS HERE AND NOT ONLY IN THE SKILL BODY. The seat's initiation
        authority reaches the agent as a ``pre_llm_call`` prompt injection, not
        as a gate -- the overlay's initiation plugin says so in its own words,
        because there is no runtime skill identity at any tool boundary. For the
        self-test that is proportionate: the worst case is a wasted turn. This
        verb spends the firm's authored page allowance under a signed
        agreement, so the authorization has to hold against a model that did not
        follow the sentence, and that means checking it here.

        This is a check on a field the agent supplies, so it is defence in
        depth, not proof of identity: an agent that writes someone else's
        address still passes. What it buys is that the common failure -- a
        non-administrator's request carried faithfully into ``requested_by`` --
        refuses instead of billing, and the audit row carries the address that
        was claimed.
        """
        claimed = str(envelope.get("requested_by") or "").strip().lower()
        admins = admins_from_customer_yaml(self.customer_yaml)
        if admins is None:
            return (
                "the seat's administrator list (scope.admins) could not be read, so who may "
                "request a chronology package cannot be established; nothing was queued"
            )
        if not admins:
            return (
                "no Named Administrator is authored for this seat (scope.admins is empty), so "
                "no one may request a chronology package yet; nothing was queued"
            )
        found = _EMAIL_RE.findall(claimed)
        if not found:
            return (
                "requested_by must carry the requesting administrator's email address; "
                "a chronology package spends the firm's page allowance and the broker will not "
                "queue one it cannot attribute"
            )
        if not any(addr in admins for addr in found):
            return (
                "a chronology package may only be requested by one of the firm's Named "
                "Administrators, and the requester on this submission is not one of them; "
                "nothing was queued"
            )
        return None

    def _record(self, request: dict[str, Any]) -> dict[str, Any]:
        job_id = str(request.get("job_id") or "")
        state = str(request.get("state") or "")
        fields = dict(request.get("fields") or {})
        if not job_id or state not in STATES or not isinstance(fields, dict):
            raise ValueError("medchron_job_record requires job_id, a known state, and a fields object")
        wake = fields.pop("wake", None)  # audit-only metadata (a lost deliver wake), never a column
        store = page_store_meta.take(fields)  # audit-only: the job's page-store counts
        run = run_meta.take(fields)  # audit-only: the run record (run_meta.py)
        medchron_redo.mark_hand(state, fields, run)
        row = self._db.record(job_id, state, fields)
        # A redo's delivery supersedes the chronology it rebuilt (once) and
        # names a newer delivery it left live (``medchron_redo``).
        redone = medchron_redo.on_delivered(self._db, row) if state == "delivered" else None
        if medchron_progress.is_stage_note(state, fields):
            # Progress, not a transition: the row's stage moves, and the audit
            # chain keeps one RUNNING row per start, as it always has.
            return {"ok": True, "job": self._db.project(row)}
        meta = {
            "job_id": job_id,
            "state": state,
            "documents": row["documents"],
            "pages": row["pages"],
            "cents": row["cents"],
            "reason": row["reason"],
            "folder_id": row["folder_id"],
        }
        if isinstance(wake, dict):
            meta["wake"] = {k: wake.get(k) for k in ("wake_failed", "outcome")}
        if redone is not None:
            meta["redo"] = redone
        if state == "delivered" and isinstance(fields.get("delivery"), dict):
            d = fields["delivery"]
            meta["files"] = [
                {"name": f.get("name"), "sha256": f.get("sha256"), "bytes": f.get("bytes")}
                for f in (d.get("files") or [])
                if isinstance(f, dict)
            ][:50]
        self._audit(AUDIT_TYPE[state], run_meta.add(page_store_meta.add(meta, store), run), row["matter_id"])
        return {"ok": True, "job": self._db.project(row)}

    def _backfill(self, request: dict[str, Any]) -> dict[str, Any]:
        """Register what a pre-record chronology covered.

        Every A&P chronology delivered before 2026-09-17 has no coverage record,
        so an update on any of those matters refuses and the work falls back to
        people. The records are recomputable from the delivery's own artifacts at
        no AI cost; this is the door they come in through.

        The audit row is not optional bookkeeping. A write to live client state
        that leaves no governance trail is the 2026-09-01 sticky-stop incident,
        where a production state change was made by raw sqlite and the clear
        surface that would have logged it sat unused. Counts only in the
        metadata, never the ids: the audit log is not a copy of the record.
        """
        matter_id = str(request.get("matter_id") or "")
        matter_number = str(request.get("matter_number") or "")
        delivered_at = str(request.get("delivered_at") or "")
        source = str(request.get("source") or "")
        covered = request.get("covered")
        if not matter_id or not matter_number or not delivered_at or not source:
            raise ValueError("medchron_backfill_covered requires matter_id, matter_number, delivered_at and source")
        if not _BACKFILL_DATE_RE.match(delivered_at[:10]):
            # The real delivery date is load-bearing: it keeps the ledger
            # chronologically honest AND puts the row outside the current billing
            # cycle, which is the second of two independent reasons it cannot
            # move the firm's allowance.
            raise ValueError("delivered_at must start with a YYYY-MM-DD date")
        if not isinstance(covered, dict):
            raise ValueError("medchron_backfill_covered requires a covered object")
        row = self._db.backfill_delivered(
            matter_id=matter_id,
            matter_number=matter_number,
            covered=covered,
            delivered_at=delivered_at,
            source=source,
        )
        projected = self._db.project(row)
        self._audit(
            "MEDCHRON_COVERAGE_BACKFILLED",
            {
                "job_id": row["id"],
                "matter_number": row["matter_number"],
                "delivered_at": delivered_at,
                "source": source,
                "covered": len(projected.get("covered_document_ids") or []),
                "uncovered": len(projected.get("uncovered_document_ids") or []),
            },
            row["matter_id"],
        )
        return {"ok": True, "job": projected}

    def _units_backfill(self, request: dict[str, Any]) -> dict[str, Any]:
        """Keep a pre-2026-10-29 job's units, read from its job dir on the seat.

        Returns the closed outcome only. The audit row (on a write) carries the
        job id and the unit count, never a name or a date: the audit log is not
        a copy of the units.
        """
        job_id = str(request.get("job_id") or "")
        if not job_id:
            raise ValueError("medchron_units_backfill requires job_id")
        units = request.get("units")
        dry_run = request.get("dry_run") is True
        outcome = medchron_identity.backfill(self._db, job_id, units, dry_run=dry_run)
        if outcome == "recorded" and not dry_run:
            row = self._db.read(job_id) or {}
            self._audit(
                "MEDCHRON_UNITS_BACKFILLED",
                {"job_id": job_id, "units": len(units) if isinstance(units, list) else 0},
                row.get("matter_id"),
            )
        return {"ok": True, "job_id": job_id, "outcome": outcome, "dry_run": dry_run}

    def _covered_recompute(self, request: dict[str, Any]) -> dict[str, Any]:
        """Replace a delivered job's coverage record (``medchron_coverage.recompute``).
        The audit row carries the job id and the set sizes before and after,
        never the ids: the audit log is not a copy of the record."""
        job_id = str(request.get("job_id") or "")
        if not job_id:
            raise ValueError("medchron_covered_recompute requires job_id")
        dry_run = request.get("dry_run") is True
        outcome, counts = medchron_coverage.recompute(self._db, job_id, request.get("covered"), dry_run=dry_run)
        if outcome == "recomputed" and not dry_run:
            row = self._db.read(job_id) or {}
            self._audit("MEDCHRON_COVERAGE_RECOMPUTED", {"job_id": job_id, **counts}, row.get("matter_id"))
        return {"ok": True, "job_id": job_id, "outcome": outcome, "dry_run": dry_run, **counts}
