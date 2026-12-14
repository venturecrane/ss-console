"""A replayed job's envelope rebuilt from the seat's own record, when the seat no longer keeps it (readiness_replay).

The seat wipes a job's queue file and its job dir's copy once the job is delivered. What lasts is its lane's
ledger row in the seat's audit db (the broker's ``<lane>_jobs``). A replay of such a job answers the lane's own
envelope read with the envelope rebuilt in the broker's own queue shape, from:

* the job's ledger row (seat_kept ``ledger_row``, ``drafting_record``: read only), for the matter, the
  requester, the request's reference and the class;
* the request's words: those the job's saved runner state holds on this workspace, else the seat's whole copy
  in its request index (``request_text``), else the broker's copy on a drafting row (``request_words``), refused
  when that copy is cut at its cap (``request_words_truncated``). They stay in the replay's memory: never a log line or the report;
* a revision's ``revise`` block, as the broker's route resolves it (workspace_broker/drafting_route.py
  ``one_draft_block``): the job it revises (``revise_of`` on its submitted audit row), that job's folder, and
  its filed files paired with their read-back by id (drafting_ledger ``pair_proven``, ``revise_parts``).

A lane whose ledger keeps neither the words nor what a first step reads (a chronology's clients, a negotiation
slot) is not rebuilt; a litigation list is, from the scope the broker resolved and kept on its row (``_litigation``): ``envelope_not_rebuilt:<lane>``, never a guess. Each
envelope rebuilt or not says how (``rebuilt``): ``from_record``, ``kept_copy`` (the job dir's copy was still
there), or the code it was not.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from workrunner_adapters.readiness_asof import Where


@dataclass(frozen=True)
class Lane:
    """A lane whose envelope can be rebuilt: its name (the broker's queue ``kind``), the envelope op of its
    sitting, its ledger table and id column, the columns a rebuild reads, and the builder."""

    name: str
    op: str
    table: str
    id_col: str
    cols: tuple[str, ...]
    build: Callable[[dict[str, Any], str, str, dict[str, Any]], dict[str, Any]]
    #: Whether its ledger keeps a copy of the request's words itself (a drafting row's ``request_words``), the
    #: fallback when the seat's request index holds none. Every lane here is replayed from the seat's record.
    words_on_seat: bool = False


class NotRebuilt(Exception):
    """The record cannot become the lane's envelope: its code."""


def _drafting(rec: dict[str, Any], job: str, ask: str, extra: dict[str, Any]) -> dict[str, Any]:
    from workspace_broker.drafting_ledger import queue_record

    file_to = str(rec.get("file_to_matter_id") or "")
    env = {
        "matter": {"id": str(rec.get("matter_id") or ""), "number": str(rec.get("matter_number") or "")},
        "file_to": {"id": file_to, "number": ""} if file_to else None,
        "requested_by": str(rec.get("requester") or ""),
        "request_ref": str(rec.get("request_ref") or ""),
        "request_text": ask,
        "document_class": str(rec.get("document_class") or ""),
    }
    return queue_record(env, job, extra.get("revise"))


def _demand(rec: dict[str, Any], job: str, ask: str, extra: dict[str, Any]) -> dict[str, Any]:
    from workrunner_adapters import demand_ask
    from workspace_broker.demand_ledger import DELIVERABLES, EnvelopeError, validate_envelope

    matter, file_to = str(rec.get("matter_id") or ""), str(rec.get("file_to_matter_id") or "")
    if file_to and file_to != matter:
        raise NotRebuilt("envelope_file_to_unrecorded")  # the ledger keeps the id, not the number it needs
    req = {
        "matter": {"id": matter, "number": str(rec.get("matter_number") or "")},
        "file_to": None,
        "requested_by": str(rec.get("requester") or ""),
        "request_ref": str(rec.get("request_ref") or ""),
        "request_text": ask,
        "deliverables": list(extra.get("wants") or DELIVERABLES),
    }
    try:
        return {**validate_envelope(req), "job_id": job, "kind": demand_ask.LANE.lane}
    except EnvelopeError:
        raise NotRebuilt("envelope_invalid") from None


def _records(rec: dict[str, Any], job: str, ask: str, extra: dict[str, Any]) -> dict[str, Any]:
    from workspace_broker.records_ledger import KIND, EnvelopeError, validate_envelope

    req = {"trigger": str(rec.get("trigger") or ""), "requester": str(rec.get("requester") or ""),
           "message_ref": str(rec.get("message_ref") or ""), "request_text": ask,
           "matter_id": rec.get("matter_id") or None, "ack": str(rec.get("ack") or "turn")}  # fmt: skip
    if extra.get("subject"):  # the email's subject, which names the matter as often as its words do
        req["subject"] = str(extra["subject"])
    try:
        return {"kind": KIND, "job_id": job, **validate_envelope(req)}
    except EnvelopeError:
        raise NotRebuilt("envelope_invalid") from None


def _litigation(rec: dict[str, Any], job: str, ask: str, extra: dict[str, Any]) -> dict[str, Any]:
    """A litigation job's envelope from its ledger row, as the broker resolved it at submit (litigation_verbs
    ``_submit``): the trigger, the requester, the request's reference, the resolved scope, where it filed (the
    library matter's id and folder, its number from the firm's authored config, ``extra["library"]``), the report
    and a reassignment's names as the row keeps them, and the words: a scheduled list's fixed text, or the
    request's own. A scheduled run whose report the row says came from words SMD authored (the discovery
    breakdown) is not rebuilt: those words are kept nowhere (``envelope_scheduled_text_unrecorded``)."""
    import json

    from workspace_broker.litigation_ledger import EnvelopeError, queue_record, validate_envelope
    from workspace_broker.litigation_intake import requested_report
    from workspace_broker.litigation_verbs import SCHEDULED_TEXT

    trigger, report = str(rec.get("trigger") or ""), str(rec.get("report") or "status")
    if trigger == "scheduled":
        if report != "status":
            raise NotRebuilt("envelope_scheduled_text_unrecorded")
        ask = SCHEDULED_TEXT
    if not extra.get("library"):
        raise NotRebuilt("envelope_library_unauthored")
    try:
        scope = json.loads(str(rec.get("scope_json") or "{}"))
        req: dict[str, Any] = {
            "trigger": trigger, "requester": str(rec.get("requester") or ""),
            "message_ref": str(rec.get("request_ref") or ""), "request_text": ask, "scope": scope,
            "file_to_matter_id": str(rec.get("file_to_matter_id") or ""),
            "file_to_matter_number": str(extra["library"]), "folder_name": str(rec.get("folder_name") or ""),
        }  # fmt: skip
        if report != "status":
            req["report"] = report
        if report == "deadlines":
            req["workbooks"] = list(requested_report(ask)[1])
        if report == "reassign":
            req["reassign"] = json.loads(str(rec.get("reassign_json") or "null"))
        return queue_record(validate_envelope(req), job)
    except (EnvelopeError, ValueError, TypeError):
        raise NotRebuilt("envelope_invalid") from None


def lanes() -> dict[str, Lane]:
    """The lanes a replay rebuilds, by name; their ops are the sittings' own (sitting_lanes ``LANE_JOBS``)."""
    from workrunner_adapters import demand_ask, records_sitting
    from workspace_broker.demand_ledger import DemandLedger
    from workspace_broker.drafting_ledger import DraftingLedger
    from workspace_broker.litigation_ledger import LitigationLedger
    from workspace_broker.records_store import RecordsLedger

    from workrunner_adapters.seat_kept import DRAFTING_COLS

    return {
        "drafting": Lane(
            "drafting", "envelope", DraftingLedger.JOBS, DraftingLedger.ID, DRAFTING_COLS, _drafting, words_on_seat=True
        ),
        demand_ask.LANE.lane: Lane(
            demand_ask.LANE.lane,
            demand_ask.LANE.envelope_op,
            DemandLedger.JOBS,
            DemandLedger.ID,
            ("matter_id", "matter_number", "file_to_matter_id", "requester", "request_ref", "state"),
            _demand,
        ),  # fmt: skip
        "litigation": Lane(
            "litigation",
            "litigation_envelope",
            LitigationLedger.JOBS,
            "id",
            (
                "trigger",
                "requester",
                "request_ref",
                "scope_json",
                "file_to_matter_id",
                "folder_name",
                "report",
                "reassign_json",
                "state",
            ),
            _litigation,
        ),  # fmt: skip
        "records": Lane(
            "records",
            records_sitting.LANE.envelope_op,
            RecordsLedger.JOBS,
            RecordsLedger.ID,
            ("matter_id", "requester", "request_ref", "message_ref", "trigger", "ack", "state"),
            _records,
        ),  # fmt: skip
    }


def record_of(seat: Any, lane: Lane, query: dict[str, str]) -> dict[str, Any]:
    """A job's ledger row, read only: by ``job``, else its ``request_ref`` (and ``document_class``), else its
    ``matter_number``. A drafting row carries the job a revision revises (``revise_of``)."""
    if lane.name == "drafting":
        return seat("drafting_record", query)
    return seat("ledger_row", {"table": lane.table, "id_col": lane.id_col, "cols": list(lane.cols), **query})


def revise_block(seat: Any, prior: str, klass: str) -> dict[str, Any]:
    """A drafting revision's ``revise`` block as the broker's route builds it for one filed draft; or
    ``NotRebuilt``: a set class (its units span the thread's deliveries), a prior job not delivered or unread, its
    files not paired with their read-back, or not exactly one filed draft."""
    from workspace_broker import drafting_revise_units
    from workspace_broker.drafting_ledger import pair_proven
    from workspace_broker.drafting_route import one_draft_block

    if not prior:
        raise NotRebuilt("no_revise_block")
    if klass in drafting_revise_units.SET_CLASSES:
        raise NotRebuilt("revise_set_needs_route")  # built by the broker's own route (readiness_revise_set.py)
    parts = seat("revise_parts", {"job": prior})
    if not parts.get("ok") or parts.get("state") != "delivered":
        raise NotRebuilt("revise_prior_not_delivered")
    files = pair_proven(parts.get("files"), parts.get("proven"))
    if not files or not parts.get("folder_id"):
        raise NotRebuilt("revise_files_unproven")
    block = one_draft_block(prior, str(parts["folder_id"]), files)
    if block is None:
        raise NotRebuilt("revise_not_one_draft")
    return block


#: A records request's plan read (seat_records ``op_records_plan``).
PLAN_OP = "records_plan"
#: A litigation job's inputs read (seat_litigation ``op_litigation_inputs``).
INPUTS_OP = "litigation_inputs"


class RebuiltEnvelope:
    """The seat for a replayed job whose envelope the seat no longer keeps: the lane's envelope read for this job
    answered, when the queue holds none, with the job dir's copy where one is left, else the envelope rebuilt
    from the job's record (see the module). Every other op goes to the seat as it is."""

    def __init__(
        self, inner: Any, job_id: str, query: dict[str, str], ask: str, revise: bool, *, lane: str = "drafting",
        wants: list[str] | None = None, scratch: Path | None = None,
    ) -> None:  # fmt: skip
        self.inner, self.job_id, self.query, self.ask, self.revise = inner, job_id, query, ask, revise
        #: Where a set revision's route lays the seat's lane files it reads: the replay's own scratch, else a
        #: temporary folder made and removed around that one call (never one left behind).
        self.scratch = scratch
        #: What a set revision's rebuild read as it stands NOW, having no history (readiness_revise_set ``AS_OF``).
        self.as_of: dict[str, Any] = {}
        self.lane, self.wants, self.rebuilt = lanes()[lane], list(wants or []), ""
        #: The envelope rebuilt from the job's record, kept for the reads the seat would answer from its own copy.
        self.env: dict[str, Any] = {}
        self.indexed: dict[str, dict[str, Any]] = {}
        #: A revision's delivered files as its block names them at submit: file id -> the sha256 then filed
        #: (``base_as_of_submit``); the workspace's homes searched for those bytes when the matter's are newer.
        self.base: dict[str, str] = {}
        #: Each of those files' size as filed (sha256 -> bytes): what a hand-work file must weigh to be read.
        self.sizes: dict[str, int] = {}
        #: Where this workspace may keep those bytes (readiness_asof ``Where``).
        self.where = Where()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == INPUTS_OP and self.rebuilt == "from_record" and self.lane.name == "litigation" and self.env:
            # The seat reads a litigation job's inputs from its own envelope copy, wiped once a job is delivered.
            return self.inner(op, {**args, "dry": True, "envelope": self.env})
        if op == PLAN_OP and self.rebuilt == "from_record" and self.lane.name == "records" and self.env:
            # The seat plans a request from its own copy of the envelope, which a delivered job no longer has
            # (``plan_refused:no_envelope``): a dry plan read is handed the envelope rebuilt here instead.
            return self.inner(op, {**args, "dry": True, "envelope": self.env})
        if op == "pull_files" and self.base:
            from workrunner_adapters.readiness_asof import base_as_of_submit

            return base_as_of_submit(self.inner(op, args), args, self.base, self.where, self.sizes)
        if op != self.lane.op or str(args.get("job")) != self.job_id:
            return self.inner(op, args)
        got = self._envelope(op, args)
        if got.get("ok") and isinstance(got.get("job"), dict):
            from workrunner_adapters.readiness_asof import filed_shas, filed_sizes

            self.base, self.sizes = filed_shas(got["job"].get("revise")), filed_sizes(got["job"].get("revise"))
        return got

    def _envelope(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        got = self.inner(op, args)
        if got.get("ok") or got.get("error") != "not_queued":
            return got
        kept = self.inner("kept_envelope", {"job": self.job_id, "envelope_op": op})
        if kept.get("ok") and isinstance(kept.get("job"), dict):
            self.rebuilt = "kept_copy"
            return kept
        try:
            env = self._rebuild()
        except NotRebuilt as why:
            self.rebuilt = str(why)
            return got if self.rebuilt in ("no_record", "no_request_words") else {"ok": False, "error": self.rebuilt}
        self.rebuilt, self.env = "from_record", env
        return {"ok": True, "job": env}

    def _revise(self, rec: dict[str, Any], prior: str, ask: str) -> dict[str, Any]:
        """The revision's block: a set class's by the broker's own route over what it read at submit time
        (readiness_revise_set.py), any other's from its one filed draft (``revise_block``)."""
        from workrunner_adapters.readiness_revise_set import SetNotRebuilt, set_block
        from workspace_broker import drafting_revise_units

        klass = str(rec.get("document_class") or "")
        if klass not in drafting_revise_units.SET_CLASSES:
            return revise_block(self.inner, prior, klass)
        if not prior:
            raise NotRebuilt("no_revise_block")
        try:
            if self.scratch is not None:
                return set_block(self.inner, self.job_id, {**rec, "revise_of": prior}, ask, self.scratch, self.as_of)
            with tempfile.TemporaryDirectory(prefix="readiness-revise-") as tmp:
                return set_block(self.inner, self.job_id, {**rec, "revise_of": prior}, ask, Path(tmp), self.as_of)
        except SetNotRebuilt as why:
            raise NotRebuilt(str(why)) from None

    def _seat_words(self, rec: dict[str, Any]) -> str:
        """The request's words as the job was given them: the broker's copy on its row (``request_words``, the
        envelope's ``request_text`` as submitted, drafting_new_ask ``record``) when it is whole; only when that
        copy is cut at its cap (or absent) the whole email from the seat's request index by the request's
        reference (``request_text``), which is the email, not what was submitted. A cut copy with no whole text
        behind it is refused (``request_words_truncated``), never replayed shortened."""
        from workspace_broker.drafting_new_ask import MAX_WORDS

        words = str(rec.get("request_words") or "")
        if words.strip() and len(words) < MAX_WORDS:
            return words
        # The request's reference (its internet message id) or, for a lane that keeps it, its message id: either
        # names the request in the seat's index. The words stay in the replay's memory on the workspace.
        for ref in dict.fromkeys(str(rec.get(k) or "") for k in ("request_ref", "message_ref")):
            if not ref:
                continue
            whole = self._index(ref)
            if whole.get("ok") and str(whole.get("text") or "").strip():
                return str(whole["text"])
        if len(words) >= MAX_WORDS:
            raise NotRebuilt("request_words_truncated")
        return words

    def _library_number(self) -> str:
        """The firm's library matter number, from its authored config in this workspace's checkout (the seat's own
        copy says the same: config_applier writes it from this file); "" when unauthored or unreadable."""
        from workspace_broker.drafting_intake import operator_library_number

        repo, slug = getattr(self.inner, "repo", None), getattr(self.inner, "slug", None)
        if repo is None or not slug:
            return ""
        return operator_library_number(Path(repo) / "operator" / "customers" / str(slug) / "customer.yaml") or ""

    def _index(self, ref: str) -> dict[str, Any]:
        """The request's words and subject by its reference, once per reference: the seat's request index, else the
        request email itself in the Operator's mailbox (``request_mail``, read only).

        WHY (2026-12-14): the index nulls a request's words 7 days after it came (request_index
        ``TEXT_RETENTION_DAYS``), and only the drafting ledger keeps a copy (``request_words``), so every past demand
        and records row rebuilt with no words (``envelope_no_request_words``). The email itself is still in the
        mailbox the job read it from. The words stay in the replay's memory on the workspace."""
        if ref not in self.indexed:
            got = self.inner("request_text", {"ref": ref})
            if not (got.get("ok") and str(got.get("text") or "").strip()):
                mail = self.inner("request_mail", {"ref": ref})
                got = {**mail, "from": "mailbox"} if mail.get("ok") else got
            self.indexed[ref] = got
        return self.indexed[ref]

    def _subject(self, rec: dict[str, Any]) -> str:
        """The request email's subject from the seat's request index, by its reference; "" when it keeps none (or
        one longer than an envelope may carry). It stays in the replay's memory on the workspace."""
        from workspace_broker.records_ledger import MAX_SUBJECT

        for ref in dict.fromkeys(str(rec.get(k) or "") for k in ("request_ref", "message_ref")):
            got = self._index(ref) if ref else {}
            subject = str(got.get("subject") or "") if got.get("ok") else ""
            if subject and len(subject) <= MAX_SUBJECT:
                return subject
        return ""

    def _rebuild(self) -> dict[str, Any]:
        rec = record_of(self.inner, self.lane, self.query)
        if not rec.get("ok"):
            raise NotRebuilt("no_record")
        scheduled = self.lane.name == "litigation" and rec.get("trigger") == "scheduled"
        ask = self.ask or (
            "scheduled" if scheduled else self._seat_words(rec)
        )  # a scheduled list's: fixed, by _litigation
        if not ask.strip():
            raise NotRebuilt("no_request_words")
        extra: dict[str, Any] = {"wants": self.wants}
        if self.lane.name == "litigation":
            extra["library"] = self._library_number()
        if self.lane.name == "records":
            extra["subject"] = self._subject(rec)
        prior = str(rec.get("revise_of") or "")
        if self.lane.name == "drafting" and (self.revise or prior):
            extra["revise"] = self._revise(rec, prior, ask)
        return self.lane.build(rec, self.job_id, ask, extra)


__all__ = ["Lane", "NotRebuilt", "RebuiltEnvelope", "lanes", "record_of", "revise_block"]
