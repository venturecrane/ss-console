"""The broker's verb table: every verb names who may call it, and the
dispatcher checks that before anything else.

WHY A TABLE (code review 2026-09-10, Architecture 1, carried three reviews).
``Broker.handle`` was a 313-line if-chain at cyclomatic complexity 51 whose
authorization was POSITIONAL: a gateway-PID gate sat two thirds of the way
down, five hand-rolled agent-uid checks sat above it, and whether a verb was
gated at all depended on where in the chain someone had typed it. A verb
added above the gate was ungated by accident; the jobs group already
showed the alternative (a table with ``_gate`` as its first statement).

THE CONTRACT. Each ``Verb`` declares an ``auth`` set. ``dispatch`` resolves
the peer's classes from the socket credentials (pid, uid) FIRST and refuses
with ``PermissionError`` unless at least one declared class matches; only
then does it call the handler. A handler never sees an unauthorized caller,
and none re-checks the peer. ``tests/broker-verb-registry.test.ts`` pins the
verb set and that every row carries an auth class;
``workspace_broker/tests/test_verb_table.py`` drives this dispatcher with a
wrong peer for every verb and asserts the refusal, so the gate is
behavioural, not textual.

THE FOUR CLASSES.

``GATEWAY``    the peer PID is the gateway process. Reserved for verbs that
               must not be reachable from a cron pre_run child or an
               execute_code turn: the generic audit append, both transmit
               channels, the job control plane, the reviewed-Workspace pair.
``AGENT``      the peer uid is the agent uid (resolved lazily, see
               ``Broker._resolve_agent_uid``; unresolvable stays fail-closed).
               The one-pinned-action_type appenders, the escalation and
               casework ledgers, the establishment verbs.
``ROOT``       uid 0: the runner daemon, the rehearsal, a Captain-side skill.
``ANY``        no gate. Only ``health``, which is read-only.

A verb may declare several classes (any-of); the jobs group does, and its
own ``_gate`` still runs behind this one with the same answer.

Unknown actions are gateway-gated and then refused by name, in the order and
vocabulary the old fall-through used (``workspace_verbs.unknown_action``,
``job_verbs.unknown_job_action``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .broker_context import BrokerContext
from . import audit_verbs, casework_verbs, establish_verbs, job_verbs, send_as_acts, transmit_verbs, workspace_verbs
from . import dispatch_read
from . import (
    demand_verbs,
    drafting_verbs,
    enrollment_verbs,
    litigation_verbs,
    medchron_redo_reply,
    medchron_verbs,
    negotiation_verbs,
    reply_binding,
)
from . import library_edit_verbs, library_setup_verbs, library_stock_verbs
from . import (
    attachment_intake,
    control_verbs,
    delivery_proof,
    firm_answer,
    handover,
    handover_return,
    handover_settle,
    help_signals,
    job_intake,
    job_notes,
    job_measures,
    mailbox_keeper_verbs,
    msgraph_drafts,
    note_send,
    note_verbs,
    preference_purge,
    preference_record,
    records_order_acts,
    records_verbs,
    rule_record_stated,
    rule_record_verbs,
    rule_retire_verbs,
    smd_owed,
    thread_recent,
)
from .medchron_verbs import medchron_dispatch
from .reply_text import with_reply_text
from .send_witness import append_escalation_event

Handler = Callable[[BrokerContext, str, dict[str, Any], int, "int | None"], dict[str, Any]]

GATEWAY = "gateway"
AGENT = "agent_uid"
ROOT = "root"
ANY = "any"
AUTH_CLASSES: frozenset[str] = frozenset({GATEWAY, AGENT, ROOT, ANY})


@dataclass(frozen=True)
class Verb:
    name: str
    auth: frozenset[str]
    handler: Handler

    def __post_init__(self) -> None:
        if not self.auth or not self.auth <= AUTH_CLASSES:
            raise ValueError(f"verb {self.name!r} declares an unknown or empty auth set: {sorted(self.auth)}")


def _only(cls: str) -> frozenset[str]:
    return frozenset({cls})


# The jobs group's compound gates, as documented in medchron_verbs.py.
GATEWAY_OR_ROOT = frozenset({GATEWAY, ROOT})
GATEWAY_ROOT_OR_AGENT = frozenset({GATEWAY, ROOT, AGENT})
ROOT_OR_AGENT = frozenset({ROOT, AGENT})
# ADR 0089: the send-as reply notice (gateway or the inbound poller's agent uid).
GATEWAY_OR_AGENT = frozenset({GATEWAY, AGENT})


def _medchron(broker: BrokerContext, action: str, request: dict[str, Any], pid: int, uid: int | None) -> dict[str, Any]:
    out = medchron_dispatch(broker.medchron, action, request, pid, uid)
    if isinstance(out, dict) and out.get("checked"):
        # A redo's check-only submit (``redo_form``, 2026-12-03): the request
        # email must resolve as ``reply_binding.verify`` would bind the reply.
        refused = medchron_redo_reply.refusal(broker, out.get("request_ref"), out.get("requested_by"))
        if refused is not None:
            return {"ok": True, "accepted": False, "checked": False, "reason": refused}
    return out


# Each lane's single-job status read, with the reply the bind will enforce
# (reply_text.with_reply_text, mechanism 4): the lane's own dispatch underneath.
_medchron_status = with_reply_text("medchron_job", _medchron)
_demand_status = with_reply_text("demand_job", demand_verbs.demand_dispatch)
_drafting_status = with_reply_text("drafting_job", drafting_verbs.drafting_dispatch)
_litigation_status = with_reply_text("litigation_job", litigation_verbs.litigation_dispatch)
_negotiation_status = with_reply_text("negotiation_job", negotiation_verbs.negotiation_dispatch)


def _escalation(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, uid: int | None
) -> dict[str, Any]:
    # Body lives in send_witness.append_escalation_event, beside the witness
    # it has to consult. It re-checks the agent uid with the same sentence;
    # that is defence in depth, not a second policy.
    return append_escalation_event(broker, request, uid)


def _health(
    broker: BrokerContext, _action: str, _request: dict[str, Any], pid: int, _uid: int | None
) -> dict[str, Any]:
    return {
        "ok": True,
        # Answered from the socket's peer credentials, so a process cannot claim
        # it. The overlay's non-gateway tool wall (shared/gateway_identity.py)
        # asks this: a Hermes runtime that is not the gateway has every
        # audit_append refused, so it may not run tools (pilot 2026-09-21).
        "caller_is_gateway": pid == broker.gateway_pid,
        "credential_ready": broker.credential_path.is_file(),
        "customer_ready": broker.customer_path.is_file(),
        "audit_ready": broker.ledger is not None,
        "jobs_ready": broker.job_ledger is not None,
        "supported_ops": broker.operations.supported_operations(),
    }


# One line per verb ON PURPOSE: tests/broker-verb-registry.test.ts reads this
# table by regex, so a reviewer sees a verb (and its gate) being added in the
# diff, and the registry test goes red until EXPECTED_VERBS names it too.
VERBS: tuple[Verb, ...] = (
    Verb("health", _only(ANY), _health),
    # One-pinned-action_type appenders reachable from cron pre_run children
    # and execute_code turns (agent uid, non-gateway PID).
    Verb("suppressed_wake_append", _only(AGENT), audit_verbs.suppressed_wake_append),
    Verb("emitted_wake_append", _only(AGENT), audit_verbs.emitted_wake_append),
    Verb("webhook_suppressed_append", _only(AGENT), audit_verbs.webhook_suppressed_append),
    Verb("correction_propose", _only(AGENT), audit_verbs.correction_propose),
    # Every write to a firm's Smokeball, recorded before it is sent (the
    # connector's write_record.py). Agent uid for the Operator's MCP server and
    # seat-probe scripts; root for a raw ssh session and the boot reconciler.
    Verb("smokeball_write_append", ROOT_OR_AGENT, audit_verbs.smokeball_write_append),
    # CONFIG_WRITE from the root config and skills appliers, which are not the
    # gateway and so had every generic append refused (2026-10-20).
    Verb("config_write_append", _only(ROOT), audit_verbs.config_write_append),
    # SMD records that a stopped drafting job gets no hand filing, and why (2026-12-02).
    Verb("hand_filing_none_append", _only(ROOT), audit_verbs.hand_filing_none_append),
    # Every job's measurements and the limits it ran under (job_measures.py).
    Verb("job_measures_record", _only(ROOT), job_measures.record_verb),
    Verb("escalation_event_append", _only(AGENT), _escalation),
    # Case-manager casework ledger (proposals, verdicts, task writes).
    Verb("casework_event_append", _only(AGENT), casework_verbs.append_casework_event),
    # ADR 0085 establishment (fifteen verbs, one handler, one lock).
    Verb("establish_stage_document", _only(AGENT), establish_verbs.establish),
    Verb("establish_propose", _only(AGENT), establish_verbs.establish),
    Verb("establish_pending", _only(AGENT), establish_verbs.establish),
    Verb("establish_submit", _only(AGENT), establish_verbs.establish),
    Verb("establish_status", _only(AGENT), establish_verbs.establish),
    Verb("act_propose", _only(AGENT), establish_verbs.establish),
    Verb("act_commit", _only(AGENT), establish_verbs.establish),
    Verb("establish_decline", _only(AGENT), establish_verbs.establish),
    Verb("establish_lapse_notified", _only(AGENT), establish_verbs.establish),
    Verb("establish_notify_claim", _only(AGENT), establish_verbs.establish),
    Verb("establish_notify_release", _only(AGENT), establish_verbs.establish),
    Verb("ops_propose", _only(AGENT), establish_verbs.establish),
    Verb("ops_resolve", _only(AGENT), establish_verbs.establish),
    Verb("ops_ask_sent", _only(AGENT), establish_verbs.establish),
    # SMD closes an ops request quietly: the requester was already answered
    # elsewhere, so no letter may follow. Root only (a person on the seat).
    Verb("ops_close_by_smd", _only(ROOT), establish_verbs.establish),
    # SMD ends a stated rule quietly (rules-by-hand stopgap). Root only.
    Verb("rule_close_by_smd", _only(ROOT), establish_verbs.establish),
    # SMD records a firm rule the client asked for in writing, checked against
    # the client's own email in the mailbox, and installed through the path a
    # confirmed yes takes; and reads where it stands. Root only.
    Verb("rule_record_by_smd", _only(ROOT), rule_record_verbs.record_verb),
    Verb("rule_record_probe", _only(ROOT), rule_record_verbs.probe_verb),
    # A rule an attorney stated in an email, recorded as stated by the seat itself, on the
    # same checks and path; only where logic_in_code.rules_by_hand is enforce. Agent only.
    Verb("rule_record_stated", _only(AGENT), rule_record_stated.record_verb),
    # SMD retires an installed rule as a duplicate of a surviving one, through
    # the same install path; and reads whether the store converged. Root only.
    Verb("rule_retire_by_smd", _only(ROOT), rule_retire_verbs.retire_verb),
    Verb("rule_retire_probe", _only(ROOT), rule_retire_verbs.probe_verb),
    # A signer's sentence from their own revision request kept as their rule for the kind, on the
    # recorder's checks and path (the workspace, after the revision is filed); and SMD's removal of
    # those rules, with its probe. Root only.
    Verb("preference_record", _only(ROOT), preference_record.record_verb),
    Verb("preference_purge", _only(ROOT), preference_purge.purge_verb),
    Verb("preference_purge_probe", _only(ROOT), preference_purge.probe_verb),
    # Which own rules a sent read-back carried, and which one a reply answers.
    Verb("establish_readback_sent", _only(AGENT), establish_verbs.readback),
    Verb("establish_readback_for", _only(AGENT), establish_verbs.readback),
    Verb("establish_readback_owed", _only(AGENT), establish_verbs.readback),
    Verb("establish_block_seed", _only(ROOT), establish_verbs.readback),
    Verb("establish_readback_handoff", _only(AGENT), establish_verbs.readback),
    Verb("establish_reopen_lapsed", _only(AGENT), establish_verbs.readback),
    Verb("establish_restated", _only(AGENT), establish_verbs.readback),
    Verb("establish_install_watch", _only(AGENT), establish_verbs.readback),
    Verb("establish_install_check", _only(AGENT), establish_verbs.readback),
    # Work SMD owes a person (a help question, a rule not recorded), recorded now.
    Verb("smd_owed_record", _only(AGENT), smd_owed.record_verb),
    # The open owed items, no lookback: the seat's smd_owed runtime read (triage).
    Verb("smd_owed_open", ROOT_OR_AGENT, smd_owed.open_verb),
    # The hand-over's clock on the seat: each lane daemon's tick ends rows past their deadline (handover.py).
    Verb("handover_sweep", _only(ROOT), handover.sweep_verb),
    # The hand-over's return from the firm's workspace (handover_return.py): root's jobs.handover_seat.
    Verb("handover_row", _only(ROOT), handover_return.verb),
    Verb("handover_mail", _only(ROOT), handover_return.verb),
    Verb("handover_deliver", _only(ROOT), handover_return.verb),
    Verb("handover_end", _only(ROOT), handover_return.verb),
    Verb("handover_stage", _only(ROOT), handover_return.verb),
    Verb("handover_stop_open", _only(ROOT), handover_return.verb),
    Verb("handover_answered", _only(ROOT), handover_return.verb),
    # The workspace sets the matter on a row that has none, by the pair root read from the seat's connector.
    Verb("handover_matter", _only(ROOT), handover_settle.verb),
    # The firm's reply to a job's one fixed question, read for the firm's workspace (firm_answer.py).
    Verb("firm_answer_thread", _only(ROOT), firm_answer.verb),
    Verb("firm_answer_file", _only(ROOT), firm_answer.verb),
    # ss#2614 routine 11; compound gates per medchron_verbs.py.
    Verb("medchron_job_submit", GATEWAY_OR_ROOT, job_intake.straight_to_workspace(_medchron)),
    Verb("medchron_job_status", GATEWAY_ROOT_OR_AGENT, _medchron_status),
    Verb("medchron_allowance", GATEWAY_ROOT_OR_AGENT, _medchron),
    Verb("medchron_job_list", ROOT_OR_AGENT, _medchron),
    # An update's new documents, computed from the listing and the coverage
    # record (medchron_progress.update_files). Read-only.
    Verb("medchron_update_files", GATEWAY_ROOT_OR_AGENT, _medchron),
    # The help review's job outcomes (ss-console#3423 increment 3): lane, state,
    # hold class and request ref per held/failed job, read-only, no matter content.
    # The agent uid (the initiation plugin's review tool) and root may read it.
    Verb("help_job_signals", GATEWAY_ROOT_OR_AGENT, help_signals.help_job_signals),
    # The weekly records chase (letter 416 #10): the records orders the Operator
    # placed (committed acts), read-only, no facility or client. Agent uid and root.
    Verb("records_orders_placed", ROOT_OR_AGENT, records_order_acts.records_orders_placed),
    Verb("medchron_job_record", _only(ROOT), _medchron),
    Verb("medchron_backfill_covered", _only(ROOT), _medchron),
    # Keeps a pre-2026-10-29 job's units from its job dir. Root only, no agent tool.
    Verb("medchron_units_backfill", _only(ROOT), _medchron),
    # Replaces a delivered job's coverage record recomputed from its job dir. Root only.
    Verb("medchron_covered_recompute", _only(ROOT), _medchron),
    Verb("medchron_job_resume", _only(ROOT), _medchron),
    # SMD's page credit against the allowance (2026-10-29). Root only.
    Verb("medchron_allowance_credit", _only(ROOT), _medchron),
    # The demand job's request edge (demand_verbs.py); same compound gates as
    # the chronology. Submit's requester and message ref come from the turn's
    # verified inbound (the overlay), never the model. Resume has no agent tool.
    Verb("demand_job_submit", GATEWAY_OR_ROOT, job_intake.straight_to_workspace(demand_verbs.demand_dispatch)),
    Verb("demand_job_status", GATEWAY_ROOT_OR_AGENT, _demand_status),
    Verb("demand_allowance", GATEWAY_ROOT_OR_AGENT, demand_verbs.demand_dispatch),
    Verb("demand_job_record", _only(ROOT), demand_verbs.demand_dispatch),
    Verb("demand_job_resume", _only(ROOT), demand_verbs.demand_dispatch),
    # A NEW job for a finished one, same envelope (digest-checked). Root only.
    Verb("demand_job_rerun", _only(ROOT), demand_verbs.demand_dispatch),
    # The drafting job's request edge (drafting_verbs.py): the demand lane's
    # gates exactly, minus the re-run. Resume has no agent tool.
    Verb("drafting_job_submit", GATEWAY_OR_ROOT, job_intake.straight_to_workspace(drafting_verbs.drafting_dispatch)),
    Verb("drafting_job_status", GATEWAY_ROOT_OR_AGENT, _drafting_status),
    Verb("drafting_allowance", GATEWAY_ROOT_OR_AGENT, drafting_verbs.drafting_dispatch),
    Verb("drafting_job_record", _only(ROOT), drafting_verbs.drafting_dispatch),
    Verb("drafting_job_resume", _only(ROOT), drafting_verbs.drafting_dispatch),
    Verb("drafting_job_add_to_request", GATEWAY_OR_ROOT, drafting_verbs.drafting_dispatch),
    # "Set up our ..." (library_setup_verbs.py): the drafting lane's second kind
    # of job. Its status and record ride the drafting verbs above.
    Verb("library_setup_submit", GATEWAY_OR_ROOT, library_setup_verbs.dispatch),
    # The administrator's choice from the list (library_setup_choose.py): the
    # gateway's tool call or root. The made file's hand-off to the root writer
    # and its answer: the runner daemon (root) only.
    Verb("library_setup_choose", GATEWAY_OR_ROOT, library_setup_verbs.dispatch),
    Verb("library_setup_accept_submit", _only(ROOT), library_setup_verbs.dispatch),
    Verb("library_setup_accept_status", _only(ROOT), library_setup_verbs.dispatch),
    # A firm's own save of its accepted library file (library_edit_verbs.py),
    # handed to the root writer by the runner daemon after a job: root only.
    Verb("library_edit_submit", _only(ROOT), library_edit_verbs.dispatch),
    Verb("library_edit_status", _only(ROOT), library_edit_verbs.dispatch),
    # SMD's stocking of one example (library_stock_verbs.py), sent by the seat
    # command jobs.library_stock_seat as root: no gateway, no agent.
    Verb("library_stock_submit", _only(ROOT), library_stock_verbs.dispatch),
    Verb("library_stock_status", _only(ROOT), library_stock_verbs.dispatch),
    # The litigation status job's request edge (litigation_verbs.py). Submit's
    # table gate admits all three classes because it has two forms; the handler
    # pins each form to its peers (a request from the gateway or root, a
    # scheduled run from the cron pre_run's agent uid or root, never the
    # gateway). No allowance verb: the lane is metered by the firm's monthly
    # budget, read on root's status. Resume and close have no agent tool.
    Verb("litigation_job_submit", GATEWAY_ROOT_OR_AGENT, litigation_verbs.litigation_dispatch),
    Verb("litigation_job_status", GATEWAY_ROOT_OR_AGENT, _litigation_status),
    Verb("litigation_job_record", _only(ROOT), litigation_verbs.litigation_dispatch),
    Verb("litigation_job_resume", _only(ROOT), litigation_verbs.litigation_dispatch),
    # SMD's close of a held job it finished by hand: root only, no agent tool.
    Verb("litigation_job_close", _only(ROOT), litigation_verbs.litigation_dispatch),
    # The negotiation watch's request edge (negotiation_verbs.py): scheduled
    # only, so submit is the cron pre_run's agent uid or root, never a turn.
    # Status serves the completion turn a notice's message. Resume has no tool.
    Verb("negotiation_job_submit", ROOT_OR_AGENT, negotiation_verbs.negotiation_dispatch),
    Verb("negotiation_job_status", GATEWAY_ROOT_OR_AGENT, _negotiation_status),
    Verb("negotiation_job_record", _only(ROOT), negotiation_verbs.negotiation_dispatch),
    Verb("negotiation_job_resume", _only(ROOT), negotiation_verbs.negotiation_dispatch),
    # Matter records by email (records_verbs.py, ADR 0102 amendment 4): a staff
    # member's request queued from the turn (gateway) or by SMD on the seat
    # (root, which alone may queue with no acknowledgement). No agent uid: no
    # cron or execute_code child queues a records job. Record, resume and close
    # are the runner daemon's and SMD's, root only.
    Verb("records_job_submit", GATEWAY_OR_ROOT, records_verbs.records_dispatch),
    Verb("records_job_status", GATEWAY_ROOT_OR_AGENT, records_verbs.records_dispatch),
    Verb("records_job_record", _only(ROOT), records_verbs.records_dispatch),
    Verb("records_job_resume", _only(ROOT), records_verbs.records_dispatch),
    Verb("records_job_close", _only(ROOT), records_verbs.records_dispatch),
    # SMD notes (note_verbs.py, 2026-10-15): SMD has the Operator tell a firm
    # colleague something in her own thread. The dry run, root only.
    Verb("note_preview", _only(ROOT), note_verbs.preview_verb),
    # The note recorded and sent by the broker itself, in its recorded words,
    # once, with no model and no wake (note_send.py, 2026-12-09).
    Verb("note_send", _only(ROOT), note_send.send_verb),
    # Proven delivery (2026-10-13): the runner daemon's alert row and its read
    # of a job's bound replies. Root only: no turn raises or reads them.
    Verb("delivery_proof_alert", _only(ROOT), delivery_proof.alert_verb),
    Verb("delivery_proof_record", _only(ROOT), delivery_proof.record_verb),
    Verb("delivery_reply_status", _only(ROOT), delivery_proof.reply_status_verb),
    # A code-sent job's reply sent by the broker itself (job_notes.py,
    # 2026-11-06): a held, failed or waiting drafting job's note, or any reply
    # whose DELIVER wake was lost. Root only: the runner daemon, never a turn.
    Verb("job_note_send", _only(ROOT), job_notes.send_verb),
    # The mailbox keeper (mailbox_keeper_verbs.py, Class N, 2026-11-13): trash
    # settled SMD Ops alert threads and send the one daily list, all decided in
    # code. The cron pre_run's agent uid or root (the $0 dry-run rehearsal). The
    # caller names only the mode; the recipient is the skill's authored
    # digest_recipient and the email is code-rendered, sent through the fenced
    # audited transmit, at most once per seat-local day.
    Verb("mailbox_keeper_run", ROOT_OR_AGENT, mailbox_keeper_verbs.run_verb),
    # The request control (control_verbs.py). The mailbox poller lists an email; the rest is the root control loop's.
    # No caller asks while a seat's request_control is off.
    Verb("control_listed", _only(AGENT), control_verbs.listed),
    Verb("control_rows", _only(ROOT), control_verbs.rows),
    Verb("control_settle", _only(ROOT), control_verbs.settle),
    Verb("control_mail", _only(ROOT), control_verbs.mail),
    Verb("control_answered", _only(ROOT), control_verbs.answered),
    Verb("control_file", _only(ROOT), attachment_intake.put_verb),
    Verb("control_reply", _only(ROOT), control_verbs.reply),
    Verb("control_sent", _only(ROOT), control_verbs.sent),
    # Gateway-only from here down.
    Verb("audit_append", _only(GATEWAY), audit_verbs.audit_append),
    Verb("agentmail_send", _only(GATEWAY), transmit_verbs.agentmail),
    Verb("agentmail_reply", _only(GATEWAY), transmit_verbs.agentmail),
    Verb("msgraph_send", _only(GATEWAY), transmit_verbs.msgraph),
    Verb("msgraph_reply", _only(GATEWAY), transmit_verbs.msgraph),
    # Whether the reply stamped with one dispatch nonce went (dispatch_read.py): a reply whose answer was lost.
    Verb("reply_dispatched", _only(GATEWAY), dispatch_read.verb),
    # A file for a reply, in chunks, into the broker's own spool (ADR 0102,
    # attachment_intake.py). The gateway (a turn's files reply) or root (the
    # records lane's report, which spools its cuts before writing the review
    # row). Never the agent uid: a cron or execute_code child cannot stage bytes.
    Verb("attachment_put", GATEWAY_OR_ROOT, attachment_intake.put_verb),
    # The verified reply binding (reply_binding.py): a turn no inbound opened
    # answers one earlier email, once, to its verified sender. Gateway-only like
    # the channel it transmits on; the check verb is gateway-only too, because
    # it reads the mailbox.
    Verb("msgraph_reply_bind", _only(GATEWAY), reply_binding.bind_verb),
    Verb("msgraph_reply_bound", _only(GATEWAY), reply_binding.reply_verb),
    # The relay's working draft, deleted once its reply has gone out
    # (msgraph_drafts.py: the Drafts-folder leak, ashton-price 2026-10-12).
    # Gateway-only: the relay is the only caller, and only a draft is deleted.
    Verb("msgraph_discard_draft", _only(GATEWAY), msgraph_drafts.discard_draft_verb),
    # What this mailbox already sent in the thread of the turn's own email, and
    # the drafting files delivered for it (thread_recent.py, 2026-11-23): the
    # turn's context, so a reply never contradicts the thread. Gateway-only.
    Verb("thread_recent", _only(GATEWAY), thread_recent.recent_verb),
    # ADR 0089 staff send-as: propose and decide transmit (the approval email;
    # the send AS a staff member), so they are gateway-only like the channels.
    # The reply notice goes to a fixed recipient about an already-sent draft and
    # may come from the inbound poller, which runs as the agent uid.
    Verb("send_as_propose", _only(GATEWAY), send_as_acts.propose_verb),
    Verb("send_as_decide", _only(GATEWAY), send_as_acts.decide_verb),
    Verb("send_as_match_reply", GATEWAY_OR_AGENT, send_as_acts.match_reply_verb),
    # A click on an approve button. The seat's web gate runs as the agent uid, so
    # this cannot be GATEWAY-only; the authorization is the signed token, whose
    # key is broker-owned at 0600 and unreadable to this caller (ADR 0089
    # amendment 5a). The verb carries no approver field for the same reason: the
    # row's approver is the only person a click can ever act as.
    Verb("send_as_decide_link", GATEWAY_OR_AGENT, send_as_acts.decide_link_verb),
    # ADR 0106 invite-code enrollment: the webhook router, before any model
    # turn, asks the broker to redeem a code an unlisted sender emailed.
    # Gateway-only: no cron child, execute_code turn or root shell redeems.
    Verb("sender_enrollment_redeem", _only(GATEWAY), enrollment_verbs.redeem_verb),
    # ...and an administrator's request for a code (the guide's tool): the
    # broker mints it and sends it to that administrator; the turn sees an id.
    Verb("sender_enrollment_issue", _only(GATEWAY), enrollment_verbs.issue_verb),
    Verb("job_create", _only(GATEWAY), job_verbs.job_create),
    Verb("job_list_claimable", _only(GATEWAY), job_verbs.job_list_claimable),
    Verb("job_list", _only(GATEWAY), job_verbs.job_list),
    Verb("job_read", _only(GATEWAY), job_verbs.job_read),
    Verb("job_cancel", _only(GATEWAY), job_verbs.job_cancel),
    Verb("job_claim", _only(GATEWAY), job_verbs.job_claim),
    Verb("job_heartbeat", _only(GATEWAY), job_verbs.job_heartbeat),
    Verb("job_record", _only(GATEWAY), job_verbs.job_record),
    Verb("job_idem_begin", _only(GATEWAY), job_verbs.job_idem_begin),
    Verb("job_idem_complete", _only(GATEWAY), job_verbs.job_idem_complete),
    Verb("authorize", _only(GATEWAY), workspace_verbs.authorize),
    Verb("execute", _only(GATEWAY), workspace_verbs.execute),
)


def _base(handler: Handler) -> Handler:
    """The lane dispatch under a status read's reply-text wrapper
    (``reply_text.with_reply_text`` keeps it as ``__wrapped__``), so the
    parity checks below still see which lane each row belongs to."""
    return getattr(handler, "__wrapped__", handler)


TABLE: dict[str, Verb] = {verb.name: verb for verb in VERBS}
if len(TABLE) != len(VERBS):
    raise RuntimeError("duplicate verb name in the broker verb table")
if set(establish_verbs.VERBS) != {v.name for v in VERBS if _base(v.handler) is establish_verbs.establish}:
    raise RuntimeError("the establishment rows above and establish_verbs.VERBS disagree")
if set(establish_verbs.READBACK_VERBS) != {v.name for v in VERBS if _base(v.handler) is establish_verbs.readback}:
    raise RuntimeError("the read-back rows above and establish_verbs.READBACK_VERBS disagree")
# The same parity the establishment rows have had since they were added. It was
# missing here, so a medchron verb could be named in one list and not the other:
# present in medchron_verbs.VERBS but absent from this table is a verb the
# dispatcher will never route, and the reverse is a verb the module's own
# inventory does not know it owns. Either way the failure is silent.
if set(medchron_verbs.VERBS) != {v.name for v in VERBS if _base(v.handler) is _medchron}:
    raise RuntimeError("the medchron rows above and medchron_verbs.VERBS disagree")
if set(demand_verbs.VERBS) != {v.name for v in VERBS if _base(v.handler) is demand_verbs.demand_dispatch}:
    raise RuntimeError("the demand rows above and demand_verbs.VERBS disagree")
if set(drafting_verbs.VERBS) != {v.name for v in VERBS if _base(v.handler) is drafting_verbs.drafting_dispatch}:
    raise RuntimeError("the drafting rows above and drafting_verbs.VERBS disagree")
if set(library_setup_verbs.VERBS) != {v.name for v in VERBS if _base(v.handler) is library_setup_verbs.dispatch}:
    raise RuntimeError("the library setup rows above and library_setup_verbs.VERBS disagree")
if set(library_edit_verbs.VERBS) != {v.name for v in VERBS if _base(v.handler) is library_edit_verbs.dispatch}:
    raise RuntimeError("the library edit rows above and library_edit_verbs.VERBS disagree")
if set(library_stock_verbs.VERBS) != {v.name for v in VERBS if _base(v.handler) is library_stock_verbs.dispatch}:
    raise RuntimeError("the library stock rows above and library_stock_verbs.VERBS disagree")
if set(litigation_verbs.VERBS) != {v.name for v in VERBS if _base(v.handler) is litigation_verbs.litigation_dispatch}:
    raise RuntimeError("the litigation rows above and litigation_verbs.VERBS disagree")
if set(negotiation_verbs.VERBS) != {
    v.name for v in VERBS if _base(v.handler) is negotiation_verbs.negotiation_dispatch
}:
    raise RuntimeError("the negotiation rows above and negotiation_verbs.VERBS disagree")
if set(records_verbs.VERBS) != {v.name for v in VERBS if _base(v.handler) is records_verbs.records_dispatch}:
    raise RuntimeError("the records rows above and records_verbs.VERBS disagree")
if set(note_verbs.VERBS) != {v.name for v in VERBS if v.name.startswith("note_")}:
    raise RuntimeError("the note rows above and note_verbs.VERBS disagree")


def peer_classes(broker: BrokerContext, peer_pid: int, peer_uid: int | None) -> frozenset[str]:
    """The auth classes this peer satisfies, from its socket credentials."""
    classes = {ANY}
    if peer_pid == broker.gateway_pid:
        classes.add(GATEWAY)
    if peer_uid == 0:
        classes.add(ROOT)
    agent_uid = broker._resolve_agent_uid()
    if agent_uid is not None and peer_uid == agent_uid:
        classes.add(AGENT)
    return frozenset(classes)


def _refusal(action: str, auth: frozenset[str]) -> PermissionError:
    if auth == _only(GATEWAY):
        return PermissionError("request did not originate from the gateway process")
    if auth == _only(AGENT):
        return PermissionError(f"{action} requires a caller running as the agent uid")
    return PermissionError(f"{action} is not permitted for this caller")


def check_auth(broker: BrokerContext, action: str, auth: frozenset[str], peer_pid: int, peer_uid: int | None) -> None:
    if not (auth & peer_classes(broker, peer_pid, peer_uid)):
        raise _refusal(action, auth)


def dispatch(broker: BrokerContext, request: dict[str, Any], peer_pid: int, peer_uid: int | None) -> dict[str, Any]:
    action = request.get("action")
    verb = TABLE.get(action) if isinstance(action, str) else None
    if verb is not None:
        check_auth(broker, verb.name, verb.auth, peer_pid, peer_uid)
        return verb.handler(broker, verb.name, request, peer_pid, peer_uid)
    name = action if isinstance(action, str) else ""
    check_auth(broker, name, _only(GATEWAY), peer_pid, peer_uid)
    if name.startswith("job_"):
        return job_verbs.unknown_job_action(broker, name, request, peer_pid, peer_uid)
    return workspace_verbs.unknown_action(broker, name, request, peer_pid, peer_uid)
