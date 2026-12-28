"""Conversational establishment — an Operator admin teaches the firm's voice/shape.

WHAT THIS CLOSES (ss ADR 0085, ss-console #2160/#2161/#2162). ADR 0083 defined
authoring as plain speech, and the first implementation wave quietly inverted it
into a portal form. This plugin restores the model: an **Operator admin**
(``scope.admins``, the third instance of the authored allow-list shape) points
the Operator at a named set of the firm's own documents and says "establish the
voice" / "establish this document's shape". The Operator reads the documents in
place, stages them through the broker, drafts the spec against a root-computed
profile, and submits — and the ROOT-side intake daemon (``establish_intake/``)
runs the distillation compilers as write gates before anything is installed.
Effect is immediate on completion (ADR 0085 §3): the restriction to admins, the
server-side provenance verification, and the compiler gates are the safety — a
second approval beat is not.

THE TRUST TOPOLOGY, in one paragraph. The agent uid can reach only
wrapped tools, each one broker-verb round trip over the unix socket. The broker
(its own uid) validates, rebuilds every field from a bounded set, and writes
into a spool the agent cannot open. The intake daemon (root, the only holder of
R2 creds) verifies the spool files' uid and hashes, runs the compiler gates as
subprocesses, and only then merge-writes the vault object the fail-static
``spec_applier`` polls. The agent never touches the spool, R2, or the spec tree;
the broker never holds R2 creds; root's input surface is broker-authored files
only. This plugin is the thinnest layer of that stack on purpose: NO validation
beyond shape lives here, because the broker's verdict is the one that counts and
a second, drifting schema in the untrusted layer helps nobody.

WHY THERE IS **NO SESSION-TAINT GATE ON THE DOCUMENT VERBS**, unlike
hermes-smd-corrections. Captain decision, 2026-08-02 (same-breath
establishment; recorded in the intake design's amendment block, point 1): the
establishment turn READS the firm's own documents through a connector, so the
very turn that must submit is a turn that ingested external content — a taint
gate would refuse every legitimate establishment. The threat model was
presented and rated acceptable: the admin allow-list is the gate, the broker
verifies provenance server-side, and the compiler gates (leak check above all)
bound what a hostile document could smuggle into a spec. Do not "fix" this by
adding a taint check to staging or to a corpus-fed submit; that is the one
decision this file is built on.

A STANDING RULE HAS ITS OWN ROUTE AND WAITS FOR NOBODY. When anyone on the
client's staff says how documents should read from now on, ``establish_propose``
records it in the same turn and returns the one sentence the reply carries;
``establish_undo`` takes one back (:mod:`shared.stated_rules`,
:mod:`.stated_tools`). There is no read-back, no yes and no administrator in
between. Its words must be the sender's own, copied from this email, which is what
keeps a sentence from outside the firm from becoming a rule on a turn that also
read outside mail.

A HELD ACT IS STILL ASKED ABOUT (ss-console operator-own-matter). A calendar
deletion, a records order or a commitment changes the firm's system of record, so
the broker holds it, the reply carries the broker's own sentence for it
(:func:`_readback_gate`) and asks whether to go ahead. :func:`_confirmation_note`
decides at ``pre_llm_call`` whether the answer released it, using
:mod:`shared.rule_confirm`: any Operator administrator's plain yes does, and
nobody else's does.

ONE OUTCOME LETTER, EVEN WITH TWO OBSERVERS (ss-console#2546, live
2026-08-23T13:15Z). A request that ends while the person is away, an act nobody
answered or SMD's answer to an operations request, is reported by the sweeper or
by the person's own next turn, whichever comes first. The broker's mark is written
AFTER a send returns sent -- on purpose, so a send that never went cannot be
recorded as a person having been told -- which leaves a window in which both have
read an unreported row. So every outcome letter is claimed by proposal id before
it is dispatched (:data:`_OUTCOME_CLAIMED`, taken in :func:`_notify_requester`),
and the claim is released only when the send did not go.

AND THAT CLAIM IS THE BROKER'S, because the first version of it was this
process's and the letter still went twice (2026-08-23,
vfy_01M0QK1927KP54R7J13J2TH3WZ). The seat runs this plugin in TWO processes, the
gateway and its child ``hermes-smd-webhook-gate``, each with its own sweeper
thread and its own copy of the register. The broker is the one process both share:
:func:`_claim_outcome_send_across_processes` asks it, and a refusal -- a lost race,
an unreachable broker, or a broker too old to know the verb -- means this observer
sends nothing and marks nothing. An unmarked row is a letter that is late rather
than lost.

WHY THE ADMIN CHECK IS A HOOK rather than a check inside the handlers: Hermes
hands a tool handler only ``task_id``/``user_task`` (``model_tools.py``
dispatch) — never ``sender_id`` or ``session_id``. ``pre_llm_call`` is the one
hook that sees ``sender_id``, so admin classification is resolved there against
the LIVE ``scope.admins`` (a config edit applies on the next message, ADR 0044)
and stashed per session; ``pre_tool_call`` — the one hook that can block — reads
the stash. Last-writer-wins on sender-attributed turns: a mid-session non-admin
message downgrades the stash, which is the fail-safe direction. Same split as
``hermes-smd-corrections`` (the exemplar this mirrors).

WHY THERE IS A NUDGE (admin turns only): a tool the model is never told to
reach for is a tool that does not exist (overlay #170 — ``record_peer_preference``
shipped registered and got ZERO rows fleet-wide). Gated on the stash saying this
turn's sender is an admin, so it never advertises what ``pre_tool_call`` would
refuse.

CORRECTION PROMOTION IS A USE OF THIS PATH, NOT A VERB. An admin saying "apply
Sarah's correction" flows the property edit through ``establish_submit`` with
the captured correction cited in ``source_ref`` — the admin (via the agent's
draft) authors the spec bytes, and NOTHING in this plugin or the intake turns a
captured statement into spec bytes automatically. The witness-never-author
invariant moves only for admin-instructed establishment (ADR 0085 §4);
correction capture itself is unchanged for everyone else.

MAILBOX-POSSESSION CEREMONY ON AGENTMAIL CUSTODY (ss ADR 0085 §5, ss#2164).
Admin authority is an email identity, and on an AgentMail-custody seat the
``From`` header is a claim, not proof: the #2164 probe found no per-message
SPF/DKIM/DMARC verdict a seat can require (WEAK). So on those seats — and only
those — an admin's FIRST establishment is withheld behind a one-time ceremony:
the Operator emails a challenge code to the ROSTERED admin address (the
authored ``scope.admins`` entry, never a claimed From display or Reply-To), and
the admin's reply containing the code confirms mailbox possession and
permanently unlocks establishment for that entry. State + rules live in
``shared/admin_possession.py`` (durable SQLite, the exposure-override
precedent); this plugin contributes the three seams:

* the ``pre_tool_call`` gate withholds ``establish_*`` for an unconfirmed admin
  and instructs the ONE challenge send — through the model's own email tools at
  the seat's authored posture, the same seam every system-initiated mail (the
  escalation and report paths) uses, never a raw send that bypasses the trust
  gate;
* a recipient lock in the same hook: any outbound-shaped tool call carrying a
  live challenge code may only ship to exactly the rostered admin address, so a
  prompt-injected "forward that code" or a Reply-To hijack is refused
  mechanically rather than by model goodwill;
* ``pre_llm_call`` detects the confirming reply (rostered admin sender + the
  live code in the message) at the same seam where sender attribution already
  exists.

CHANNEL SCOPING. The ceremony binds only where the authored Email connector is
AgentMail custody. A ``msgraph`` seat is exempt: the instruction arrives
intra-tenant and the firm's own Exchange Online Protection authenticates the
sender before the Operator ever reads it (ADR 0085 §5). A seat with no enabled
Email connector is exempt too — with no mail channel, an admin-classed turn
arrived on a channel that carries its own authentication. The console
``/mcp/turn`` channel is exempt structurally: its dispatch body
(``webhook_gate._drive_agent_turn``) carries no sender identity, so an MCP turn
can never admin-classify against ``scope.admins`` and never reaches this gate;
if connector sender attribution is ever added (ADR 0057 grants on the seat),
that change must carry a channel marker to keep the exemption, because this
gate fails toward requiring the ceremony. Any OTHER mail adapter gets the
ceremony until its inbound-authentication posture is probed — unknown custody
is spoofable until proven otherwise.

THE PER-PERSON LAYER (ADR 0085 §6, ss#2067): SAME PRIMITIVE, NARROWER
PREDICATE. Any rostered person customizes voice/format for THEIR OWN work by
telling the Operator — no admin needed, because the person's own rostered
identity is the authority over their own preferences. The mechanism is the
same ``pre_llm_call`` sender stash the admin gate reads, evaluated by the SAME
``pre_tool_call`` hook under a second predicate: a ``scope: "person"`` submit
passes only when its ``person`` argument EXACTLY equals the stashed attributed
sender. The hook cannot rewrite tool arguments (docs/hook-surface.md — only a
block directive is interpreted), so the "stamp" is enforced as an exact-match
refusal: any submit naming a subject other than the person speaking is
blocked, never repaired, which pins the wire value to the attribution just as
a stamp would. Admin identity does NOT satisfy the person predicate for
someone else's preferences — the person's voice is theirs (an admin may of
course establish their own). Personal preferences REFINE the firm floor; the
firm spec gate's pass conditions are untouched by any of this.

THE POSSESSION CEREMONY BINDS PERSON SCOPE TOO, on the same custody boundary:
sender==subject is only as strong as sender attribution, and on AgentMail
custody a forged ``From`` naming a rostered person could author that person's
preference artifact — which the pointer then feeds into every future draft
produced for them. Same attack as the admin spoof, smaller blast radius, same
fix: the person's FIRST person-scoped establishment on a spoofable-custody
seat is withheld until their mailbox is confirmed once (person table in
``shared/admin_possession.py``; re-arm rule is ROSTER membership rather than
``scope.admins``). A mailbox already confirmed through the ADMIN ceremony
cross-accepts — possession is a fact about a mailbox, not a role. Tenant-
custody and no-mail seats are exempt exactly as for admins. ``establish_status``
is exempt from BOTH ceremonies: it writes nothing, and its results are only
reachable through a broker-minted secret run id from a submit that already
passed the gates.

DOCUMENTS ARE STAGED BY REFERENCE, NOT BY TRANSCRIPTION (ss#2247). Staging once
took the document's text as a tool argument, which made "the corpus is what the
firm actually wrote" a property the model had to achieve by careful copying.
It cannot: live on the pilot 2026-08-11, a 19,114 character letter staged as
19,066, and another came through with an equal-length character substitution.
So ``on_post_tool_call`` observes every connector document read and holds the
raw text (``shared/read_capture.py``); ``on_pre_tool_call`` — the only seam with
both a session and a veto — reassembles the windows THAT SESSION read and
stashes them for the handler; and for a captured connector a model-supplied
``text`` is refused UNCONDITIONALLY. Unconditionally, rather than "when a
capture exists", because anything that clears the capture would otherwise
reopen the transcription path silently. The broker and the root intake are
untouched: they receive the same field on the wire, now carrying bytes nobody
retyped.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time
from collections import OrderedDict
from typing import Any

from shared import (
    act_broker,
    admin_possession,
    broker_socket,
    matter_gate,
    msgraph_broker,
    provenance,
    read_capture,
    rule_confirm,
    rule_dispatch,
    rules_by_hand,
    send_anchor,
    send_dispatch,
    work_claims,
)
from shared import (
    operations_request as ops_request,
)
from shared.action_classes import ActionClass, BannedToolError, classify_tool
from shared.customer_config import CustomerConfig
from shared.inbound import (
    SESSION_INBOUND_ORIGIN,
    origin_of_turn,
    unwrap_inbound,
)
from shared.outbound_recipient import DRAFT_RECORD_TOOLS, extract_to_recipients
from shared.output_classes import OUTPUT_CLASSES, is_output_class
from shared.output_classes import catalogue as output_class_catalogue
from shared.pending_acts import PENDING_ACTS, ConfirmedAct
from shared.pending_send import PENDING_SEND
from shared.result_unwrap import peel_envelopes
from shared.tool_registration import register_wrapped_tool

from . import nudges, stated_tools
from . import sweeper as lapse_sweeper
from .nudges import _CLASS_CHOICE_MAP
from .operations_tool import (  # noqa: F401 - tests read the tool text here
    _OPERATIONS_TOOL_DESCRIPTION,
    _OPERATIONS_TOOL_SCHEMA,
)
from .operations_tool import concern_fields as _concern_fields
from .operations_tool import not_recorded as _ops_not_recorded

logger = logging.getLogger(__name__)

_SOCKET_ENV = "SMD_WORKSPACE_BROKER_SOCKET"
_TIMEOUT_SECONDS = 15

#: Runtime read-tool name -> the ``source.connector`` slug the model passes.
#: A dict rather than a set so that mapping lives in exactly one place; adding a
#: second document connector is one entry here plus its arg-key spelling below.
_CAPTURED_READ_TOOLS: dict[str, str] = {"mcp_smokeball_read_document": "smokeball"}

#: The connectors whose documents are staged BY REFERENCE — model-supplied
#: ``text`` is refused for these, unconditionally (ss#2247).
_CAPTURED_CONNECTORS: frozenset[str] = frozenset(_CAPTURED_READ_TOOLS.values())

#: Mirrors ``operator/workspace_broker/server.py``'s ``MAX_REQUEST_BYTES`` — the
#: broker reads one newline-delimited frame with ``rfile.readline(...)`` and
#: refuses the WHOLE request past this, envelope and JSON escaping included. The
#: per-document ceiling is the same number, so the frame is what actually bites;
#: without the pre-check below, an over-ceiling document returns a bare
#: ``{"ok": false, "error": "request_too_large"}`` naming no field.
_MAX_FRAME_BYTES = 1_048_576

#: Assembled documents carried from ``on_pre_tool_call`` (which alone can see
#: the session and can block) to ``_stage`` (which alone can reach the broker) —
#: the same write-in-one-hook/read-in-another shape as ``_ADMIN_STASH``. Keyed
#: by document identity because a tool HANDLER cannot rely on seeing
#: ``session_id`` (overlay #141); the session check already happened at
#: assembly time. Bounded: an abandoned call must not leak a document's bytes.
_STAGE_PLANS: OrderedDict[tuple[str, str, str], tuple[str, str]] = OrderedDict()
_MAX_STAGE_PLANS = 8

TOOL_STAGE = "establish_stage_document"
TOOL_PROPOSE = "establish_propose"
TOOL_SUBMIT = "establish_submit"
TOOL_STATUS = "establish_status"

TOOL_OPERATIONS = "operations_request"

#: The broker's listing of held acts and operations requests. A verb this plugin
#: calls, never a tool the model has.
_PENDING_ACTION = "establish_pending"

ESTABLISH_TOOLS = (TOOL_STAGE, TOOL_PROPOSE, TOOL_SUBMIT, TOOL_STATUS)

#: Mirrors the vault schema + broker vocabulary. Declared here only so the model
#: sees a closed enum; the broker and the intake both re-validate it.
SPEC_PROPERTIES = ("voice", "format")

#: Session-keyed admin classification, written by ``on_pre_llm_call`` (the only
#: hook that sees ``sender_id``) and read by ``on_pre_tool_call`` (the only hook
#: that can block). Last-writer-wins per session on sender-attributed turns.
#: In-process state, same lifetime as the gateway singleton the hooks live in —
#: a restart clears it, and an unclassified session fails CLOSED at the gate.
_ADMIN_STASH: dict[str, dict[str, Any]] = {}

#: Who holds this session's establishment READ exemption (ADR 0085; the fence is
#: shared/matter_gate.py). The exemption lifts the read-time matter-mixing fence,
#: so it must cover establishment WORK and nothing else. It used to be marked on
#: every admin turn and never cleared, which turned the fence off for ordinary
#: drafting by any admin (on A&P the admins are the firm staff doing the work)
#: and kept it off after a non-admin took over the session. Now it is marked only
#: when establishment is actually underway (the admin asked for it in their own
#: words, or an establishment tool cleared its admin gate) and it is CLEARED the
#: moment the session's attributed sender is anyone other than that admin.
_EXEMPT_OWNER: dict[str, str] = {}

#: An admin's own words asking for voice or shape establishment, or for the
#: survey that precedes it. Narrow on purpose: a miss costs a recoverable
#: refusal ("read the other matter in a new session"); a false hit lifts the
#: mixing fence on ordinary work. Bare "establish" is NOT enough, because
#: "establish liability" is ordinary legal drafting.
_ESTABLISHMENT_INTENT = re.compile(
    r"\bestablish\w*\b(?:\W+\w+){0,5}?\W+(?:voice|style|shape|format|writing)\b"
    r"|\b(?:voice|shape)[- ]establishment\b"
    r"|\bsurvey\b(?:\W+\w+){0,3}?\W+(?:documents|letters|files|writing|correspondence)\b"
    r"|\bhouse style\b"
    r"|\b(?:firm'?s?|our|my)\s+(?:writing\s+)?voice\b"
    r"|\bhow\s+(?:we|the firm)\s+(?:write|writes|sound|sounds)\b",
    re.IGNORECASE,
)


def _asks_for_establishment(user_message: Any) -> bool:
    return isinstance(user_message, str) and bool(_ESTABLISHMENT_INTENT.search(user_message))


def _grant_read_exemption(session_id: str, sender: str) -> None:
    if session_id and sender:
        _EXEMPT_OWNER[session_id] = sender
        matter_gate.mark_establishment_read_exempt(session_id)


def _revoke_read_exemption(session_id: str) -> None:
    _EXEMPT_OWNER.pop(session_id, None)
    matter_gate.clear_establishment_read_exempt(session_id)


#: Held-act sentences this session owes the person again, written when an act is
#: put to them a second time (:func:`_single_outstanding_note`) and cleared when a
#: send-shaped call carries one verbatim. The recipient-lock pattern applied to
#: content rather than to an address: what the person is asked to answer has to
#: be the sentence in the broker's row, byte for byte, or their yes is a yes to
#: something else. Bounded like ``_STAGE_PLANS``.
_READBACK_OWED: OrderedDict[str, list[str]] = OrderedDict()
_MAX_READBACKS = 8

#: Sessions whose person was asked WHICH of several held acts they mean. Their
#: answer names one in their own words ("the calendar one"), which is neither a
#: tag nor a yes, so without this the next turn would say nothing about it.
_ASKED_WHICH: OrderedDict[str, None] = OrderedDict()
_MAX_ASKED_WHICH = 8

#: Sessions in which ``operations_request`` has actually passed a request to SMD
#: (ss-console#2546). Read by :func:`_operations_gate`, which refuses a reply
#: that PROMISES a routine change on a turn where nothing was passed on. The
#: register holds the fact, never the model's account of it: the entry is
#: written after the send returns sent, so a refused send leaves the gate armed
#: and the reply has to say the request did not go.
_OPERATIONS_SENT: OrderedDict[str, int] = OrderedDict()
_MAX_OPERATIONS = 8

#: Operations requests whose email to SMD had its answer lost
#: (``DispatchResult.outcome_unknown``). Their rows stay open, so a second ask
#: comes back ``duplicate_of``; this is what keeps that ask from being told the
#: request was passed on, which nobody knows. Per process, like the register
#: above; a restart forgets it, which costs one possibly-false sentence.
_OPS_OUTCOME_UNKNOWN: OrderedDict[str, None] = OrderedDict()
_MAX_OPS_OUTCOME_UNKNOWN = 64

#: Sessions in which SMD's answer to an operations request was RECORDED this
#: turn (ss-console#2546, the second wave). Read for exactly one thing: the
#: confirmation matcher is skipped on that turn, because the message that
#: answered SMD's request is not an answer to anything the firm can confirm and
#: running it through ``resolve`` would ask "which rule do you mean?".
_OPS_RESOLVED: OrderedDict[str, str] = OrderedDict()
_MAX_OPS_RESOLVED = 8

#: Operations requests this session has SEEN END, and the only thing that lets a
#: reply say one is closed (ss-console#2546, live 2026-08-23T13:21Z).
#:
#: THE LIVE FAILURE. A member of ``scope.admins`` who is NOT on
#: ``scope.ops_reply_from`` replied "done" to an operations request. Every
#: mechanism held: the answer was refused, no OPS_REQUEST_RESOLVED was written,
#: the requester was told nothing, and the row stayed open. And then the Operator
#: replied to them, "Got it, noted as complete. The ops request [7908bf4f] is
#: closed on our end." Nothing was closed. From where that administrator sat, a
#: refusal and an acceptance produced the same sentence -- which is worse than
#: the refusal being silent, because they now believe the request is answered and
#: will not chase it.
#:
#: WRITTEN FROM BROKER ANSWERS ONLY, never from anything the model said.
#: Two writers: the turn that successfully
#: recorded the answer (``ops_resolve`` returned ok), and the turn that read a
#: row already in a terminal state. Both are facts this seat observed; a
#: refusal, an unreadable answer, or an unlisted sender writes nothing.
_OPS_CLOSURE_SEEN: OrderedDict[str, set[str]] = OrderedDict()
_MAX_OPS_CLOSURE_SEEN = 8


#: Proposal ids whose lapse or decline this session has already reported, so a
#: person who sends three messages in a row is told once. The broker is the
#: durable half (``establish_lapse_notified`` is a conditional UPDATE and only
#: one caller can win); this only saves the round trip.
_OUTCOMES_REPORTED: OrderedDict[str, set[str]] = OrderedDict()
_MAX_OUTCOMES = 8

#: THE CLAIM. One proposal, one outcome letter, held across every observer in
#: this process (ss-console#2546, live 2026-08-23T13:15Z).
#:
#: WHAT THE BROKER'S MARK CANNOT DO. ``establish_lapse_notified`` is a
#: conditional UPDATE and it is the durable, cross-restart lock -- but it is
#: written AFTER the send returns sent, deliberately, because a mark written
#: first trades a duplicate note for a silence and silence is the failure this
#: whole issue exists to end. That ordering leaves exactly one window open: two
#: observers can both read an unreported row and both reach the transport before
#: either has written the mark. On the pilot that window was 38 MILLISECONDS
#: wide and a requester was told twice that SMD had answered her request, the
#: second attempt hitting AgentMail's rate limiter (429).
#:
#: SO THE CLAIM IS TAKEN BEFORE THE SEND, and it is the only thing in this
#: process that observers agree on: whoever claims a proposal id is the one that
#: may reach the transport for it, and everybody else returns without sending.
#: Not a widening of the broker's authority and not a replacement for it -- the
#: mark still decides across restarts and across processes; this decides between
#: two threads inside one.
#:
#: RELEASED ONLY WHEN THE SEND DID NOT GO, so a refused gate or an unreachable
#: transport comes back on the next sweep. Retained when it went, because the
#: row is then marked and there is nothing left to retry.
#:
#: EVERY OUTCOME KIND: each letter has two observers (the sweeper and the
#: requester's own next turn), so the register is keyed on the proposal alone and
#: every letter, for an act or an operations row, passes through it. A proposal has at most
#: one outcome, so the id alone is the right key: there is no second letter this
#: could wrongly suppress.
_OUTCOME_CLAIM_LOCK = threading.Lock()
_OUTCOME_CLAIMED: OrderedDict[str, None] = OrderedDict()
_MAX_OUTCOME_CLAIMED = 64

#: Read immediately before a claim phrase: it is then a promise, a condition or
#: a denial, not an assertion that the thing is finished.
_EFFECT_HEDGES = (
    "will",
    "going to",
    "once",
    "when",
    "as soon as",
    "should",
    "expect",
    "shortly",
    "not yet",
    "yet to be",
    "could not",
    "couldn't",
    "cannot",
    "can't",
    "was not",
    "wasn't",
    "were not",
    "is not",
    "isn't",
    "has not",
    "hasn't",
    "have not",
    "haven't",
    "before it",
    "until",
    "unable to",
    "failed to",
)

#: How far back to look for a hedge. One short clause -- long enough for
#: "will be in effect" and "could not be committed", short enough that a
#: "will" belonging to another verb in the same sentence does not launder
#: the claim.
_HEDGE_WINDOW = 24

#: Phrases that assert an operations request is FINISHED, narrow on purpose: each is a
#: completed-state claim about the request itself, not a word that happens to
#: appear near one. Bare "done" is deliberately absent -- it is the answer SMD
#: writes and the word the seat quotes back, and a gate that read every "done"
#: as a closure claim would block the one turn that is entitled to say it.
_OPS_CLOSURE_CLAIMS = (
    "closed",
    "complete",
    "resolved",
    "recorded",
    "noted as done",
    "marked done",
    "marked as done",
    "is done",
    "now done",
    "taken care of",
    "all set",
    "in effect",
    "in force",
)

#: Read immediately before a closure phrase. :data:`_EFFECT_HEDGES` plus the
#: bare negations, because the honest sentences this seat ASKS FOR are negative
#: ones: "nothing was recorded", "no answer was recorded", "this seat could not
#: record the answer". A gate that blocked those would leave the model with
#: nothing true left to say, which is the failure one door down from the one it
#: is closing.
_OPS_CLOSURE_HEDGES = _EFFECT_HEDGES + (
    "nothing",
    "not ",
    "never",
    "no answer",
    "neither",
    "without",
)

_STAGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "staging_id": {
            "type": ["string", "null"],
            "description": (
                "The staging set to add this document to. Omit (or null) on the "
                "first document — the broker opens a new set and returns its id; "
                "pass that id for every further document of the same establishment."
            ),
        },
        "name": {
            "type": "string",
            "description": (
                "The document's name as the firm knows it (e.g. the file name). "
                "It labels the document in gate results and demotion reports, so "
                "use the real name, not a paraphrase."
            ),
        },
        "text": {
            "type": ["string", "null"],
            "description": (
                "Leave this out for a document you read through a connector — "
                "the seat stages exactly the bytes the connector returned, so "
                "there is nothing for you to copy. Only supply text for a "
                "source the seat cannot read for you, and then supply it "
                "whole: unsummarized, untrimmed, uncleaned."
            ),
        },
        "source": {
            "type": "object",
            "description": "Where this document was read from, for provenance.",
            "properties": {
                "connector": {
                    "type": "string",
                    "description": "The connector it was read through (e.g. 'smokeball').",
                },
                "document_id": {
                    "type": "string",
                    "description": "The source system's id for the document.",
                },
                "matter_id": {
                    "type": ["string", "null"],
                    "description": (
                        "The matter/case id it belongs to. Required for a "
                        "connector document — it is half of how the seat finds "
                        "the read you already did."
                    ),
                },
            },
            "required": ["connector", "document_id"],
        },
    },
    "required": ["name", "source"],
    "additionalProperties": False,
}

_SUBMIT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "scope": {
            "type": ["string", "null"],
            "enum": ["firm", "person", None],
            "description": (
                "'firm' (the default) establishes firm-level voice/shape from a "
                "staged document set — Operator admins only. 'person' records the "
                "SPEAKER's own personal preferences for their own work — no "
                "staging, no corpus; only the person themselves may do it."
            ),
        },
        "append": {
            "type": ["boolean", "null"],
            "description": (
                "Scope 'person' only. True adds this preference to what they "
                "already told you; false (the default) replaces it. 'Also do X' "
                "is an addition; 'from now on do X instead' is a replacement."
            ),
        },
        "person": {
            "type": ["string", "null"],
            "description": (
                "Required for scope 'person': the email "
                "address of the person whose preferences these are. It MUST be "
                "exactly the address of the person speaking to you, and the gate "
                "refuses any other value."
            ),
        },
        "staging_id": {
            "type": ["string", "null"],
            "description": (
                "The staging set holding the documents this run works from. "
                "Required for firm-scope runs; omit for scope 'person'."
            ),
        },
        "phase": {
            "type": "string",
            "enum": ["analyze", "install"],
            "description": (
                "'analyze' runs the profiler over the staged documents and "
                "returns the profile card plus the fixed strings you MAY use "
                "verbatim — draft the spec against that card. 'install' submits "
                "your drafted spec for the compiler gates and, on pass, installs "
                "it as the class's property, effective immediately."
            ),
        },
        "output_class": {
            "type": "string",
            "enum": sorted(OUTPUT_CLASSES),
            "description": (
                "The output class the spec belongs to, as the seat's slug. "
                "Required for phase 'install'. " + _CLASS_CHOICE_MAP
            ),
        },
        "property": {
            "type": "string",
            "enum": list(SPEC_PROPERTIES),
            "description": (
                "'voice' when establishing how outputs of this class SOUND; "
                "'format' when establishing their SHAPE. Required for 'install'."
            ),
        },
        "spec_body": {
            "type": "string",
            "description": (
                "The spec you drafted, as prose for the drafting model. Carries "
                "NO client text beyond the approved fixed strings and NO digits "
                "outside {{profile.*}} tokens — the gates refuse both. Required "
                "for 'install'."
            ),
        },
        "assertions": {
            "type": ["object", "null"],
            "description": (
                "Machine-checkable shape rules, installed beside the body for "
                "the runtime format checker. Put selftest-checkable rules under "
                "'rules' ([{id, kind, tier, ...}]); with zero rules the selftest "
                "is recorded NOT RUN, never passed."
            ),
        },
        "corpus_manifest": {
            "type": ["array", "null"],
            "description": (
                "Exactly the staged documents this spec was derived from: "
                "[{doc_id, sha256}] as returned by staging. Binds the spec to "
                "the corpus the gates check it against. Required for 'install'."
            ),
            "items": {
                "type": "object",
                "properties": {
                    "doc_id": {"type": "string"},
                    "sha256": {"type": "string"},
                },
                "required": ["doc_id", "sha256"],
            },
        },
        "instructed_by": {
            "type": ["string", "null"],
            "description": (
                "Who instructed this establishment, as best you know. Provenance "
                "for the audit trail, never authorization."
            ),
        },
        "source_ref": {
            "type": ["string", "null"],
            "description": (
                "Where the instruction was given (message id, thread). When an "
                "admin asks you to APPLY a captured correction, cite that "
                "correction here — promotion is this same submit, with the "
                "correction as provenance."
            ),
        },
    },
    "required": ["phase"],
    "additionalProperties": False,
}

_STATUS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "run_id": {
            "type": "string",
            "description": "The run to check, as returned by establish_submit.",
        },
    },
    "required": ["run_id"],
    "additionalProperties": False,
}

_STAGE_DESCRIPTION = (
    "Stage one firm document for an establishment run, when one of the firm's "
    "Operator admins has instructed you to establish or update the firm's voice "
    "or an output shape from named content. Read each named document to the end "
    "with the connector, then stage it by naming its source — the seat supplies "
    "the text. Then call establish_submit. Only works on an admin's instruction."
)

_SUBMIT_DESCRIPTION = (
    "Run an establishment phase over a staged document set: 'analyze' to get the "
    "profile you draft the spec against, 'install' to submit your drafted spec "
    "through the compiler gates and install it on pass. Returns a run_id to poll "
    "with establish_status. The result names any auto-demoted rules and the "
    "documents that violated them; relay those plainly in your reply. A sentence "
    f"someone wrote about how documents should read is not this: use {TOOL_PROPOSE}."
)

_STATUS_DESCRIPTION = (
    "Check an establishment run. Returns the run's result once: gate verdicts, "
    "demotions, and whether the spec is installed or still converging. Poll "
    "after establish_submit; report the outcome honestly, including rejections."
)

#: One line, appended to ADMIN turns only — the same condition the gate itself
#: requires, so the nudge never advertises what ``on_pre_tool_call`` refuses.
#: (The PERSON nudge below rides every attributed turn, because the person
#: predicate is one any attributed sender can satisfy for themselves —
#: overlay #170 is why nudges exist at all.)
#: Advertised on ADMIN turns only, because staging is admin-gated and a nudge
#: must never name a tool ``on_pre_tool_call`` would refuse (overlay#170).
_ADMIN_DOCUMENTS_LINE = (
    "This person is one of the firm's Operator admins. If they point you at "
    "named documents and ask you to establish or update the firm's voice or an "
    f"output's shape from them, read the documents, stage them with {TOOL_STAGE}, "
    f"and run {TOOL_SUBMIT}; your reply must name any demoted rules."
)

_REFUSAL_MESSAGE = (
    "Refused: only the firm's Operator admins can establish firm-level "
    "voice/shape from documents (scope.admins, ss ADR 0085 §2). If what this "
    f"person described is one standing rule about how documents read, use "
    f"{TOOL_PROPOSE} instead: anyone on the firm's staff can state one, and it "
    "applies at once."
)

_PERSON_MISMATCH_MESSAGE = (
    "Refused: personal preferences belong to the person themselves (ss ADR "
    "0085 §6). A person-scoped establishment must name exactly the address of "
    "the person speaking — you may not record preferences for anyone else, and "
    "being an Operator admin does not change that. If they described how a "
    "FIRM output should look or sound, that is firm-level establishment "
    f"(admins), or one standing rule, which {TOOL_PROPOSE} records for anyone."
)

_SUBMIT_RULE_MESSAGE = (
    f"Refused: a standing rule is not committed with {TOOL_SUBMIT}. {TOOL_PROPOSE} "
    "records it in the same call and returns the one sentence your reply carries."
)

# ---------------------------------------------------------------------------
# Held acts and output classes (ss-console#2529, operator-own-matter)
# ---------------------------------------------------------------------------

_UNKNOWN_CLASS_MESSAGE = (
    "Refused: '{output_class}' is not one of this Operator's output classes, so "
    "a spec attached to it would bind to nothing at all while looking installed. "
    "The classes are: {catalogue}. Pick the one that matches the kind of output "
    "the person actually described and submit it again. Do not invent a class "
    "from the words they used -- 'letter', 'demand letter' and 'email' are kinds "
    "of document, not classes, and the class is decided by WHO READS IT."
)

#: The content half of the recipient-lock pattern (critique point 1). Same
#: argument, one level in: the possession lock guarantees a code reaches only
#: the rostered address, and this guarantees the sentence a person is asked to
#: answer is the sentence in the broker's row. Both properties have to hold
#: mechanically, because both are properties the model would otherwise be
#: trusted to preserve while paraphrasing.
_READBACK_MISSING_MESSAGE = (
    "Refused: there is something for this person to answer, and the message you "
    "are about to send does not contain the block the seat returned. They can only "
    "agree to the sentence they are shown, so that block goes out word for "
    "word, in your reply, unedited:\n\n{readback}\n\n"
    "Put it in the body and send again. Add whatever else you want around it."
)

_OPERATIONS_NUDGE = (
    "If what they are asking for is WHEN something runs, WHICH channel it "
    "arrives on, what you remember, how much you may do on your own, or "
    "turning a routine on or off, that is not a rule about how work reads and "
    f"you cannot change it. Call {TOOL_OPERATIONS} with a one-sentence summary "
    "of what they asked for, and say what it tells you to say. Never promise "
    "that a routine will start, stop, or change, and never describe what the "
    "routine would do once it exists. SMD answers the request in their own "
    "time, and this seat tells the person the answer when it comes -- so you do "
    "not need to promise them anything, and you must not."
)

_OPERATIONS_FUTURE_MESSAGE = (
    "Withheld: this reply DESCRIBES a routine that does not exist yet. Nothing "
    "has been decided or built, so a sentence about what the person will get is a "
    "promise the firm has no reason to believe. About the request, say only "
    f'"{ops_request.LOOK_INTO}" as its own paragraph. Do not describe the '
    "routine, when it starts, or what it will contain, or name who decides it."
)

#: What SMD is asked when their reply named a request and this seat could not tell
#: whether the change was made. A FIXED template on the sweeper's path, not prose the model composes:
#: it is a message this seat sends to SMD under its own name about the firm's
#: request, and the model has no part in it.
_OPS_ASK_UNPARSED_SUBJECT = "Has this change been made? [ops {proposal_id}]"

_OPS_ASK_UNPARSED_BODY = """Your reply came back but this seat could not read it
as an answer, so the request is still open and {requester} has not been told
anything:

{readback}

Has this change been made, or are you not making it? If you are not, why not? What
you say about it is quoted to them.

You are asked once by email. The request stays open, and on the hourly triage,
until it is answered.
"""

_OPS_RECORDED_NOTE = (
    "SMD's answer to [ops {proposal_id}] has ALREADY been recorded by this seat "
    "({outcome}), and {requester} will be told automatically. Reply with one "
    "short line acknowledging that the answer was received and nothing else. Do "
    "not repeat their answer back to them, do not offer to tell {requester} "
    "yourself, and do not call a send tool for that purpose."
)

_OPS_NOT_RECORDED_NOTE = (
    "SMD answered [ops {proposal_id}], but this seat COULD NOT record the "
    "answer: {reason}. Say exactly that in one line, and ask them to write to "
    "the person who asked directly. Do not say the answer was recorded."
)

_OPS_ALREADY_ANSWERED_NOTE = (
    "[ops {proposal_id}] has already ended, so this reply changed nothing and "
    "the person who asked has already been told, or is about to be. Acknowledge "
    "in one line and do nothing else."
)

_OPS_ASKED_NOTE = (
    "SMD's reply named [ops {proposal_id}] but did not say whether the "
    "change was made, so nothing was recorded and the person who asked has been "
    "told nothing. This seat has ALREADY emailed SMD to ask. Say that in "
    "one line and do not call a send tool: the message is already gone."
)

_OPS_ASK_NOT_SENT_NOTE = (
    "SMD's reply named [ops {proposal_id}] but did not say whether the change was "
    "made, so nothing was recorded. This seat could not ask them: "
    "{reason}. Say exactly that in one line."
)

_OPS_UNLISTED_ANSWERER_NOTE = (
    "This message carries the tag [ops {proposal_id}] and is not from SMD (the "
    "addresses the firm's configuration names), so NOTHING was recorded. Reply "
    f'with exactly "{ops_request.LOOK_INTO}" as its own paragraph and answer the '
    "rest of their email as usual. Do NOT name SMD or anyone else as who answers "
    "it, do not give an address, do NOT say the request is closed, done or in "
    "effect, and say nothing about any document's or job's status: none was read."
)

_OPS_CLOSURE_UNPROVEN_MESSAGE = (
    "Refused: this reply says operations request {proposal_id} is finished, and "
    "this seat has not seen it end. Nothing was recorded on this turn and the "
    "row is still open, so the sentence would tell the reader a thing that did "
    "not happen.\n\n"
    "An operations request ends only when SMD -- one of the addresses the firm's "
    "configuration names on scope.ops_reply_from -- answers it. Send the reply "
    f'again with "{ops_request.LOOK_INTO}" as its own paragraph about the '
    "request, and do not name who answers it."
)

_OPS_ALREADY_ASKED_NOTE = (
    "SMD's reply named [ops {proposal_id}] but did not say whether the change was "
    "made, and they have already been asked once. Nothing was recorded "
    "and nothing further was sent. Say that in one line."
)

_OPERATIONS_NO_SENDER = (
    "Refused: an operations request is recorded against the person who made it, "
    "and this turn has no verified sender. Ask them to email the request in."
)

_OPERATIONS_NO_SUMMARY = (
    "Refused: summary is required, and it is what SMD reads first. One "
    "sentence saying what the person asked for."
)

#: A first-person promise about future behaviour. Each is a completed or
#: committed claim ("I will start", "I have scheduled") rather than a word about
#: schedules, because a reply that merely MENTIONS a routine is fine and common.
_ROUTINE_PROMISE_VERBS = (
    r"\bi (?:will|shall) (?:start|begin|send|run|schedule|set up|turn|stop|switch)\b",
    r"\bi'?ll (?:start|begin|send|run|schedule|set up|turn|stop|switch)\b",
    r"\bi(?:'ve| have) (?:scheduled|set up|turned|started|stopped|switched)\b",
    r"\bfrom now on,? i(?:'ll| will)\b",
    r"\bi(?:'m| am) now (?:sending|running|scheduling)\b",
)

#: The other half of the conjunction. A promise only trips the gate when it is a
#: promise about a ROUTINE; "I will send you the draft" is ordinary work.
_ROUTINE_OBJECTS = (
    r"\bdigest\b",
    r"\broutine\b",
    r"\bschedule[ds]?\b",
    r"\brecurring\b",
    r"\bdaily\b",
    r"\bweekly\b",
    r"\bevery (?:day|morning|monday|tuesday|wednesday|thursday|friday|week|month)\b",
    r"\beach (?:day|morning|week|month)\b",
    r"\bautonom(?:y|ous)\b",
)

#: The other half of the widened gate (ss-console#2546, critique item 3). Not a
#: PROMISE but a DESCRIPTION: "once it is live, the digest will arrive every
#: Monday" promises nothing in the first person and is still a sentence about a
#: routine that does not exist, sent on the one turn where the person has just
#: been told SMD might build it. These fire only in a session that has actually
#: passed a request on, because outside it "the Monday digest will include the
#: three new matters" is a true statement about a routine that already runs.
_ROUTINE_FUTURE_MARKERS = (
    r"\b(?:will|would|is going to|are going to)\b",
    r"\w'(?:ll|d)\b",
    r"\b(?:once|when|after) (?:it|this|that|the \w+)(?:'s| is| goes| gets)\s+"
    r"(?:live|set up|in place|running|enabled|configured|done)\b",
)

#: The gap the live reply walked through (ss-console#2546, verify
#: vfy_01M0R3Y7F00M639BF8E0N7DFG7). "When it's set up, you'll start seeing it
#: automatically." names the routine only by PRONOUN, so the conjunction above
#: can never close on it: there is no routine noun in the sentence for the
#: future marker to pair with. The contraction "it's" missed the
#: "(it|this|that) (is|goes|gets)" alternation on top of that, which is why the
#: markers above now carry the contracted forms as well.
#:
#: These fire ALONE -- no routine object required -- and only inside a pass-on
#: session. That scoping is the whole licence for dropping the conjunction: on
#: the one turn where the person has just been told SMD decides, "you'll start
#: seeing it" has exactly one referent, the thing they asked for and were told
#: they would not be promised. Outside that session this is never consulted, so
#: "You'll receive the summary we discussed" goes out untouched on every other
#: turn of the seat's life.
_ROUTINE_PRONOUN_FUTURE = (
    r"\b(?:once|when|after) (?:it|this|that)(?:'s| is| goes| gets)\s+"
    r"(?:live|set up|in place|running|enabled|configured|done)\b",
    r"\byou(?:'ll| will)\s+(?:get|receive|see|start)\b",
    r"\bit(?:'ll| will)\s+(?:arrive|come|run|start|send|show)\b",
)

#: Mail clients autocorrect the ASCII apostrophe to a typographic one, and every
#: contraction in the patterns above is written with the ASCII form. Folding is
#: cheaper than doubling each alternation, and a gate that reads a curly-quoted
#: contraction as unrelated to the ASCII one is one Outlook setting from open.
_APOSTROPHE_FOLD = str.maketrans({"‘": "'", "’": "'", "ʼ": "'"})


def _flatten(text: str) -> str:
    """Lowercased, whitespace-collapsed, apostrophes folded to ASCII."""
    return re.sub(r"\s+", " ", text.lower().translate(_APOSTROPHE_FOLD))


#: Sentence boundaries, for the "same sentence" half of the conjunction. Coarse
#: on purpose: a false JOIN (two sentences read as one) can only make the gate
#: fire more often, and a withheld reply costs one retry while a promised routine
#: costs the firm's belief in everything else the seat says.
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")

_OPERATIONS_PROMISE_MESSAGE = (
    "Withheld: this reply promises that a routine will start, stop, or change, "
    "and nothing has been passed to SMD on this turn. Routines, schedules, "
    "channels, memory, autonomy and on/off are SMD changes (ADR 0085). Call "
    f"{TOOL_OPERATIONS} with what they asked for, then say what it tells you to "
    "say. If you did not mean to promise a routine change, take the promise out "
    "and send the reply again."
)

_DECLINED_NOTE = (
    "The person did NOT agree to the action you asked about. Do not do it. Say "
    "plainly that nothing was done, and if they described something different, put "
    "that to them instead.\n{acts}"
)

#: A yes that carried no tag when exactly ONE act is open (ss-console 2026-10-29,
#: matter 203508: a firm administrator who wrote "Yes place it." was asked to
#: retype a tag). Binding stays by tag, so this turn does nothing. What the reply
#: does is put the one act to them again, in the broker's own words with its tag,
#: so a plain answer in that thread carries the tag and releases it.
_ASK_SINGLE_NOTE = (
    "The person answered in the affirmative, and exactly one thing is waiting for "
    "their go-ahead. Their reply did not say what it was about, so nothing will be "
    "done on this turn. Open your reply with this block, before any other detail, "
    "word for word, unedited:\n\n{readback}\n\n"
    "and ask plainly whether you should go ahead with it. Never tell them which "
    "words to answer with."
)

#: More than one act is open and nothing says which they mean. The model may pick
#: which ONE is put to them again; only a yes to that one releases anything.
_ASK_WHICH_NOTE = (
    "More than one thing is waiting for this person's go-ahead, and nothing was "
    "done on this turn:\n{acts}\n"
    "If their email says in plain words which one they mean, open your reply with "
    "that one line from the list, word for word, and ask whether you should go "
    "ahead with it. Otherwise ask which one they mean, describing each in a "
    "sentence. Never tell them which words to answer with."
)

#: Its line in that list when one of the things waiting is a withheld send.
_WITHHELD_SEND_LINE = (
    "a message withheld for approval, which is approved on the owner's own channel "
    "and never by email"
)

_ASK_NOTES: dict[str, str] = {
    "unnameable": (
        "The person answered in the affirmative, but the only thing this seat "
        "is holding is a message withheld for approval, and that is approved on "
        "the owner's own channel rather than by email. Nothing was released. "
        "Say what is waiting and leave it waiting."
    ),
    "needs_affirmative": (
        "This email is about an action waiting for a go-ahead, and the person did "
        "not agree to it in their own words. Do not do it. Ask plainly whether to "
        "go ahead, describing it in a sentence.\n{acts}"
    ),
    "unknown_tag": (
        "The person answered about an action ({candidates}) that this seat is no "
        "longer holding: it lapsed, or it was already done. Do not do anything. Say "
        "so, and offer to put it to them again."
    ),
    "qualified": (
        "The person answered with a change or a condition rather than a plain yes. "
        "That is not agreement to the action as stated, and it is not a refusal "
        "either. Do not do it. Put the action to them again as they now mean it, "
        "and ask plainly whether to go ahead.\n{acts}"
    ),
}

_ACT_CONFIRMED_NOTE = (
    "The administrator confirmed [act {proposal_id}]. Call {tool} now with "
    "exactly: {payload}. Do not change any value, do not add one, and do not "
    "call anything else first. Then report the read-back fields the tool "
    "returns, naming what the firm's system of record now holds. If it refuses, "
    "say what it refused and stop."
)

_ACT_NOT_ADMIN_NOTE = (
    "The person agreed to [act {proposal_id}], but only an Operator "
    "administrator can tell this seat to act on the firm's system of record, and "
    "they are not one. Nothing was recorded and nothing will be done. Say so "
    "plainly, name who can ({admins}), and do not call the tool."
)

_ACT_NOT_OPEN_NOTE = (
    "The person agreed to [act {proposal_id}], but this seat is no longer "
    "holding that as something to do, so nothing will be done. Say so, and "
    "offer to put the same thing to them again."
)

# ---------------------------------------------------------------------------
# Staging refusals (ss#2247) — see the reference-staging block in the docstring
#
# Every one names the cause, names the remedy, and FORECLOSES AN EDIT. That last
# property is the load-bearing one: a staging refusal is terminal by the skills'
# own doctrine, and overlay#236 is the record of what happens when a refusal
# reads as an invitation to repair — the identifier gate refused documents
# carrying dollar figures, so the agent deleted the wage rates and billing
# totals until the letter staged. A refusal that does not close the edit door
# teaches the model to walk through it.
# ---------------------------------------------------------------------------

_TEXT_NOT_ACCEPTED = (
    "Refused: this document was read through the {connector} connector, so the "
    "seat stages the exact bytes the connector returned — you do not supply "
    "them. Retyping a document you read is where the bytes drift, and a "
    "specification derived from drifted bytes describes writing the firm never "
    "did. Call this again with `text` omitted and `source` naming the same "
    "document."
)

_MATTER_REQUIRED = (
    "Refused: staging a {connector} document by reference needs "
    "`source.matter_id` as well as `source.document_id` — that pair is how the "
    "seat finds the text you read. Supply the matter id from the read you "
    "already did; do not guess it."
)

_NO_CAPTURE = (
    "Refused: the seat holds no read of {connector} document {document_id} on "
    "matter {matter_id}. Read it with the connector's document read, paged to "
    "the end, and stage it again in the same working period. A read from an "
    "earlier session, or one older than 30 minutes, is not held."
)

_INCOMPLETE = (
    "Refused: the seat holds only part of {connector} document {document_id} — "
    "{covered} of {total} characters. Not read: {ranges}. Call the document "
    "read again at each missing offset until `truncated` is false, then stage "
    "it. Do not stage the part you have: a specification derived from the "
    "first page of every letter is a specification about salutations."
)

_CHANGED = (
    "Refused: {connector} document {document_id} changed while you were "
    "reading it — the pages you read do not describe the same document. Read "
    "it again from offset 0, to the end, and stage that."
)

_OVERSIZE = (
    "Refused: {connector} document {document_id} is larger than the seat can "
    "stage. Drop it from the corpus and name it and this refusal in your "
    "report. Do not trim, summarize, or split it — a shortened document is "
    "writing the firm never produced, and the record would show a document "
    "staged rather than a document refused."
)

_EMPTY = (
    "Refused: the {connector} connector returned no text for document "
    "{document_id} — it may be an image-only scan or an unsupported type. "
    "There is no re-read that fixes this. Drop it from the corpus and name it "
    "and this refusal in your report."
)

_TEXT_REQUIRED = (
    "Refused: `text` is required for a source the seat cannot read for you. "
    "Supply the document's full extracted text, unedited."
)

# ---------------------------------------------------------------------------
# Mailbox-possession ceremony (ss ADR 0085 §5, ss#2164) — see module docstring
# ---------------------------------------------------------------------------

#: Mirrors ``shared.msgraph_poller._EMAIL_CAPABILITY`` — the connectors key the
#: seat's mail rides on.
_EMAIL_CAPABILITY = "Email"

#: Custodies exempt from the ceremony because the client tenant authenticates
#: the sender before the Operator reads the message (ADR 0085 §5). Mirrors
#: ``shared.msgraph_poller.SOURCE`` — the single runtime-wired tenant-mail
#: adapter name. Future adapters join this set only after their
#: inbound-authentication posture is probed and recorded.
_TENANT_AUTH_ADAPTERS: frozenset[str] = frozenset({"msgraph"})

#: Generic draft-authoring capability names, added to the recipient lock beside
#: the live ``mcp_*`` names in ``DRAFT_RECORD_TOOLS`` — a draft can carry the
#: challenge code into a later ``send_draft`` whose args no longer show it.
_EXTRA_DRAFT_TOOLS: frozenset[str] = frozenset({"email_create_draft", "email_update_draft"})

_CONFIG_UNREADABLE_MESSAGE = (
    "Refused: the customer config could not be read, so the mail-custody trust "
    "boundary for this establishment cannot be determined (fail closed). Tell "
    "the admin the change is on hold until the seat's configuration is "
    "repaired, and raise it through the seat's escalation path."
)

_CHALLENGE_ISSUED_MESSAGE = (
    "Withheld: this seat's mail runs on AgentMail custody, where an inbound "
    "From header is not authenticated proof of identity (ss ADR 0085 §5; the "
    "ss#2164 probe found no per-message SPF/DKIM/DMARC verdict to require). "
    "Before this admin's first firm-level establishment, their mailbox must be "
    "confirmed once. Do this now, in this turn: send a FRESH email (never a "
    "reply, never a Reply-To) to exactly {admin}, the address authored on the "
    "firm's admin list, telling them a firm-level change was requested in "
    "their name and asking them to reply keeping this confirmation code in "
    "the reply: {nonce} . Then tell the requester the confirmation email has "
    "been sent and the change proceeds once it is answered. The code must "
    "never go to any other address or channel. This happens once per admin; "
    "after their reply, establishment proceeds immediately."
)

_CHALLENGE_PENDING_MESSAGE = (
    "Withheld: a mailbox-possession confirmation for {admin} is already "
    "outstanding and must be answered before firm-level establishment "
    "proceeds. If and only if the confirmation email has not yet been sent, "
    "send it now to exactly {admin} with the confirmation code {nonce} ; "
    "never send a duplicate, and never send the code to any other address. "
    "Tell the requester the change is waiting on that reply."
)

_NONCE_CONTAINMENT_MESSAGE = (
    "Blocked: this call carries a live mailbox-possession confirmation code, "
    "which may only ever be emailed directly to {admin} (the authored admin "
    "address). It cannot ride a reply, a forward, or a send to any other "
    "recipient. Compose a fresh send to exactly that address, or leave the "
    "code out."
)

_POSSESSION_CONFIRMED_NOTE = (
    "This message contained the mailbox-possession confirmation code for "
    "{sender}: their mailbox is now confirmed and firm-level establishment is "
    "unlocked for them (a one-time ceremony; it re-arms only if the admin "
    "list changes for their entry). Acknowledge the confirmation in your "
    "reply, and if they asked for an establishment earlier, proceed with it "
    "now."
)

_PERSON_CHALLENGE_ISSUED_MESSAGE = (
    "Withheld: this seat's mail runs on AgentMail custody, where an inbound "
    "From header is not authenticated proof of identity (ss ADR 0085 §5/§6). "
    "Before this person's first personal-preference change, their mailbox must "
    "be confirmed once. Do this now, in this turn: send a FRESH email (never a "
    "reply, never a Reply-To) to exactly {person}, telling them a change to "
    "their personal preferences was requested in their name and asking them to "
    "reply keeping this confirmation code in the reply: {nonce} . Then tell "
    "the requester the confirmation email has been sent and their preferences "
    "apply once it is answered. The code must never go to any other address "
    "or channel. This happens once per person; after their reply, it proceeds "
    "immediately."
)

_PERSON_CHALLENGE_PENDING_MESSAGE = (
    "Withheld: a mailbox-possession confirmation for {person} is already "
    "outstanding and must be answered before their personal preferences can "
    "change. If and only if the confirmation email has not yet been sent, "
    "send it now to exactly {person} with the confirmation code {nonce} ; "
    "never send a duplicate, and never send the code to any other address. "
    "Tell the requester the change is waiting on that reply."
)

# The PERSON twin of _POSSESSION_CONFIRMED_NOTE, and it must not read like it.
# The person ceremony confirms one mailbox so that ONE PERSON'S OWN preferences
# can be recorded; it confers nothing over the firm. Telling a rostered
# non-admin that firm-level establishment is now open to them (live, 2026-08-21)
# promises an authority the ceremony does not grant and the roster does not
# hold, and the person then asks for firm changes that are refused.
_PERSON_POSSESSION_CONFIRMED_NOTE = (
    "This message contained the mailbox-possession confirmation code for "
    "{sender}: their mailbox is now confirmed, so their personal preferences "
    "can be recorded for them from here on (a one-time ceremony; it re-arms "
    "only if they leave the roster). This is about their own preferences and "
    "nothing else: it grants them no authority over the firm's rules. "
    "Acknowledge the confirmation in your reply, and if they stated "
    "preferences earlier, record them now."
)


def _broker_request(payload: dict[str, Any]) -> dict[str, Any]:
    """One request/response over the broker's unix socket, verdict verbatim.

    Deliberately NOT ``shared.workspace_broker.request``: that helper raises on
    ``ok != True``, and a broker refusal here (ceiling, unknown staging set,
    expired TTL) must reach the model as the structured reply it is, so the
    agent can re-stage or tell the admin what was refused rather than swallowing
    the refusal into an exception string. Same posture as hermes-smd-corrections.
    """
    socket_path = os.environ.get(_SOCKET_ENV, "")
    if not socket_path:
        raise RuntimeError(f"{_SOCKET_ENV} is unset; cannot reach the broker")
    # UTF-8 on the wire deliberately (ss#2247): broker_socket.encode sends an
    # accented letter or curly quote as its two or three UTF-8 bytes, not a
    # six-byte escape, and the frame ceiling is the real per-document limit.
    # test_request_is_serialized_without_ascii_escaping pins it. This client has
    # always raised on a string with no UTF-8 form, and still does.
    raw = broker_socket.request(
        socket_path, payload, timeout=_TIMEOUT_SECONDS, lone_surrogates="raise"
    )
    return json.loads(raw.decode("utf-8"))


def _source_of(args: Any) -> dict[str, Any]:
    source = args.get("source") if isinstance(args, dict) else None
    return source if isinstance(source, dict) else {}


def _render_ranges(missing: tuple[tuple[int, int], ...]) -> str:
    """``"12000-19003, 40000-41200"`` — each half directly usable as an offset."""
    return ", ".join(f"{start}-{end}" for start, end in missing) or "unknown"


def _plan_reference_stage(session_id: str, args: dict[str, Any]) -> str | tuple[str, str] | None:
    """Resolve a staged document to the bytes the connector actually returned.

    Returns ``None`` when this source is not a captured connector (the caller
    keeps the model-supplied text path), a refusal MESSAGE when the reference
    cannot be honoured, or ``(text, name)`` on success.

    The name is the connector-reported one, preferred over the model's. Same
    argument as the text: the name is a fact about the document and the seat
    holds the true one, while a paraphrase makes a demotion report point at a
    document the admin cannot find. This is the one place the design bends
    "refuse, never sanitize" — refusing over a filename the model rendered with
    a different dash would fail whole runs for nothing.
    """
    source = _source_of(args)
    connector = str(source.get("connector") or "").strip().lower()
    if connector not in _CAPTURED_CONNECTORS:
        return None
    document_id = str(source.get("document_id") or "").strip()
    matter_id = str(source.get("matter_id") or "").strip()

    # Unconditional, NOT "refused when a capture exists". A conditional refusal
    # is bypassable by anything that clears the capture — a gateway restart, an
    # eviction, a TTL expiry — and the model's natural recovery from "no
    # capture" would be to supply the text it just failed to stage. A control
    # must not be conditional on the state it protects.
    if args.get("text") is not None:
        return _TEXT_NOT_ACCEPTED.format(connector=connector)
    if not matter_id:
        return _MATTER_REQUIRED.format(connector=connector)

    result = read_capture.assemble(connector, matter_id, document_id, session_id=session_id)
    if result.ok:
        return result.text, (result.name or str(args.get("name") or ""))

    fields = {"connector": connector, "document_id": document_id, "matter_id": matter_id}
    if result.reason == read_capture.REASON_OVERSIZE:
        return _OVERSIZE.format(**fields)
    if result.reason == read_capture.REASON_EMPTY:
        return _EMPTY.format(**fields)
    if result.reason == read_capture.REASON_NO_CAPTURE:
        return _NO_CAPTURE.format(**fields)
    if result.reason in (read_capture.REASON_CHANGED, read_capture.REASON_CONFLICT):
        # Same cause and same remedy: the pages held do not describe one
        # document, so the only honest recovery is a fresh read from offset 0.
        return _CHANGED.format(**fields)
    return _INCOMPLETE.format(
        **fields,
        covered=result.covered_chars,
        total=result.total_chars,
        ranges=_render_ranges(result.missing),
    )


def _remember_plan(key: tuple[str, str, str], plan: tuple[str, str]) -> None:
    _STAGE_PLANS[key] = plan
    _STAGE_PLANS.move_to_end(key)
    while len(_STAGE_PLANS) > _MAX_STAGE_PLANS:
        _STAGE_PLANS.popitem(last=False)


def _stage(args: dict[str, Any], **kwargs: Any) -> str:
    """Stage one document. The broker computes the hash server-side (never
    trusted from the wire), safe-slugs the name, and enforces the ceilings;
    its verdict is returned unchanged.

    For a connector document the text is NOT taken from ``args`` (ss#2247) — it
    is the assembly of the reads the seat observed, prepared by
    :func:`on_pre_tool_call` and carried in ``_STAGE_PLANS``. When that hook did
    not run (a dispatch path that skips it), the assembly is redone here against
    the resolved session, so the reference path never silently degrades into the
    transcription path it replaced.
    """
    source = _source_of(args)
    connector = str(source.get("connector") or "").strip().lower()
    if connector in _CAPTURED_CONNECTORS:
        key = read_capture.make_key(connector, source.get("matter_id"), source.get("document_id"))
        plan = _STAGE_PLANS.pop(key, None)
        if plan is None:
            outcome = _plan_reference_stage(
                provenance.resolve_session(kwargs.get("session_id")), args
            )
            if not isinstance(outcome, tuple):
                return outcome if isinstance(outcome, str) else _TEXT_REQUIRED
            plan = outcome
        text, name = plan
    else:
        if not isinstance(args.get("text"), str):
            return _TEXT_REQUIRED
        text = args["text"]
        name = str(args.get("name") or "")

    payload = {
        "action": TOOL_STAGE,
        "staging_id": args.get("staging_id"),
        "name": name,
        "text": text,
        "source": args.get("source"),
    }
    # Frame pre-check. The broker's ceiling applies to the WHOLE serialized
    # request, so an over-ceiling document otherwise comes back as a bare
    # "request_too_large" that names no field — and a model told only that
    # something was too large will shrink the document. Measured exactly as
    # _broker_request will serialize it, +1 for the newline readline() counts.
    if len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) + 1 > _MAX_FRAME_BYTES:
        return _OVERSIZE.format(
            connector=connector or "the",
            document_id=str(source.get("document_id") or "").strip(),
        )
    response = _broker_request(payload)
    if isinstance(response, dict) and response.get("ok"):
        # Retention ends where the need does. It also means a duplicate stage of
        # the same document refuses rather than quietly staging it twice under
        # two broker doc ids.
        read_capture.forget(connector, source.get("matter_id"), source.get("document_id"))
    return json.dumps(response, ensure_ascii=False)


def _submit(args: dict[str, Any], **_: Any) -> str:
    """Submit an analyze/install run. The broker rebuilds the submission from
    this bounded field set; nothing else on the wire reaches the spool."""
    fields = (
        "scope",
        "person",
        "staging_id",
        "phase",
        "output_class",
        "property",
        "spec_body",
        "assertions",
        "corpus_manifest",
        "instructed_by",
        "source_ref",
        "append",
    )
    payload = {"action": TOOL_SUBMIT, **{name: args.get(name) for name in fields}}
    return json.dumps(_broker_request(payload), ensure_ascii=False)


def _propose(args: dict[str, Any], **kwargs: Any) -> str:
    """Record a standing rule in this turn (:mod:`shared.stated_rules`)."""
    return rules_by_hand.propose_tool(args, kwargs, _ADMIN_STASH, _broker_request)


def _status(args: dict[str, Any], **_: Any) -> str:
    """Read a run's result (root-authored metadata, corrections-style verbatim)."""
    run_id = str(args.get("run_id") or "")
    return json.dumps(
        _broker_request({"action": TOOL_STATUS, "run_id": run_id}), ensure_ascii=False
    )


def _customer_slug() -> str:
    """The seat's own label, for a message body. Never a gate."""
    try:
        from shared.secrets import get_secret

        return get_secret("SMD_CUSTOMER_SLUG")
    except Exception:  # noqa: BLE001 -- a slug is a label
        return ""


def _remember_readback(session_id: str, readback: str) -> None:
    """Record that this session owes the person a verbatim readback."""
    if not session_id or not readback:
        return
    owed = _READBACK_OWED.setdefault(session_id, [])
    if readback not in owed:
        owed.append(readback)
    _READBACK_OWED.move_to_end(session_id)
    while len(_READBACK_OWED) > _MAX_READBACKS:
        _READBACK_OWED.popitem(last=False)


def _origin_field(session_id: Any) -> dict[str, Any]:
    """``{"origin": <this turn's message anchor>}``, or ``{}`` (shared.send_anchor).

    A job wake's anchor is not an origin: a rule is stated in an email."""
    anchor = send_anchor.message_origin(
        session_id if isinstance(session_id, str) and session_id else None
    )
    return {"origin": anchor} if anchor else {}


def _rule_anchor(row: dict[str, Any]) -> dict[str, str] | None:
    """The anchor for an outcome letter: the row, which the broker
    resolves to the origin it recorded when the row was created."""
    proposal_id = str(row.get("proposal_id") or "")
    return {"kind": "rule", "proposal_id": proposal_id} if proposal_id else None


# ---------------------------------------------------------------------------
# How a held act or an operations request ended (ss-console#2546)
#
# Deterministic sends, all through the seat's own gate, none composed by the
# model. See shared/rule_dispatch.py for what each one says and why it is a
# template; this half is the plumbing: who to send to, when, and what to record
# afterwards.
# ---------------------------------------------------------------------------


def _is_ops_row(row: Any) -> bool:
    """Is this a request only SMD could answer? Read from the STORED kind.

    Never from the caller and never from the outcome word, because the two
    letters are about different authorities: an administrator of the FIRM releases
    an act, and SMD answers a routine change.
    """
    return (
        isinstance(row, dict) and str(row.get("kind") or "rule") == lapse_sweeper.OPS_REQUEST_KIND
    )


def _is_act_row(row: Any) -> bool:
    """Is this an act held for an administrator's go-ahead? Read from the STORED kind."""
    return isinstance(row, dict) and row.get("kind") == act_broker.KIND_TOOL_CALL


def _claim_outcome_send(proposal_id: str) -> bool:
    """Take the right to send THIS proposal's outcome letter. False if taken.

    The whole of the cross-thread guard, and it is three lines because that is
    all it can safely be: the test and the insert happen under one lock, so two
    observers arriving in the same instant cannot both come away believing they
    are the sender. Everything else about "exactly once" lives in the broker.
    """
    if not proposal_id:
        return False
    with _OUTCOME_CLAIM_LOCK:
        if proposal_id in _OUTCOME_CLAIMED:
            return False
        _OUTCOME_CLAIMED[proposal_id] = None
        _OUTCOME_CLAIMED.move_to_end(proposal_id)
        while len(_OUTCOME_CLAIMED) > _MAX_OUTCOME_CLAIMED:
            _OUTCOME_CLAIMED.popitem(last=False)
        return True


def _release_outcome_claim(proposal_id: str) -> None:
    """Give the right back, because the letter did not go.

    Called on a refused gate, an unreachable transport, and on any exception out
    of the dispatch. A claim that leaked on a failure would be a permanent
    silence for that proposal, which is worse than the duplicate it was added to
    prevent, so the release path is deliberately wider than the failure it names.
    """
    if not proposal_id:
        return
    with _OUTCOME_CLAIM_LOCK:
        _OUTCOME_CLAIMED.pop(proposal_id, None)


def _process_label() -> str:
    """Which of this seat's processes is speaking, for the broker's claim.

    Diagnostic, not load-bearing: the broker's UPDATE decides who sends, and it
    would decide the same thing if every process called itself "x". It is stored
    because the duplicate this fixes was only diagnosable once the two senders
    could be named -- `hermes -p operator gateway run` (pid 658) and
    `hermes-smd-webhook-gate` (pid 1115) -- and a claim that recorded nothing
    would leave the next such defect exactly as opaque.
    """
    try:
        name = os.path.basename(sys.argv[0] or "") or "unknown"
    except Exception:  # noqa: BLE001 -- a label is never worth an exception
        name = "unknown"
    return f"{name[:80]}:{os.getpid()}"


def _claim_outcome_send_across_processes(proposal_id: str) -> bool:
    """Take the right to send this letter FROM THE BROKER. False if refused.

    THE CONTROL, and the reason the in-process claim above is not it. This seat
    runs the plugin in two processes -- the gateway and its webhook-gate child --
    each with its own sweeper thread and therefore its own copy of
    :data:`_OUTCOME_CLAIMED`. On 2026-08-23 both read the row as unreported,
    which was TRUE (neither had sent yet), both sent, and only then did one of
    them mark it: the requester got the same letter 12 s apart
    (vfy_01M0QK1927KP54R7J13J2TH3WZ). The broker is the one process both share,
    so the claim that means anything lives there.

    FAIL CLOSED, and that word is doing real work in both directions:

    * A lost race (``ok`` true, ``claimed`` false) is the system working. The
      other observer is sending; this one returns False, sends nothing, and
      marks nothing.
    * An UNREACHABLE OR OLDER BROKER -- one that does not know this verb, which
      is every broker until ss-console#2564 merges and the seat is reprovisioned
      -- also returns False, at WARNING. A missing once-guard is not a reason to
      send twice, and the row stays unmarked so the letter is not lost: it goes
      as soon as a broker that can arbitrate is underneath us.

    The second case means this plugin sends NO outcome letters on a seat whose
    broker predates the verb. That is deliberate and it is the safer half of the
    trade for a window measured in one reprovision: the alternative is knowingly
    shipping the duplicate we just diagnosed.
    """
    try:
        response = _broker_request(
            {
                "action": "establish_notify_claim",
                "proposal_id": proposal_id,
                "claimed_by": _process_label(),
            }
        )
    except Exception:  # noqa: BLE001 -- an unreachable broker cannot arbitrate
        logger.warning(
            "hermes-smd-establishment: could not reach the broker to claim the outcome "
            "letter for %s; sending nothing rather than risking a second copy",
            proposal_id,
            exc_info=True,
        )
        return False
    if not isinstance(response, dict):
        logger.warning(
            "hermes-smd-establishment: the broker's answer to the outcome claim for %s "
            "was not readable; sending nothing rather than risking a second copy",
            proposal_id,
        )
        return False
    if response.get("claimed") is True:
        return True
    if response.get("ok") is True:
        # An ordinary loss, and the broker said which kind it was.
        logger.debug(
            "hermes-smd-establishment: outcome letter for %s was not claimed (%s)",
            proposal_id,
            response.get("reason") or "another observer holds it",
        )
        return False
    logger.warning(
        "hermes-smd-establishment: this broker cannot arbitrate the outcome letter for "
        "%s (%s: %s); sending nothing rather than risking a second copy. Expect this "
        "until the seat carries a broker with establish_notify_claim.",
        proposal_id,
        response.get("error") or "refused",
        response.get("message") or "",
    )
    return False


def _release_outcome_claim_across_processes(proposal_id: str) -> None:
    """Give the broker's claim back, because the letter did not go.

    Wider than the failure it names, exactly like its in-process twin: a claim
    that leaked on a failure would hold the row for the whole stale window while
    a person waits. The broker refuses to release a row already recorded as
    reported, so this cannot reopen a letter that did go.
    """
    try:
        _broker_request({"action": "establish_notify_release", "proposal_id": proposal_id})
    except Exception:  # noqa: BLE001 -- the claim expires on its own
        logger.debug(
            "hermes-smd-establishment: could not release the outcome claim for %s; "
            "it expires on its own",
            proposal_id,
            exc_info=True,
        )


def _dispatch_outcome_letter(
    *, kind: str, row: dict[str, Any], by: str = "", session_id: str = ""
) -> bool:
    """Write and send the letter itself. The claim is the caller's business.

    True also when the send's answer was lost (``outcome_unknown``): the letter
    may be out, so the row counts as reported and the sweeper does not send it
    again. This module otherwise prefers a duplicate to a silence, but that
    trade is for a letter that certainly did not go; one that may have gone is
    a duplicate the reader cannot tell from a second decision. Once marked, the
    console's work-health view (ss-console ``work_health_sources``) treats the
    request as closed, so what settles it is the overlay's
    ``send_outcome_unknown`` page and the broker's intent row with no result.
    """
    common: dict[str, Any] = {
        "proposal_id": str(row.get("proposal_id") or ""),
        "text": str(row.get("text") or ""),
        "requester": _normalize_address(row.get("instructed_by")),
        "send": send_dispatch.dispatch,
        "session_id": session_id,
        "anchor": _rule_anchor(row),
    }
    if _is_ops_row(row):
        notification = rule_dispatch.notify_ops_outcome(
            kind=kind, by=by, reason=str(row.get("outcome_reason") or ""), **common
        )
    elif _is_act_row(row) and kind == "lapsed":
        notification = rule_dispatch.notify_act_lapsed(**common)
    else:
        # An old rule row that ended (a rule stated now applies at once and is
        # answered in that reply), or an act refused by a person who was told so
        # then. Counted as reported so the sweeper stops.
        logger.info("hermes-smd-establishment: no letter for %s %s", kind, common["proposal_id"])
        return True
    return notification.sent or notification.outcome_unknown


def _notify_requester(
    *, kind: str, row: dict[str, Any], by: str = "", session_id: str = ""
) -> bool:
    """Tell the person who asked how their request ended. True iff the note went.

    ONE FUNCTION, TWO VOCABULARIES, dispatched on the row's stored kind
    (ss-console#2546, :func:`_dispatch_outcome_letter`). Both outcome observers -- the sweeper and the requester's
    own next turn -- reach the person through here, so putting the branch at this
    seam is what makes it impossible for one of them to send the act wording
    about an operations request while the other sends the right one.

    AND IT IS THEREFORE WHERE THE CLAIM GOES (ss-console#2546, live
    2026-08-23T13:15Z). Every outcome letter this seat sends leaves from here --
    the sweeper's and the requester's next turn's -- so one claim at this seam is
    one claim for both.

    TWO LAYERS, ONE CONTROL. The in-process register is a cheap first filter and
    nothing more: it answers the common case (two threads of ONE process) without
    a round trip. The control is the BROKER's claim, because the register is
    per-process and this seat runs two -- the gateway and its webhook-gate child,
    pids 658 and 1115 on pilot-smokeball, each with its own sweeper thread and
    its own copy of the register. That is why the first fix did not hold: it was
    two claims, and each was correct about the only process it could see.

    The local layer is kept rather than deleted because a refused local claim costs
    microseconds where a refused remote one costs a socket. It is only sound
    because the remote refusal RELEASES it -- see the body.

    A DENIED CLAIM RETURNS FALSE, not True, and the difference matters: False
    means the caller does not mark the row reported. The observer holding the
    claim might still fail to send, and a mark written on its behalf would turn
    somebody else's failed send into a permanent silence. False costs a retry;
    True would cost the letter.

    A ROW WITH NO ID IS SENT UNCLAIMED, loudly. There is nothing to key a claim
    on, and refusing on that basis would turn a malformed broker answer into a
    person who is never told -- which is the trade this module refuses
    everywhere else. It cannot happen on the two sweeping paths (both skip an
    id-less row before they reach here) and would mean a decline response that
    came back without its own id.
    """
    proposal_id = str(row.get("proposal_id") or "")
    if not proposal_id:
        logger.warning(
            "hermes-smd-establishment: %s outcome has no proposal id; "
            "sending it unclaimed rather than not at all",
            kind,
        )
        return _dispatch_outcome_letter(kind=kind, row=row, by=by, session_id=session_id)
    if not _claim_outcome_send(proposal_id):
        logger.debug(
            "hermes-smd-establishment: outcome letter for %s is already claimed in this process",
            proposal_id,
        )
        return False
    if not _claim_outcome_send_across_processes(proposal_id):
        # THE LOCAL CLAIM IS GIVEN BACK, and this line is the whole reason the
        # two layers can coexist. A refusal here is another PROCESS holding the
        # row, or a broker that cannot arbitrate at all. Keeping the local claim
        # would make this process permanently unable to retry -- so when the
        # holder's claim went stale, or the seat was reprovisioned onto a broker
        # that knows the verb, this process would still sit out, and the letter
        # would never go. A leaked local claim turns a duplicate into a silence.
        _release_outcome_claim(proposal_id)
        return False
    try:
        sent = _dispatch_outcome_letter(kind=kind, row=row, by=by, session_id=session_id)
    except Exception:  # noqa: BLE001 -- a claim that leaked would be a silence
        _release_outcome_claim(proposal_id)
        _release_outcome_claim_across_processes(proposal_id)
        raise
    if not sent:
        _release_outcome_claim(proposal_id)
        _release_outcome_claim_across_processes(proposal_id)
    return sent


def _mark_outcome_reported(proposal_id: str) -> None:
    """Tell the broker the person has been told. Conditional on its side."""
    try:
        _broker_request({"action": "establish_lapse_notified", "proposal_id": proposal_id})
    except Exception:  # noqa: BLE001 -- the note already went
        logger.debug(
            "hermes-smd-establishment: could not mark %s reported", proposal_id, exc_info=True
        )


def _report_outstanding_outcomes(session_id: str, rows: list[dict[str, Any]]) -> None:
    """Report any of THESE rows that ended without their author being told.

    The fallback path, not the design: the sweeper reports a lapse within
    seconds of it happening, and this catches the case where the sweeper could
    not send at the time and the person is now in front of us anyway.

    IT COSTS NOTHING ON AN ORDINARY TURN, which is why it takes rows rather than
    fetching them. The only turn that reaches here is one whose message could be
    an answer, and that turn has already asked the broker what this person has
    outstanding; asking a second time would put a round trip on every attributed
    turn, which is exactly the property ``_confirmation_note``'s early return
    exists to protect.

    WHY THIS PATH STILL SENDS, given that the sweeper exists for exactly this
    (ss-console#2546, the duplicate on 2026-08-23). The obvious repair for two
    observers is to delete one, and the obvious one to delete is this one. It is
    kept, for two reasons and against one temptation.

    * The two are not interchangeable. The sweeper sends on an EMPTY session id,
      which the taint register reads as untainted, so its note is classified on
      the recipient alone; this path sends inside a live session carrying that
      turn's taint. A gate that refuses one does not necessarily refuse the
      other, so keeping both keeps a real second chance rather than a second
      copy.
    * Deleting it would make correctness depend on the sweeper thread being
      alive, and this module does not know that: ``register`` throws the thread
      handle away, and ``start_lapse_sweeper`` returns ``None`` on any failure
      to start. Reconstructing that knowledge means a new piece of state whose
      failure mode is SILENCE -- the failure this whole issue exists to end --
      traded against a failure mode that is now impossible.

    The temptation is to treat a duplicate as the thing worth engineering
    against. It is not, and it never was; it is worth engineering against once
    the fix costs nothing, which is what the claim in :func:`_notify_requester`
    made true. Whichever observer arrives first sends, and the other returns in
    microseconds having sent nothing.
    """
    seen = _OUTCOMES_REPORTED.setdefault(session_id, set())
    for row in rows:
        kind = lapse_sweeper.outcome_kind(row)
        proposal_id = str(row.get("proposal_id") or "")
        if not kind or not proposal_id or proposal_id in seen:
            continue
        if row.get("lapse_notified"):
            continue
        if _notify_requester(
            kind=kind,
            row=row,
            by=str(row.get("declined_by") or ""),
            session_id=session_id,
        ):
            _mark_outcome_reported(proposal_id)
            seen.add(proposal_id)
    _OUTCOMES_REPORTED.move_to_end(session_id)
    while len(_OUTCOMES_REPORTED) > _MAX_OUTCOMES:
        _OUTCOMES_REPORTED.popitem(last=False)


def _fetch_row(proposal_id: str) -> dict[str, Any]:
    """One proposal by id, in any state. ``{}`` on any fault.

    ``include_outcomes`` is what makes "in any state" true: without it a row that
    has ended comes back as an empty list.
    """
    try:
        response = _broker_request(
            {"action": _PENDING_ACTION, "proposal_id": proposal_id, "include_outcomes": True}
        )
    except Exception:  # noqa: BLE001 -- a missed row costs one note
        return {}
    rows = response.get("pending") if isinstance(response, dict) else None
    if isinstance(rows, list) and rows and isinstance(rows[0], dict):
        return rows[0]
    return {}


def _fetch_unreported_outcomes() -> list[dict[str, Any]]:
    """Everything on this seat that ended and whose author has not been told.

    ONE CALL DOES TWO THINGS, and that is the point rather than a coincidence:
    the broker sweeps expired rows on every establishment verb, so asking this
    question is what causes an overdue request to become a lapse. Nothing in this
    process computes an expiry or holds a clock.
    """
    try:
        response = _broker_request({"action": _PENDING_ACTION, "include_outcomes": True})
    except Exception:  # noqa: BLE001 -- an unreachable broker reports nothing
        logger.debug("hermes-smd-establishment: outcome sweep unreachable", exc_info=True)
        return []
    rows = response.get("pending") if isinstance(response, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _sweep_lapses_once() -> lapse_sweeper.SweepResult:
    """One pass, wired to the live broker and the live send gate.

    The sends go out on an EMPTY session id, which is the honest value: no
    session opened them. The taint register reads an unknown session as
    untainted (``shared.inbound.SessionTaint.trust_class``), so the note is
    classified on the recipient alone, exactly as an internal alert is.
    """
    return lapse_sweeper.run_sweep_once(
        fetch=_fetch_unreported_outcomes,
        notify=lambda *, kind, row, by: _notify_requester(kind=kind, row=row, by=by, session_id=""),
        mark=_mark_outcome_reported,
        backoff=_SWEEP_BACKOFF,
    )


#: One per process, like the sweeper thread it spaces (see ``sweeper.Backoff``).
_SWEEP_BACKOFF = lapse_sweeper.Backoff(time.monotonic)


def start_lapse_sweeper(
    interval_s: float = lapse_sweeper.DEFAULT_SWEEP_INTERVAL_S,
) -> Any:
    """Start the lapse reporter. Never raises out of ``register``."""
    try:
        return lapse_sweeper.start_sweeper_thread(sweep=_sweep_lapses_once, interval_s=interval_s)
    except Exception:  # noqa: BLE001 -- a seat without a sweeper still works
        logger.warning(
            "hermes-smd-establishment: lapse sweeper did not start; a lapse is then "
            "reported on the requester's next message instead",
            exc_info=True,
        )
        return None


def _note_operations_sent(session_id: str) -> None:
    """This session has actually passed a request to SMD."""
    if not session_id:
        return
    _OPERATIONS_SENT[session_id] = _OPERATIONS_SENT.get(session_id, 0) + 1
    _OPERATIONS_SENT.move_to_end(session_id)
    while len(_OPERATIONS_SENT) > _MAX_OPERATIONS:
        _OPERATIONS_SENT.popitem(last=False)


def _operations_request(args: dict[str, Any], **kwargs: Any) -> str:
    """Pass one operations request to SMD, and return the sentence to say.

    THE POINT OF THE TOOL, stated plainly: before it, "start sending me a
    digest every Monday" got a polite acknowledgement and reached nobody. The
    Operator could not make the change and had no way to hand it on, so the
    person believed the request was in hand when there was no path from that
    sentence to anyone at SMD.

    The send goes through the SAME gate a composed send does
    (:mod:`shared.send_dispatch`), so a tainted turn refuses it exactly as it
    refuses any other send, and the sentence returned then says the request was
    NOT passed on. The two sentences are the whole design: which one the model
    gets is decided by whether the message went, not by the model.
    """
    session_id = provenance.resolve_session(kwargs.get("session_id"))
    entry = _ADMIN_STASH.get(session_id) if session_id else None
    sender = _normalize_address(entry.get("sender")) if entry else ""
    if not sender:
        return _OPERATIONS_NO_SENDER
    summary = ops_request.summarize(args.get("summary"))
    if not summary:
        return _OPERATIONS_NO_SUMMARY
    try:
        origin = SESSION_INBOUND_ORIGIN.get(session_id)
    except Exception:  # noqa: BLE001 -- an unresolvable origin loses one line
        origin = None
    source_ref = (origin.message_id if origin else "") or session_id or "reply"
    # THE ROW FIRST, THEN THE SEND, and the order is the whole of what this wave
    # adds. The tag SMD quotes back is minted here, so a request that could not
    # be recorded is never emailed: an answer to an untagged request has nothing
    # to bind to, and the person who asked would be back in the silence.
    try:
        recorded = _broker_request(
            {
                "action": "ops_propose",
                "instructed_by": sender,
                "text": summary,
                "source_ref": source_ref,
                **_concern_fields(args),
                **_origin_field(session_id),
            }
        )
    except Exception as exc:  # noqa: BLE001 -- an unreachable broker records nothing
        logger.warning("hermes-smd-establishment: ops_propose failed", exc_info=True)
        return ops_request.REFUSED_REPLY.format(reason=f"the request could not be recorded ({exc})")
    if not isinstance(recorded, dict) or not recorded.get("ok") or recorded.get("refused"):
        return _ops_not_recorded(recorded)
    proposal_id = str(recorded.get("proposal_id") or "")
    if recorded.get("duplicate_of"):
        if proposal_id in _OPS_OUTCOME_UNKNOWN:
            # The open row is one whose email's answer was lost: nobody knows
            # that SMD has it, so "I have passed your request" would be a guess.
            return ops_request.UNKNOWN_REPLY
        # The same person, the same request, already in front of SMD. A second
        # email would put two tags on the desk only one of which answering would
        # close, and the person is owed the same sentence either way: it was
        # passed on, and nothing about the future is promised.
        _note_operations_sent(session_id)
        logger.info(
            "hermes-smd-establishment: operations request from %s is already open as %s",
            sender,
            proposal_id,
        )
        return ops_request.FIXED_REPLY
    message = ops_request.build(
        sender=sender,
        summary=summary,
        proposal_id=proposal_id,
        message_id=(origin.message_id if origin else ""),
        customer_slug=_customer_slug(),
    )
    result = send_dispatch.dispatch(
        to=message["to"],
        subject=message["subject"],
        text=message["text"],
        # SMD's desk: the fence lets SMD through without an anchor; this one
        # is the request's own email anyway.
        anchor=send_anchor.message_origin(session_id or None),
        lane=None,
        session_id=session_id,
    )
    if getattr(result, "outcome_unknown", False):
        # The answer was lost, so SMD may hold this tag. The row stays open: a
        # withdrawn row would orphan SMD's answer, and the open row is also what
        # makes a second ask answer ``duplicate_of`` instead of emailing again.
        logger.error(
            "hermes-smd-establishment: operations request %s outcome unknown (%s)",
            proposal_id,
            result.reason,
        )
        if proposal_id:
            _OPS_OUTCOME_UNKNOWN[proposal_id] = None
            while len(_OPS_OUTCOME_UNKNOWN) > _MAX_OPS_OUTCOME_UNKNOWN:
                _OPS_OUTCOME_UNKNOWN.popitem(last=False)
        return ops_request.UNKNOWN_REPLY
    if not result.sent:
        reason = result.reason or "the send was refused"
        logger.info("hermes-smd-establishment: operations request NOT passed on (%s)", reason)
        # GIVE THE ROW BACK. Nothing left the building, so nobody at SMD holds
        # this tag and nobody ever will; leaving it open would put the requester
        # on a seven-day clock ending in "lapsed unanswered", which is a letter
        # about a request that was never made. ``withdrawn`` marks it ended AND
        # reported in one statement, so the sweeper sends nothing.
        _withdraw_operations_request(proposal_id, sender, source_ref)
        return ops_request.REFUSED_REPLY.format(reason=reason)
    _note_operations_sent(session_id)
    logger.info(
        "hermes-smd-establishment: operations request %s from %s passed to SMD (message %s)",
        proposal_id,
        sender,
        result.message_id,
    )
    return ops_request.FIXED_REPLY


def _withdraw_operations_request(proposal_id: str, sender: str, source_ref: str) -> None:
    """End a request that never left the building. Best-effort, never fatal.

    ``resolved_by`` is the SEAT, not a person, and that is the honest value: no
    address at SMD decided anything here, the send was refused. It is recorded
    against the seat's own operations desk so the ledger row names something
    real rather than the requester, who did not withdraw their own request.
    """
    if not proposal_id:
        return
    try:
        _broker_request(
            {
                "action": "ops_resolve",
                "proposal_id": proposal_id,
                "outcome": "withdrawn",
                "resolved_by": ops_request.SMD_OPERATIONS_DESK,
                "source_ref": source_ref,
            }
        )
    except Exception:  # noqa: BLE001 -- the row expires on its own in a week
        logger.warning(
            "hermes-smd-establishment: could not withdraw operations request %s; "
            "it will lapse on its own and the requester is told that instead",
            proposal_id,
            exc_info=True,
        )


def _promises_routine_change(blob: str) -> bool:
    """Does this reply promise that a routine will start, stop, or change?

    A CONJUNCTION, deliberately: a first-person promise AND a routine object.
    Either half alone is ordinary. "I will send you the draft" is the work; "the
    digest runs on Mondays" is a description. Only the pair is a commitment the
    Operator cannot keep, because it cannot change a routine at all.
    """
    if not blob:
        return False
    text = _flatten(blob)
    if not any(re.search(pattern, text) for pattern in _ROUTINE_PROMISE_VERBS):
        return False
    return any(re.search(pattern, text) for pattern in _ROUTINE_OBJECTS)


def _describes_future_routine(blob: str) -> bool:
    """Does this reply describe a routine that does not exist yet?

    THE SECOND GATE, and it is scoped to exactly one turn: the pass-on turn, the
    one where the person has just asked for a routine and been told SMD makes
    those changes. On that turn every sentence about what the routine will do is
    a sentence about something nobody has decided to build, and the person reads
    it as the answer they were just told they would not get.

    TWO WAYS A SENTENCE QUALIFIES, and the second is why this was reopened.

    * NAMED: a future marker AND a routine object, IN THE SAME SENTENCE. A
      conjunction, the same shape as :func:`_promises_routine_change`, because
      either half alone is ordinary work -- "I will send you the draft"
      promises nothing about a routine, and "the Monday digest" names one that
      may well already run.
    * PRONOUN: :data:`_ROUTINE_PRONOUN_FUTURE` alone, no object required. The
      live reply (ss-console#2546) ended "When it's set up, you'll start seeing
      it automatically." -- every noun the conjunction looks for had been
      replaced by "it", and the sentence promised the routine anyway. Naming a
      thing by pronoun is how people write; a gate that only reads nouns reads
      half the mail.

    SCOPED, NOT WIDENED (critique item 3). Outside a pass-on session this is
    never consulted, so "The Monday digest will include the three new matters"
    goes out untouched on every other turn of the seat's life.
    """
    if not blob:
        return False
    for sentence in _SENTENCE_SPLIT.split(blob):
        text = _flatten(sentence)
        if any(re.search(pattern, text) for pattern in _ROUTINE_PRONOUN_FUTURE):
            return True
        if not any(re.search(pattern, text) for pattern in _ROUTINE_FUTURE_MARKERS):
            continue
        if any(re.search(pattern, text) for pattern in _ROUTINE_OBJECTS):
            return True
    return False


#: The argument keys a composed message's prose can arrive under. Read RAW,
#: never through ``json.dumps``, and that is load-bearing for any gate that
#: cares about line structure: serialising turns every newline into a two-
#: character escape, which flattens a quoted reply into one line and makes
#: ``>``-prefixed history indistinguishable from the sender's own words.
_BODY_KEYS = ("text", "body", "body_text", "html", "message", "content")


def _send_body_text(args: Any) -> str:
    """The prose a send tool was asked to deliver, newlines intact."""
    return " ".join(
        str(value)
        for key, value in (args or {}).items()
        if key in _BODY_KEYS and isinstance(value, str)
    )


def _operations_gate(session_id: Any, tool_name: str, args: Any) -> dict[str, Any] | None:
    """Withhold a reply that promises, or describes, a routine change.

    The Operator may not
    assert a state of the world it has not brought about. Here the state is a
    schedule, and the only way this seat can affect one is by asking SMD.

    TWO GATES, ONE PER SIDE OF THE PASS-ON (ss-console#2546):

    * on an ordinary turn, a first-person PROMISE about a routine
      (:func:`_promises_routine_change`) is withheld, because nothing was passed
      to SMD and the promise has nothing behind it;
    * on the pass-on turn itself, the promise gate would be satisfied -- the
      request really did go -- and the failure moves next door: the reply narrates
      the routine that was just asked for as though it were coming. So that turn
      gets :func:`_describes_future_routine` instead, which is broader and
      catches the third person too.

    Deliberately session-scoped rather than turn-scoped: the tool and the reply
    are two calls in one exchange, and a person is owed one answer, not a gate
    that fires on the second sentence of it.
    """
    session = _as_session(session_id)
    body = _send_body_text(args)
    if session and _OPERATIONS_SENT.get(session):
        if not _describes_future_routine(body):
            return None
        logger.info("hermes-smd-establishment: reply withheld (described a routine not yet built)")
        return {"action": "block", "message": _OPERATIONS_FUTURE_MESSAGE}
    if not _promises_routine_change(body):
        return None
    logger.info("hermes-smd-establishment: reply withheld (promised a routine change)")
    return {"action": "block", "message": _OPERATIONS_PROMISE_MESSAGE}


#: ``ops request 7908bf4f`` / ``ops 7908bf4f`` in prose, for a reply that names
#: the request without reproducing the bracketed tag. The live sentence carried
#: both forms in one message.
_OPS_PROSE_REF = re.compile(r"\bops(?:\s+request)?\s+#?([0-9a-f]{8})\b")


def _ops_ids_named(blob: str) -> tuple[str, ...]:
    """Every operations request this body names, tagged or in prose.

    Read from the WHOLE body, quoted history included, for the reason
    ``rule_confirm.find_tags`` gives: the tag usually sits in the quoted copy of
    the request, and naming one commits nothing on its own. What the body CLAIMS
    is read from the model's own words alone, one function down.
    """
    ids = list(rule_confirm.find_tags(blob, kinds=(rule_confirm.OPS_TAG_KIND,)))
    for match in _OPS_PROSE_REF.finditer(blob.lower()):
        if match.group(1) not in ids:
            ids.append(match.group(1))
    return tuple(ids)


def _claims_ops_closure(blob: str) -> bool:
    """Does this body assert, unhedged, that an operations request has ended?

    THE QUOTE COMES OFF FIRST. A reply to SMD reproduces SMD's message, and that
    message is where the words "done" and "complete" live; scanning the quoted
    half would read SMD's own answer as the Operator's claim about it. The tag is
    still read from the whole body, because naming a request claims nothing.

    THE HEDGES INCLUDE THE BARE NEGATIONS. Every honest sentence the seat asks
    for on a refused, unreadable or unanswerable request is a negative one --
    "nothing was recorded", "this seat could not record the answer" -- so a gate
    that read the word "recorded" inside them would block the model from saying
    the one true thing available to it.
    """
    lowered = rule_confirm.strip_quoted(rule_confirm.email_body(blob)).lower()
    if not lowered:
        return False
    for phrase in _OPS_CLOSURE_CLAIMS:
        start = 0
        while True:
            found = lowered.find(phrase, start)
            if found < 0:
                break
            window = lowered[max(0, found - _HEDGE_WINDOW) : found]
            if not any(hedge in window for hedge in _OPS_CLOSURE_HEDGES):
                return True
            start = found + 1
    return False


def _ops_closure_gate(session_id: Any, tool_name: str, args: Any) -> dict[str, Any] | None:
    """A reply may not call an operations request finished until the seat saw it end.

    THE LIVE FAILURE (pilot seat, 2026-08-23T13:21Z). ss-probe-admin, a member of
    ``scope.admins`` and NOT of ``scope.ops_reply_from``, replied "done" to an
    operations request. The mechanism did everything right: the answer was
    refused, no OPS_REQUEST_RESOLVED row was written, the requester was told
    nothing, and the row stayed open. The Operator then replied, "Got it, noted
    as complete. The ops request [7908bf4f] is closed on our end."

    The claim is checkable, the check is cheap, and the cost of being wrong is a person who stops chasing
    a request nobody is working on. An instruction cannot be the only control
    over a sentence whose falsity is this cheap to detect.

    THREE CONDITIONS, ALL REQUIRED:

    1. **The reply names an operations request** -- a ``[ops XXXXXXXX]`` tag or
       the prose form. No id, no gate.
    2. **The model's own words assert it is finished**
       (:func:`_claims_ops_closure`), quoted history discounted and negations
       treated as hedges.
    3. **This session has not seen that request end.** The permission is
       :data:`_OPS_CLOSURE_SEEN`, written only from a broker answer: an
       ``ops_resolve`` that returned ok, or a row fetched in a terminal state.

    Condition 3 is what keeps the two entitled turns passing. The turn that
    records SMD's answer may say the request is closed, because it is; so may the
    turn that read a row which had already ended. The turn that recorded nothing
    may not, and that is the whole of the defect.
    """
    session = _as_session(session_id)
    if not session:
        return None
    try:
        blob = json.dumps(args, ensure_ascii=False) if isinstance(args, dict) else str(args)
    except (TypeError, ValueError):
        blob = str(args)
    # The id may be in the subject, so it is read from everything; the CLAIM is
    # read from the prose fields alone and unserialised, because the quote
    # stripper needs the newlines that ``json.dumps`` would have escaped.
    named = _ops_ids_named(blob)
    if not named:
        return None
    seen = _OPS_CLOSURE_SEEN.get(session, set())
    unproven = [pid for pid in named if pid not in seen]
    if not unproven:
        return None
    if not _claims_ops_closure(_send_body_text(args)):
        return None
    logger.info(
        "hermes-smd-establishment: %s blocked; the body calls operations request %s "
        "finished and this seat has not seen it end",
        tool_name,
        unproven[0],
    )
    return {
        "action": "block",
        "message": _OPS_CLOSURE_UNPROVEN_MESSAGE.format(proposal_id=unproven[0]),
    }


def _load_config() -> Any | None:
    """The LIVE authored config, or ``None`` on any read fault.

    Read fresh from the volume per use (ADR 0044): authoring an admin or
    changing the Email adapter applies on the next message with no restart.
    Callers fail closed on ``None`` — nobody is an admin, and the possession
    gate refuses rather than guessing the custody boundary.
    """
    try:
        return CustomerConfig.from_volume()
    except Exception:  # noqa: BLE001 — an unreadable config admits no admins
        logger.warning(
            "hermes-smd-establishment: customer config unreadable (fail closed)",
            exc_info=True,
        )
        return None


def _admin_names(cfg: Any) -> str:
    """The authored admins, for a reply that says who can release a rule.

    A non-admin told "an administrator can apply this" and not WHICH one has to
    go and ask, which is the friction that makes the whole waiting lane not get
    used. An unreadable config yields the generic phrase rather than a guess.
    """
    try:
        admins = cfg.admins if cfg is not None else []
        if isinstance(admins, list) and admins:
            return ", ".join(str(a) for a in admins)
    except Exception:  # noqa: BLE001 — a name list is never worth a failed turn
        logger.debug("hermes-smd-establishment: admin list unreadable for the nudge")
    return "one of the firm's Operator admins"


def _email_adapter(cfg: Any) -> str:
    """The seat's authored Email adapter, lowercased.

    ``""`` when no Email connector is authored+enabled — no mail channel at
    all, so no mail-custody ceremony can apply. Raises on a malformed
    connectors block (the caller turns that into a fail-closed refusal).
    """
    record = cfg.connectors.get(_EMAIL_CAPABILITY)
    if not isinstance(record, dict) or not record.get("enabled"):
        return ""
    return str(record.get("adapter") or "").strip().lower()


def _possession_gate(sender: str, tool_name: Any) -> dict[str, Any] | None:
    """Withhold ``establish_*`` for an admin whose mailbox is unconfirmed.

    Runs only AFTER the admin predicate passed. ``None`` (pass) when the seat's
    custody is tenant-authenticated or there is no mail channel; on AgentMail
    custody (and any unprobed mail adapter — spoofable until proven otherwise)
    the call is withheld until :mod:`shared.admin_possession` says confirmed.
    The withhold message carries the challenge code and the EXACT rostered
    address, and the recipient lock (:func:`_containment_gate`) guarantees the
    code can only ever ship there. Fail-closed on every fault: an unreadable
    config or store refuses rather than waving the call through.
    """
    try:
        cfg = _load_config()
        if cfg is None:
            return {"action": "block", "message": _CONFIG_UNREADABLE_MESSAGE}
        adapter = _email_adapter(cfg)
        if adapter == "" or adapter in _TENANT_AUTH_ADAPTERS:
            return None
        result = admin_possession.verdict(sender, cfg.admins)
        state = result.get("state")
        if state == admin_possession.STATE_CONFIRMED:
            return None
        template = (
            _CHALLENGE_ISSUED_MESSAGE
            if state == admin_possession.STATE_CHALLENGE_ISSUED
            else _CHALLENGE_PENDING_MESSAGE
        )
        logger.info(
            "hermes-smd-establishment: %s withheld pending mailbox possession (%s)",
            tool_name,
            state,
        )
        return {
            "action": "block",
            "message": template.format(admin=sender, nonce=str(result.get("nonce") or "")),
        }
    except Exception:  # noqa: BLE001 — an unresolvable boundary refuses
        logger.exception("hermes-smd-establishment: possession gate fault; refusing (fail closed)")
        return {"action": "block", "message": _CONFIG_UNREADABLE_MESSAGE}


def _person_possession_gate(sender: str, tool_name: Any) -> dict[str, Any] | None:
    """Withhold a person-scoped submit while the sender's mailbox is unconfirmed.

    The person twin of :func:`_possession_gate`, run only AFTER the
    sender==subject predicate passed: same custody scoping (tenant-auth and
    no-mail seats exempt; AgentMail and any unprobed adapter get the ceremony),
    same fail-closed posture, person table + ROSTER re-arm rule in
    :mod:`shared.admin_possession`. A mailbox already confirmed through the
    ADMIN ceremony cross-accepts (possession is a mailbox fact, not a role
    fact). The recipient lock contains person challenge codes exactly as admin
    ones — ``outstanding_nonces`` reads both tables.
    """
    try:
        cfg = _load_config()
        if cfg is None:
            return {"action": "block", "message": _CONFIG_UNREADABLE_MESSAGE}
        adapter = _email_adapter(cfg)
        if adapter == "" or adapter in _TENANT_AUTH_ADAPTERS:
            return None
        result = admin_possession.person_verdict(sender, cfg.sender_on_roster)
        state = result.get("state")
        if state == admin_possession.STATE_CONFIRMED:
            return None
        template = (
            _PERSON_CHALLENGE_ISSUED_MESSAGE
            if state == admin_possession.STATE_CHALLENGE_ISSUED
            else _PERSON_CHALLENGE_PENDING_MESSAGE
        )
        logger.info(
            "hermes-smd-establishment: %s (person scope) withheld pending mailbox possession (%s)",
            tool_name,
            state,
        )
        return {
            "action": "block",
            "message": template.format(person=sender, nonce=str(result.get("nonce") or "")),
        }
    except Exception:  # noqa: BLE001 — an unresolvable boundary refuses
        logger.exception(
            "hermes-smd-establishment: person possession gate fault; refusing (fail closed)"
        )
        return {"action": "block", "message": _CONFIG_UNREADABLE_MESSAGE}


def _is_send_shaped(tool_name: str) -> bool:
    """True for tools that can carry content out of the seat (or into a draft
    that later ships) — the recipient lock's scan set."""
    if tool_name in DRAFT_RECORD_TOOLS or tool_name in _EXTRA_DRAFT_TOOLS:
        return True
    try:
        return classify_tool(tool_name).action_class is ActionClass.EXTERNAL_SEND
    except BannedToolError:
        return True  # banned principal-identity sends are still sends
    except ValueError:
        return False


def _readback_gate(session_id: Any, tool_name: str, args: Any) -> dict[str, Any] | None:
    """A reply that asks about a held act must carry its block, word for word.

    THE PROPERTY (ss-console#2529, critique point 1). The person's "yes" is
    only worth what it was said to. The broker holds one sentence; the model
    composes the reply; and between those two the sentence can be paraphrased,
    softened, or summarized without anyone noticing — after which the firm
    agrees to one thing and the seat does another, with a ledger row saying
    the two agree.

    So the block the broker rendered has to appear in the outgoing body
    verbatim, and this is the check. Exactly the recipient lock's shape one
    level in: that one binds WHERE a challenge code may go, this one binds WHAT
    the person is shown. Neither is a property the model should be trusted to
    preserve while rewriting prose around it.

    Cleared on delivery, so a session that proposes and sends is unencumbered
    afterwards. A session that proposes and never sends simply has an unused
    entry, evicted by the bound.
    """
    if not isinstance(session_id, str) or not session_id:
        return None
    asked_again = _READBACK_OWED.get(session_id) or []
    # A proposed COMMITMENT owes the same debt for the same reason: the sentence
    # the administrator is asked to answer has to be the sentence the broker
    # rendered, or their "yes, create it" agrees to something they never read
    # (ss-console operator-own-matter).
    act_owed = PENDING_ACTS.proposed(session_id)
    owed = [*asked_again, *act_owed]
    if not owed:
        return None
    try:
        blob = json.dumps(args, ensure_ascii=False) if isinstance(args, dict) else str(args)
    except (TypeError, ValueError):
        blob = str(args)
    for readback in owed:
        if _readback_present(readback, blob):
            if readback in asked_again:
                asked_again.remove(readback)
                if not asked_again:
                    _READBACK_OWED.pop(session_id, None)
            else:
                PENDING_ACTS.mark_delivered(session_id, readback)
            return None
    logger.info(
        "hermes-smd-establishment: %s blocked; the held act's own sentence "
        "is not in the outgoing body",
        tool_name,
    )
    return {"action": "block", "message": _READBACK_MISSING_MESSAGE.format(readback=owed[0])}


#: Reads the seat's live jobs for :func:`_work_underway_gate`. A module
#: attribute so a test can stand in for the broker.
_LIVE_WORK_READER = work_claims.default_live_reader

_WORK_UNDERWAY_UNPROVEN_MESSAGE = (
    'Blocked: this message says work is in progress ("{claim}"), and the '
    "seat's job records show no job running or queued{matter}. Do not say "
    "anything is being prepared unless a job for it is live. Rewrite that "
    "sentence to say what is true now: if the work should be running, start "
    "it with the job tool first, or say plainly that it is not running and "
    "what happens next."
)


def _strings_of(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings_of(v)]
    if isinstance(value, (list, tuple)):
        return [s for v in value for s in _strings_of(v)]
    return []


def _work_underway_gate(session_id: Any, tool_name: str, args: Any) -> dict[str, Any] | None:
    """A reply may say work is underway only when a job for it is live.

    The claim is read from the outgoing text; whether it is true is read from
    the lane ledgers (:mod:`shared.work_claims`), never from the model.
    Runs the seat itself asks for word for word (the rule acknowledgment, which
    says "from now on", and an owed act block) are never read as claims.
    """
    body = "\n".join(_strings_of(args))
    quoted: list[str] = [rules_by_hand.SAY]
    if isinstance(session_id, str):
        quoted.extend(_READBACK_OWED.get(session_id) or [])
    claim = work_claims.unsupported_claim(_discount(body, quoted), _LIVE_WORK_READER)
    if claim is None:
        return None
    matters = work_claims.named_matters([claim])
    logger.info(
        "hermes-smd-establishment: %s blocked; in-progress claim with no live job", tool_name
    )
    return {
        "action": "block",
        "message": _WORK_UNDERWAY_UNPROVEN_MESSAGE.format(
            claim=claim[:200],
            matter=(f" for matter {', '.join(sorted(matters))}" if matters else ""),
        ),
    }


def _discount(blob: str, quoted: list[str]) -> str:
    """Drop each quoted run from the body, raw and JSON-escaped."""
    for text in quoted:
        text = text.strip()
        if not text:
            continue
        for form in (text, json.dumps(text, ensure_ascii=False)[1:-1]):
            blob = blob.replace(form, " ")
    return blob


def _readback_present(readback: str, blob: str) -> bool:
    """Is the readback in the serialized args, allowing for JSON escaping?

    The body reaches this function as a JSON string, so the readback's own
    characters may be escaped on the way in. Comparing the JSON-encoded form of
    the readback against the JSON-encoded args is the encoding-agnostic test,
    and the raw comparison catches the plain case.
    """
    if readback in blob:
        return True
    encoded = json.dumps(readback, ensure_ascii=False)
    return encoded[1:-1] in blob


def _containment_gate(tool_name: Any, args: Any) -> dict[str, Any] | None:
    """Recipient lock: a live challenge code ships ONLY to its admin's address.

    The challenge ride the model's own email tools (the same seam as every
    system-initiated mail), so the property "the reply goes to the ROSTERED
    address, never a claimed From or Reply-To" must hold mechanically, not by
    instruction-following: any send-shaped call whose args carry an
    outstanding code is allowed only when its resolved ``to`` set is exactly
    the rostered admin address. Reply tools resolve no ``to`` from args
    (``extract_to_recipients``), so a code can never ride a reply — which is
    the Reply-To hijack this exists to kill. Draft authoring is locked the
    same way because a draft's content ships later via ``send_draft`` with the
    code no longer visible in args.

    Store-read faults skip the lock (an unknown code cannot be matched, and
    breaking every send on a sqlite hiccup serves nobody); once a code IS
    found in the args, every subsequent fault blocks (fail closed where
    knowledge exists).
    """
    if not isinstance(tool_name, str) or not tool_name or not _is_send_shaped(tool_name):
        return None
    try:
        outstanding = admin_possession.outstanding_nonces()
    except Exception:  # noqa: BLE001 — no readable store, nothing to match
        logger.warning(
            "hermes-smd-establishment: possession store unreadable; "
            "recipient lock skipped this call",
            exc_info=True,
        )
        return None
    if not outstanding:
        return None
    try:
        blob = json.dumps(args, ensure_ascii=False) if isinstance(args, dict) else ""
    except (TypeError, ValueError):
        blob = str(args)
    for nonce, address in outstanding.items():
        if not nonce or nonce not in blob:
            continue
        try:
            recipients = extract_to_recipients(args)
        except Exception:  # noqa: BLE001 — a code we cannot address-check must not ship
            recipients = set()
        if recipients == {address}:
            continue
        logger.info(
            "hermes-smd-establishment: %s blocked; live possession code "
            "addressed off the rostered admin",
            tool_name,
        )
        return {
            "action": "block",
            "message": _NONCE_CONTAINMENT_MESSAGE.format(admin=address),
        }
    return None


def _maybe_confirm_possession(cfg: Any, sender_id: Any, user_message: Any) -> bool:
    """Consume a confirming reply: rostered admin sender + their live code.

    Runs on already-admin-classified turns only. Cheap no-op until a challenge
    was ever minted (the store file's existence is the guard), so
    tenant-custody seats never touch sqlite here. Exception-safe False — a
    fault leaves the challenge outstanding, which the admin can answer again.
    """
    try:
        if not isinstance(user_message, str) or not user_message:
            return False
        if not os.path.exists(admin_possession.db_path()):
            return False
        admins = cfg.admins
        if not isinstance(admins, list) or not admins:
            return False
        return admin_possession.try_confirm(sender_id, user_message, admins, source="pre_llm_call")
    except Exception:  # noqa: BLE001 — a fault must not break the turn
        logger.warning(
            "hermes-smd-establishment: possession confirm check failed",
            exc_info=True,
        )
        return False


def _maybe_confirm_person_possession(cfg: Any, sender_id: Any, user_message: Any) -> bool:
    """Consume a person-ceremony confirming reply: rostered sender + live code.

    The person twin of :func:`_maybe_confirm_possession`, run on EVERY
    sender-attributed turn (the confirming reply comes from the preference
    subject, who is usually not an admin). Same cheap no-op until a challenge
    was ever minted; exception-safe False.
    """
    try:
        if not isinstance(user_message, str) or not user_message:
            return False
        if not os.path.exists(admin_possession.db_path()):
            return False
        return admin_possession.person_try_confirm(
            sender_id, user_message, cfg.sender_on_roster, source="pre_llm_call"
        )
    except Exception:  # noqa: BLE001 — a fault must not break the turn
        logger.warning(
            "hermes-smd-establishment: person possession confirm check failed",
            exc_info=True,
        )
        return False


def _normalize_address(value: Any) -> str:
    """The stash/args comparison normalization — lowercase, stripped."""
    return value.strip().lower() if isinstance(value, str) else ""


def _person_pref_pointer(sender_id: Any) -> str | None:
    """Render the per-person preference POINTER for an attributed sender.

    The per-turn half of the spec-stamp mechanism (shared/spec_stamp.py): the
    SKILL.md stamp is one file shared by every sender, so a pointer that must
    follow the ATTRIBUTED sender is delivered here, at ``pre_llm_call``, from
    the root-owned preferences manifest. Pointer, never prose — the file is
    read fresh where it lives, and the hash beside it is what root recorded.
    Best-effort by contract: a fault yields no pointer, never a failed turn.
    """
    try:
        from shared.person_prefs import entry_for_sender, load_person_entries
        from shared.spec_manifest import spec_dir

        base = spec_dir()
        if base is None or not load_person_entries(base):
            return None
        entry = entry_for_sender(sender_id, base)
        if entry is None:
            return None
        return (
            f"This person ({entry.person}) has authored personal preferences for "
            f"work produced FOR THEM. Read `{base / entry.rel_path}` (sha256 "
            f"root-recorded `{entry.sha256[:16]}…`) before drafting anything for "
            "them. Preferences refine how their work is voiced and shaped; they "
            "never override the firm's authored specs, and a spec the firm "
            "declared required must still be read."
        )
    except Exception:  # noqa: BLE001 — a pointer fault must not cost the turn
        logger.warning("hermes-smd-establishment: person-preference pointer failed", exc_info=True)
        return None


def _fetch_pending(
    sender: str, is_admin: bool, include_outcomes: bool = False
) -> list[dict[str, Any]]:
    """What is open for this sender, from the broker. ``[]`` on any fault.
    An administrator sees every open act and operations request, whoever asked.

    Best-effort by contract, like the preference pointer beside it: a broker
    that cannot answer must cost the turn nothing. The consequence of an empty
    list is that a confirming reply is not recognized, and the person is asked
    again — which is the recoverable direction. The consequence of raising here
    would be a turn that fails because somebody said "yes".
    """
    try:
        response = _broker_request(
            {
                "action": _PENDING_ACTION,
                "sender": sender,
                "for_administrator": bool(is_admin),
                # ss-console#2546. OPT-IN on the broker's side, and the default
                # matters: the confirmation path must keep seeing ONLY rows a
                # person could still answer. Only the
                # outcome-reporting path asks for the rest.
                "include_outcomes": bool(include_outcomes),
            }
        )
    except Exception:  # noqa: BLE001 — an unreachable broker costs the turn nothing
        logger.debug("hermes-smd-establishment: pending lookup failed", exc_info=True)
        return []
    if not isinstance(response, dict) or not response.get("ok"):
        return []
    rows = response.get("pending")
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _act_row(sender: str, is_admin: bool, proposal_id: str, row: dict[str, Any]) -> dict[str, Any]:
    """The act row WITH its payload, re-fetched by id when the listing omits it.

    The listing exists to tell a person what is outstanding, so it need not carry
    the call's arguments; the by-id read does. Asking again costs one round trip
    on the one turn that matters and removes an assumption about a shape this
    module does not own.
    """
    if isinstance(row.get("payload"), dict) and row.get("payload"):
        return row
    try:
        response = _broker_request(
            {
                "action": _PENDING_ACTION,
                "sender": sender,
                "for_administrator": bool(is_admin),
                "proposal_id": proposal_id,
            }
        )
    except Exception:  # noqa: BLE001 — an unreachable broker confirms nothing
        logger.debug("hermes-smd-establishment: act row lookup failed", exc_info=True)
        return row
    if not isinstance(response, dict) or not response.get("ok"):
        return row
    rows = response.get("pending")
    rows = rows if isinstance(rows, list) else []
    for candidate in rows:
        if isinstance(candidate, dict) and str(candidate.get("proposal_id")) == proposal_id:
            return candidate
    return row


def _act_confirmation_note(
    session_id: str, sender: str, is_admin: bool, proposal_id: str, row: dict[str, Any]
) -> str | None:
    """An administrator answered an act. Record the approval and say what to call.

    The one place a written "yes, create it" becomes an approval a COMMITMENT can
    use. What it records is the broker's stored payload, which is the block the
    firm authored, so the call that runs is the call the administrator read.
    Their address and the message their answer arrived on go onto the record,
    because a commitment whose ledger row cannot name the person and the sentence
    behind it is not an approval, it is a note.

    Nothing here trusts the model, and nothing here trusts the message beyond the
    two things a verified inbound gives it: who sent it and which message it was.
    """
    if not is_admin:
        return _ACT_NOT_ADMIN_NOTE.format(
            proposal_id=proposal_id, admins=_admin_names(_load_config())
        )
    row = _act_row(sender, is_admin, proposal_id, row)
    tool = str(row.get("tool") or "")
    payload = row.get("payload")
    payload = payload if isinstance(payload, dict) else {}
    if not tool or not payload or not act_broker.is_act_tool(tool):
        logger.warning(
            "hermes-smd-establishment: act %s names no tool this seat can make; nothing confirmed",
            proposal_id,
        )
        return _ACT_NOT_OPEN_NOTE.format(proposal_id=proposal_id)
    message_id = ""
    try:
        origin = SESSION_INBOUND_ORIGIN.get(session_id)
        message_id = str(origin.message_id) if origin is not None else ""
    except Exception:  # noqa: BLE001 — a missing message id is a thinner row, not a failure
        logger.debug("hermes-smd-establishment: inbound origin unresolved for the act")
    marked = PENDING_ACTS.mark_confirmed(
        session_id,
        ConfirmedAct(
            proposal_id=proposal_id,
            tool=tool,
            payload=payload,
            instructed_by=str(row.get("instructed_by") or ""),
            confirmed_by=sender,
            confirmed_message_id=message_id,
            confirmed_at=time.time(),
        ),
    )
    if not marked:
        return _ACT_NOT_OPEN_NOTE.format(proposal_id=proposal_id)
    logger.info("hermes-smd-establishment: act %s confirmed by %s", proposal_id, sender)
    return _ACT_CONFIRMED_NOTE.format(
        proposal_id=proposal_id,
        tool=tool,
        # The tool's own arguments, not the whole authored block: the two names
        # in the payload are what the read-back said, and the connector has no
        # such fields. The gate replays the same subset regardless, so this is
        # about telling the model something true rather than about safety.
        payload=json.dumps(
            act_broker.tool_arguments(tool, payload), ensure_ascii=False, sort_keys=True
        ),
    )


# ---------------------------------------------------------------------------
# Staff send-as answers (ss ADR 0089)
#
# The Operator emailed a staff member a draft that would go out FROM them. Their
# reply is one of three lines, in their own words: "[draft X] send", "[draft X]
# change: ...", "[draft X] cancel". The seat reads it with
# ``rule_confirm.read_send_as_command`` (own text only, tag required) and
# carries it to the broker, which decides everything that matters: whether the
# row is open, whether this person may make this decision, whether the reply is
# a forgery out of the Operator's own Sent Items, and, on send, the atomic
# consume and transmit. The seat never sends here and never guesses.
# ---------------------------------------------------------------------------

_SEND_AS_INSTRUCTION_MAX = 2000
_SEND_AS_TAG_IN_TEXT = re.compile(r"\[(?:rule|act|ops|draft) [0-9a-fA-F]{8}\]")

_SEND_AS_NOTES: dict[str, str] = {
    "DISPATCHED": (
        "{sender} approved the draft held as [draft {draft_id}], and it has been sent "
        "from their address. Do not send it again, by any tool. Confirm to them in "
        "one line that it went out."
    ),
    "REVISED": (
        "{sender} asked for changes to the draft held as [draft {draft_id}] instead of "
        'sending it. Nothing was sent. Their words: "{instruction}". Redraft the '
        "message with exactly those changes (the draft they were shown is quoted "
        "in their reply), then call smd_send_message again with from set to "
        "{sender}. That proposes a new act and emails them the revised draft; do "
        "not tell them anything was sent. Their original draft stays open until "
        "the replacement is proposed, so if you cannot produce the redraft, say "
        "what stopped you and tell them the draft they have is still answerable."
    ),
    "CANCELLED": (
        "The draft held as [draft {draft_id}] was cancelled. Nothing was sent. "
        "Acknowledge it to {sender} in one line."
    ),
    "EXPIRED": (
        "The draft held as [draft {draft_id}] had expired before this reply, so "
        "nothing was sent. Tell {sender} that plainly and offer to prepare it again."
    ),
    "SUPERSEDED": (
        "The draft held as [draft {draft_id}] was replaced by a newer draft{replaced}, "
        "so nothing was sent from it. Tell {sender} plainly to answer the newer one."
    ),
    "REFUSED": (
        "The reply about [draft {draft_id}] was refused and nothing was sent: "
        "{reason}. Tell {sender} that plainly, and do not send the message any "
        "other way."
    ),
    # A FAILED send can be a transport fault after Graph accepted the message,
    # so this never says nothing went out: it says the send did not complete.
    "FAILED": (
        "{sender} approved [draft {draft_id}], but the send did not complete: "
        "{reason}. It is not confirmed whether it went out, and SMD is checking. "
        "Tell them that plainly. Do not retry it and do not send it any other way."
    ),
}

# Any exception here, including a timeout after the reply was handed over, at
# which point the broker may already have transmitted. So the outcome is
# stated as unknown rather than as "nothing was sent".
_SEND_AS_UNREACHABLE_NOTE = (
    "This seat did not get the broker's answer to the reply about [draft "
    "{draft_id}], so it is unknown whether it was recorded or sent; SMD is "
    "checking. Tell {sender} that plainly, do not say it was sent or that it "
    "was not, and do not send the message any other way."
)

_SEND_AS_CHANGE_EMPTY_NOTE = (
    '{sender} replied "change" to [draft {draft_id}] without saying what to change. '
    "Nothing was sent and nothing was revised; the draft is still waiting. Ask "
    'them what they want changed, in the form "[draft {draft_id}] change: ...".'
)

_SEND_AS_AMBIGUOUS_NOTE = (
    "This reply does not say which draft it answers: it carries more than one "
    "send-as answer, or it answers in plain words on a thread that names more "
    "than one draft, or none. Nothing was acted on and nothing was sent. Ask "
    "which draft they mean, naming the ones still waiting, and tell them a "
    "reply on that draft's own approval email is enough."
)

_SEND_AS_NO_ORIGIN_NOTE = (
    "The reply about [draft {draft_id}] did not arrive as a verified email, so it was "
    "not acted on and nothing was sent. An approval to send as a staff member is "
    "accepted only by email from that person. Say so plainly."
)


def _send_as_instruction(text: str) -> str:
    """The approver's change request, bounded and tag-free, never paraphrased."""
    folded = _SEND_AS_TAG_IN_TEXT.sub("", text or "").strip()
    return folded[:_SEND_AS_INSTRUCTION_MAX]


def _send_as_reply_note(session_id: str, sender: str, user_message: Any) -> tuple[str | None, bool]:
    """Did this message answer a send-as draft? ``(note, handled)``.

    ``handled`` is True whenever the message carried a send-as command this lane
    owns, including every refusal, so the caller skips the rule/act matcher: a
    "[draft X] change: ..." must never also be read as a qualified answer to a
    rule. ``(None, False)`` means this lane has nothing to say.
    """
    command = rule_confirm.read_send_as_command(user_message)
    if command is None:
        return None, False
    if command.decision == rule_confirm.SEND_AS_AMBIGUOUS:
        return _SEND_AS_AMBIGUOUS_NOTE, True
    draft_id = command.draft_id

    origin = None
    try:
        origin = SESSION_INBOUND_ORIGIN.get(session_id)
    except Exception:  # noqa: BLE001 — an unresolved origin decides nothing
        logger.debug("hermes-smd-establishment: send-as origin unresolved", exc_info=True)
    origin_sender = _normalize_address(getattr(origin, "sender_address", ""))
    if origin is None or not origin_sender or origin_sender != sender:
        logger.info("hermes-smd-establishment: send-as %s answer not on a verified email", draft_id)
        return _SEND_AS_NO_ORIGIN_NOTE.format(draft_id=draft_id), True

    instruction: str | None = None
    if command.decision == rule_confirm.SEND_AS_CHANGE:
        instruction = _send_as_instruction(command.instruction)
        if not instruction:
            return _SEND_AS_CHANGE_EMPTY_NOTE.format(sender=sender, draft_id=draft_id), True

    try:
        response = msgraph_broker.send_as_decide(
            tag_or_act_id=draft_id,
            decision=command.decision,
            decided_by=sender,
            internet_message_id=str(getattr(origin, "internet_message_id", "") or ""),
            instruction=instruction,
            graph_message_id=str(getattr(origin, "message_id", "") or ""),
        )
    except Exception:  # noqa: BLE001 — unknown outcome: say so, never claim a send
        logger.warning("hermes-smd-establishment: send_as_decide failed", exc_info=True)
        return _SEND_AS_UNREACHABLE_NOTE.format(sender=sender, draft_id=draft_id), True

    response = response if isinstance(response, dict) else {}
    status = str(response.get("status") or "").upper()
    if status not in _SEND_AS_NOTES:
        status = "REFUSED"
    reason = str(response.get("reason") or "no reason was given").strip()
    echoed = response.get("instruction")
    replaced_by = str(response.get("replaced_by") or "").strip()
    if status == "REVISED":
        _seed_revision_provenance(session_id, response, instruction)
    logger.info(
        "hermes-smd-establishment: send-as %s %s by %s -> %s",
        draft_id,
        command.decision,
        sender,
        status,
    )
    return (
        _SEND_AS_NOTES[status].format(
            sender=sender,
            draft_id=draft_id,
            reason=reason,
            instruction=_send_as_instruction(echoed if isinstance(echoed, str) else "")
            or instruction
            or "",
            replaced=f" ({replaced_by})" if replaced_by else "",
        ),
        True,
    )


def _seed_revision_provenance(
    session_id: str, response: dict[str, Any], instruction: str | None
) -> None:
    """Carry an approved draft's own identifiers, and the approver's words, into
    the redraft turn (ss ADR 0089 amendment, 2026-09-22).

    WHY. The identifier gate verifies a value against what THIS session read, and
    a revision arrives in a later session that read neither the matter nor the
    original request. On smd-staging the first draft passed and its revision was
    refused for the claim number the approver was looking at in the very email he
    answered. The two sources seeded here are narrow on purpose: the payload the
    gate already cleared when that draft was proposed, and the instruction the
    named staff member typed themselves. A value the approver supplies is their
    assertion, not the model's invention, and it cannot leave without their
    approval of the final text either way. Nothing the model wrote this turn is
    seeded, so a fabricated identifier is still refused.
    """
    if not session_id:
        return
    parts = [
        str(response.get("prior_subject") or ""),
        str(response.get("prior_text") or ""),
        instruction or "",
    ]
    text = "\n".join(p for p in parts if p)
    if not text:
        return
    try:
        from shared import provenance

        provenance.record_read(session_id, text)
    except Exception:  # noqa: BLE001 — seeding is best-effort; a failure only re-refuses
        logger.debug("hermes-smd-establishment: revision provenance not seeded", exc_info=True)


def _note_ops_resolved(session_id: str, proposal_id: str) -> None:
    """This turn recorded SMD's answer. Bounded, like every register here."""
    if not session_id:
        return
    _OPS_RESOLVED[session_id] = proposal_id
    _OPS_RESOLVED.move_to_end(session_id)
    while len(_OPS_RESOLVED) > _MAX_OPS_RESOLVED:
        _OPS_RESOLVED.popitem(last=False)
    _note_ops_closure_seen(session_id, proposal_id)


def _note_ops_closure_seen(session_id: str, proposal_id: str) -> None:
    """This seat has OBSERVED that an operations request has ended.

    The only writer of the permission :func:`_ops_closure_gate` reads, and it is
    written from a broker answer in both of its two callers -- a ``ops_resolve``
    that returned ok, and a row this seat fetched and found in a terminal state.
    Never from the model's account of either.
    """
    if not session_id or not proposal_id:
        return
    seen = _OPS_CLOSURE_SEEN.setdefault(session_id, set())
    seen.add(proposal_id)
    _OPS_CLOSURE_SEEN.move_to_end(session_id)
    while len(_OPS_CLOSURE_SEEN) > _MAX_OPS_CLOSURE_SEEN:
        _OPS_CLOSURE_SEEN.popitem(last=False)


def _ask_smd_for_a_plain_answer(row: dict[str, Any], answerer: str) -> tuple[bool, str]:
    """SMD replied but said neither word. Ask them for one, once.

    THE ALTERNATIVE IS THE OLD SILENCE IN A NEW PLACE (critique item 4). A reply
    the parser cannot read leaves the row open, and a row nobody notices sits
    there for seven days and then tells the requester their request lapsed --
    when in fact SMD answered it and this seat could not tell what they said.

    SENT ON AN EMPTY SESSION ID, deliberately, and it is the one place this
    feature steps around the taint register. The turn that reaches here is an
    inbound email from SMD, which is untrusted content like any other inbound,
    so the session is tainted and a send on it would be refused. What goes is a
    FIXED template, to an address the CONFIG authored on ``scope.ops_reply_from``,
    carrying nothing but the readback this seat itself composed and sent them
    earlier -- not one character of the message that arrived. That is exactly the
    sweeper's argument for the same value: the note is classified on the
    recipient alone, as an internal alert is.

    Returns ``(sent, reason)``. The broker mark is written by the CALLER and only
    after this returns sent, the ordering ``lapse_notified`` uses: a mark written
    first would trade a re-ask for a permanent silence.
    """
    proposal_id = str(row.get("proposal_id") or "")
    readback = str(row.get("readback") or "") or (
        f"[ops {proposal_id}] {str(row.get('text') or '')}"
    )
    requester = _normalize_address(row.get("instructed_by")) or "the person who asked"
    result = send_dispatch.dispatch(
        to=[answerer],
        subject=_OPS_ASK_UNPARSED_SUBJECT.format(proposal_id=proposal_id),
        text=_OPS_ASK_UNPARSED_BODY.format(
            proposal_id=proposal_id, readback=readback, requester=requester
        ),
        # The answerer is on scope.ops_reply_from, SMD's own addresses.
        anchor=None,
        lane=None,
        session_id="",
    )
    return bool(result.sent), str(result.reason or "")


def _ops_reply_note(
    session_id: str, sender: str, cfg: Any, user_message: Any
) -> tuple[str | None, bool]:
    """Did SMD just answer an operations request? Record it, and say so.

    THE RETURN HALF OF ss-console#2546. A person at the firm asked for a routine
    change, the seat emailed SMD with an ``[ops XXXX]`` tag, and this is where
    SMD's reply becomes an answer the person who asked will actually receive.

    THREE THINGS MUST LINE UP, and the shape is :func:`rule_confirm.resolve`'s on
    purpose:

    1. an ``[ops XXXXXXXX]`` tag ANYWHERE in the prompt -- subject line, quoted
       body, or SMD's own text. Anywhere, because the tag is what SMD is being
       asked to leave alone rather than to retype;
    2. a sender the config authored on ``scope.ops_reply_from``. THE TAG IS THE
       CAPABILITY and this list is the second half of it; a tag from anyone else
       is logged at WARNING and does nothing at all, so a near miss is visible in
       the ledger rather than silent;
    3. an answer this parser can read, in SMD's OWN text
       (:func:`rule_confirm.read_ops_reply`).

    IT RUNS ON A TAINTED SESSION AND FOR A SENDER WHO IS NOT AN ADMIN, and both
    are load-bearing rather than incidental. ``team@smd.services`` is on neither
    ``scope.admins`` nor ``scope.inbound_allow_from`` on either seat, and it must
    stay off both -- being able to answer a request the Operator itself raised is
    not inbound trust. Nothing here sends to the FIRM: the answer is written to
    the broker, and the sweeper mails the requester on its own senderless pass.

    Returns ``(note, resolved)``. ``resolved`` is True only when the broker
    actually took the answer, and it is what makes the caller skip the
    confirmation matcher: this message answered SMD's request, not the firm's.
    """
    if not isinstance(user_message, str) or not user_message.strip():
        return None, False
    tags = rule_confirm.find_tags(user_message, kinds=(rule_confirm.OPS_TAG_KIND,))
    if not tags:
        return None, False
    proposal_id = tags[0]
    if cfg is None or not cfg.sender_may_answer_ops(sender):
        # Loud, and it records nothing. A silent miss here looks identical to a
        # request nobody answered, which is the failure this whole issue is about.
        #
        # AND IT NOW SAYS SO OUT LOUD (ss-console#2546, live 2026-08-23T13:21Z).
        # The refusal held perfectly and the model then told the sender "the ops
        # request is closed on our end", because nothing in front of it said
        # otherwise: from where the model sat, an unlisted sender's answer and a
        # listed one's produced the same silence. The note is the instruction
        # half; :func:`_ops_closure_gate` is the half that holds when the
        # instruction does not.
        logger.warning(
            "hermes-smd-establishment: ops tag from unlisted sender (%s named %s); ignored",
            sender,
            proposal_id,
        )
        return _OPS_UNLISTED_ANSWERER_NOTE.format(proposal_id=proposal_id), False
    row = _fetch_row(proposal_id)
    if not row or not _is_ops_row(row):
        logger.info("hermes-smd-establishment: [ops %s] names nothing this seat holds", proposal_id)
        return None, False
    if str(row.get("state") or "open") != "open":
        logger.info("hermes-smd-establishment: [ops %s] was already answered", proposal_id)
        # The seat has READ the terminal state off the broker's own row, so a
        # reply that calls this request finished is telling the truth and the
        # closure gate must let it through.
        _note_ops_closure_seen(session_id, proposal_id)
        return _OPS_ALREADY_ANSWERED_NOTE.format(proposal_id=proposal_id), False
    reading = rule_confirm.read_ops_reply(user_message)
    if reading.verdict == rule_confirm.OPS_NONE:
        if row.get("ask_sent"):
            return _OPS_ALREADY_ASKED_NOTE.format(proposal_id=proposal_id), False
        sent, reason = _ask_smd_for_a_plain_answer(row, sender)
        if not sent:
            return (
                _OPS_ASK_NOT_SENT_NOTE.format(
                    proposal_id=proposal_id, reason=reason or "the send was refused"
                ),
                False,
            )
        try:
            _broker_request({"action": "ops_ask_sent", "proposal_id": proposal_id})
        except Exception:  # noqa: BLE001 -- the ask already went; a re-ask is bounded
            logger.warning(
                "hermes-smd-establishment: could not mark [ops %s] asked",
                proposal_id,
                exc_info=True,
            )
        return _OPS_ASKED_NOTE.format(proposal_id=proposal_id), False
    outcome = "done" if reading.verdict == rule_confirm.OPS_DONE else "declined"
    try:
        origin = SESSION_INBOUND_ORIGIN.get(session_id)
    except Exception:  # noqa: BLE001 -- an unresolvable origin loses one field
        origin = None
    try:
        response = _broker_request(
            {
                "action": "ops_resolve",
                "proposal_id": proposal_id,
                "outcome": outcome,
                "resolved_by": sender,
                "reason": reading.note or None,
                "source_ref": (origin.message_id if origin else "") or session_id or "reply",
            }
        )
    except Exception as exc:  # noqa: BLE001 -- an unreachable broker records nothing
        logger.warning(
            "hermes-smd-establishment: ops_resolve of %s failed", proposal_id, exc_info=True
        )
        return _OPS_NOT_RECORDED_NOTE.format(proposal_id=proposal_id, reason=str(exc)), False
    if not isinstance(response, dict) or not response.get("ok"):
        reason = str((response or {}).get("error") or "the broker refused the answer")
        logger.info("hermes-smd-establishment: ops_resolve of %s refused (%s)", proposal_id, reason)
        return _OPS_NOT_RECORDED_NOTE.format(proposal_id=proposal_id, reason=reason), False
    _note_ops_resolved(session_id, proposal_id)
    logger.info(
        "hermes-smd-establishment: [ops %s] answered %s by %s; the requester is told by the sweeper",
        proposal_id,
        outcome,
        sender,
    )
    return (
        _OPS_RECORDED_NOTE.format(
            proposal_id=proposal_id,
            outcome=outcome,
            requester=_normalize_address(response.get("instructed_by")) or "the person who asked",
        ),
        True,
    )


def _resolve_attributed_sender(session_id: str, sender_id: str, user_message: Any) -> str:
    """The verified person behind this turn — never a channel identity.

    THE ss#1941 SHAPE, AND WHY THIS EXISTS (ss#2222, live-caught 2026-08-10):
    on a webhook-dispatched turn ``sender_id`` is the ROUTE
    (``webhook:agentmail``), not the person, so classifying it against
    ``scope.admins`` asks "is this channel an admin?" — always no. An admin
    authored on the seat emailed a blessed corpus and was told "only the
    firm's Operator admins can establish firm-level voice/shape"; the
    possession ceremony was never reached, so no challenge was ever sent and
    the refusal named the wrong cause. Peer-memory hit this first (ss#1941)
    and the initiation plugin fixed it (overlay#230); establishment carried
    the same defect because nothing re-checked the other consumers.

    Mirrors ``hermes-smd-initiation._resolve_attributed_sender`` exactly.
    Preference order:

    1. The sender of the email that opened this session, looked up by the
       delivery Hermes ran the turn for (``shared.inbound.origin_of_turn``).
    2. Fall back to ``sender_id`` unchanged — a channel identity then simply
       fails the admin match and nothing is granted (fail-safe).
    """
    try:
        origin = origin_of_turn(session_id, user_message)
    except Exception:  # noqa: BLE001 — resolution must never break the hook
        origin = None
    if origin is not None and origin.sender_address:
        addr = origin.sender_address.strip().lower()
        if addr:
            return addr
    return str(sender_id)


def _reportable_outcome(row: dict[str, Any]) -> bool:
    """Has this act or operations request ENDED in a way its author has not been told?

    ``lapsed`` and ``declined`` for either, plus ``committed`` for an OPERATIONS
    row (ss-console#2546): ``ops_resolve`` with ``done`` stamps consumed_at and
    installed_at together, so SMD having made the change reads as ``committed``.
    A rule row is never news: the reply that recorded it said so.
    """
    state = str(row.get("state") or "open")
    if _is_ops_row(row):
        return state in ("lapsed", "declined", "committed")
    return _is_act_row(row) and state in ("lapsed", "declined")


def _report_ended(session_id: str, sender: str, rows: list[dict[str, Any]]) -> None:
    """Tell ``sender`` how anything of theirs ended that they have not heard about."""
    ended = [
        r
        for r in rows
        if _reportable_outcome(r)
        and not r.get("lapse_notified")
        and _normalize_address(r.get("instructed_by")) == sender
    ]
    if not ended:
        return
    try:
        _report_outstanding_outcomes(session_id, ended)
    except Exception:  # noqa: BLE001 -- a missed report must not cost a turn
        logger.debug("hermes-smd-establishment: outcome report failed", exc_info=True)


def _confirmation_note(
    session_id: str, sender: str, is_admin: bool, user_message: Any
) -> str | None:
    """Did this message answer an act held for a go-ahead? Inject the answer.

    The one seam where the message and the verified sender are both in hand.
    :mod:`shared.rule_confirm` decides; every verdict but a clean yes becomes a
    sentence telling the model what to do, which is always either "ask" or "do
    nothing" and is never "guess".

    The SAME broker round trip answers a second question (ss-console#2546): has
    anything of theirs ended without them being told. Terminal rows never reach
    the matcher, so a yes can never bind to an act that already lapsed.
    """
    if not isinstance(user_message, str):
        return None
    # Once: an email about something else after the question is not chased with it.
    asked_which = session_id in _ASKED_WHICH
    _ASKED_WHICH.pop(session_id, None)
    if not (
        asked_which
        or rule_confirm.find_tags(user_message, ("act",))
        or rule_confirm.read_own_text(user_message).affirmative
    ):
        return None
    rows = _fetch_pending(sender, is_admin, include_outcomes=True)
    acts = [r for r in rows if str(r.get("state") or "open") == "open" and _is_act_row(r)]
    _report_ended(session_id, sender, rows)
    # A withheld send carries no tag and cannot be named, but it is still
    # something outstanding, so a yes with nothing else open is answered about it.
    extra_open = 1 if PENDING_SEND.peek() is not None else 0
    verdict = rule_confirm.resolve(user_message, acts, is_admin, extra_open=extra_open)
    named = [r for r in acts if str(r.get("proposal_id")) in verdict.candidates]
    if verdict.kind == rule_confirm.CONFIRMED and named:
        proposal_id = str(verdict.proposal_id)
        return _act_confirmation_note(session_id, sender, is_admin, proposal_id, named[0])
    if verdict.kind == rule_confirm.DECLINED:
        return _DECLINED_NOTE.format(acts=_act_lines(named))
    if verdict.kind == rule_confirm.ASK:
        return _ask_note(session_id, sender, is_admin, verdict, named, bool(extra_open))
    if asked_which and acts and is_admin:
        return _ASK_WHICH_NOTE.format(acts=_act_lines(acts))
    return None


def _ask_note(
    session_id: str,
    sender: str,
    is_admin: bool,
    verdict: rule_confirm.Verdict,
    named: list[dict[str, Any]],
    withheld_send: bool,
) -> str | None:
    """The question an unclear answer gets, or who can answer when they cannot."""
    reason = verdict.reason or ""
    unnamed = reason == rule_confirm.ASK_NEEDS_TAG
    if named and not is_admin and (unnamed or reason == rule_confirm.ASK_NOT_THEIRS):
        # A "yes" to an act from somebody who is not an administrator. The matcher
        # refused to bind it; this says who can answer, and still writes nothing.
        proposal_id = str(named[0].get("proposal_id") or "")
        logger.info(
            "hermes-smd-establishment: act %s NOT confirmed (%s is not an admin)",
            proposal_id,
            sender,
        )
        return _ACT_NOT_ADMIN_NOTE.format(
            proposal_id=proposal_id, admins=_admin_names(_load_config())
        )
    if unnamed and len(named) == 1 and not withheld_send:
        return _single_outstanding_note(session_id, named[0])
    if unnamed or reason == rule_confirm.ASK_AMBIGUOUS:
        return _which_note(session_id, named, withheld_send)
    template = _ASK_NOTES.get(reason)
    if template is None:
        return None
    return template.format(candidates=", ".join(verdict.candidates), acts=_act_lines(named))


def _which_note(session_id: str, acts: list[dict[str, Any]], withheld_send: bool) -> str:
    """Ask which of ``acts`` they mean, and remember that the next email may say."""
    _ASKED_WHICH[session_id] = None
    _ASKED_WHICH.move_to_end(session_id)
    while len(_ASKED_WHICH) > _MAX_ASKED_WHICH:
        _ASKED_WHICH.popitem(last=False)
    lines = _act_lines(acts)
    if withheld_send:
        lines += f"\n{_WITHHELD_SEND_LINE}"
    return _ASK_WHICH_NOTE.format(acts=lines)


def _act_block(row: dict[str, Any]) -> str:
    """The act in the broker's own words under its tag, or ``""`` when it has none."""
    tag = f"[act {row.get('proposal_id')}]"
    readback = str(row.get("readback") or "").strip()
    if readback.startswith(tag):
        return readback
    text = str(row.get("text") or "").strip()
    return f"{tag} {text}" if text else ""


def _act_lines(acts: list[dict[str, Any]]) -> str:
    return "\n".join(block for block in map(_act_block, acts) if block)


def _single_outstanding_note(session_id: str, row: dict[str, Any]) -> str | None:
    """Put the one open act to an administrator again. Registers its block as
    owed, so the reply that asks must carry it verbatim."""
    readback = _act_block(row)
    if not readback:
        return None
    _remember_readback(session_id, readback)
    return _ASK_SINGLE_NOTE.format(readback=readback)


def on_pre_llm_call(**kwargs: Any) -> dict[str, str] | None:
    """Classify the turn's sender against ``scope.admins`` and stash it.

    Stashes on every SENDER-ATTRIBUTED turn, last-writer-wins: a mid-session
    non-admin message overwrites an earlier admin classification (the fail-safe
    direction — the session is now talking to someone who may not establish).
    A turn with no ``sender_id`` (cron, self-wake) leaves the stash untouched:
    the classification describes the person the session is talking to, and an
    unattributed turn is not a new person.

    Returns the establishment nudge on admin turns, ``None`` otherwise. On
    admin turns this is ALSO the possession-confirmation seam (ss#2164): the
    admin's reply to the challenge email arrives here as a routed inbound
    turn with their address as ``sender_id``, so a message carrying their
    live challenge code confirms mailbox possession, and the injected context
    tells the model so it acknowledges and proceeds.
    """
    try:
        session_id = kwargs.get("session_id")
        if not isinstance(session_id, str) or not session_id:
            return None
        raw_sender = kwargs.get("sender_id")
        if not raw_sender:
            return None
        # The person, not the route (ss#2222). Everything below — the admin
        # classification, the stash the pre_tool_call gate reads, the
        # possession confirmations, the per-person pointer — keys on this.
        sender_id = _resolve_attributed_sender(
            session_id, str(raw_sender), kwargs.get("user_message")
        )
        cfg = _load_config()
        is_admin = bool(cfg is not None and cfg.sender_is_admin(sender_id))
        # Revoke FIRST, before anything below can raise: a session whose
        # attributed sender is no longer the admin who began establishment must
        # not keep the read exemption for even one turn (fail closed).
        if not is_admin or _EXEMPT_OWNER.get(session_id) != str(sender_id):
            _revoke_read_exemption(session_id)
        _ADMIN_STASH[session_id] = {
            "sender": str(sender_id),
            "is_admin": is_admin,
            # What THIS person wrote in this message (2026-11-04): the one text
            # a rule proposed on a turn that also read outside mail may quote.
            "own_text": rule_confirm.requester_text(kwargs.get("user_message"), sender_id),
        }
        lines: list[str] = []
        if is_admin:
            # Firm-voice establishment reads the firm's own letters ACROSS
            # matters by design (ADR 0085), and the survey reads them BEFORE
            # anything is staged, so the READ-time matter-mixing fence
            # (shared/matter_gate.py) is lifted at turn start - but only when
            # this admin asked for establishment in their own words. An ordinary
            # admin turn keeps the fence. Once granted it holds across this
            # admin's later turns (the blessing turn says only "yes, those") and
            # is revoked above when anyone else speaks. The SEND-time fence is
            # untouched and establishment never sends.
            if _asks_for_establishment(kwargs.get("user_message")):
                _grant_read_exemption(session_id, str(sender_id))
            lines.append(_ADMIN_DOCUMENTS_LINE)
            if _maybe_confirm_possession(cfg, sender_id, kwargs.get("user_message")):
                lines.append(_POSSESSION_CONFIRMED_NOTE.format(sender=str(sender_id)))
        # The PERSON lane rides every attributed turn (overlay#170: an
        # unadvertised tool gets zero use) — any rostered person may author
        # their own preferences, and their possession reply confirms here too.
        if _maybe_confirm_person_possession(cfg, sender_id, kwargs.get("user_message")):
            # The PERSON note, not the admin one. Live on 2026-08-21 a rostered
            # non-admin answered their personal-preference challenge and was
            # told firm-level establishment was unlocked for them -- a promise
            # of authority they do not hold, from a ceremony that grants none.
            lines.append(_PERSON_POSSESSION_CONFIRMED_NOTE.format(sender=str(sender_id)))
        lines.extend(nudges.turn_nudges(sender_id))
        lines.append(_OPERATIONS_NUDGE)
        # ss-console#2546 (the operations half). BEFORE the confirmation
        # matcher, and the order is the point: a message carrying an [ops XXXX]
        # tag is SMD answering a request the Operator raised, not a person at
        # the firm answering a readback, and running it through ``resolve``
        # first would ask "which rule do you mean?" about a tag no rule holds.
        # ss ADR 0089. FIRST of the answer lanes: a message whose own text says
        # "[draft X] send / change: / cancel" is a staff member answering a draft
        # that would go out under their name. It must never fall through to the
        # rule matcher, where "change" reads as a qualifier and "cancel" as a
        # refusal of something else.
        send_as_note, send_as_handled = _send_as_reply_note(
            session_id, _normalize_address(sender_id), kwargs.get("user_message")
        )
        if send_as_note:
            lines.append(send_as_note)
        ops_note, ops_resolved = (
            (None, False)
            if send_as_handled
            else _ops_reply_note(session_id, sender_id, cfg, kwargs.get("user_message"))
        )
        if ops_note:
            lines.append(ops_note)
        if not (send_as_handled or ops_resolved):
            # ss-console#2529. Last, and after the nudge, because it is an
            # instruction about THIS message rather than a standing capability
            # note: when the person just answered a held act, what to do about it
            # is the most specific thing the model needs to know this turn.
            note = rules_by_hand.reply_for(
                session_id, kwargs.get("user_message"), lambda: _fetch_pending(sender_id, is_admin)
            ) or _confirmation_note(session_id, sender_id, is_admin, kwargs.get("user_message"))
            if note:
                lines.append(note)
        pointer = _person_pref_pointer(sender_id)
        if pointer:
            lines.append(pointer)
        return {"context": "\n\n".join(lines)}
    except Exception:  # noqa: BLE001 — hook callbacks must be exception-safe
        logger.warning(
            "hermes-smd-establishment: pre_llm_call raised; no stash written "
            "(the pre_tool_call gate fails closed on a missing stash)",
            exc_info=True,
        )
        # A turn this hook could not classify keeps no read exemption.
        try:
            session_id = kwargs.get("session_id")
            if isinstance(session_id, str) and session_id:
                _revoke_read_exemption(session_id)
        except Exception:  # noqa: BLE001
            logger.debug("hermes-smd-establishment: exemption revoke failed", exc_info=True)
        return None


#: Mirrors ``plugins/hermes-smd-reply/relay.py``'s ``_FAILED_STATUSES``. Copied
#: rather than imported because hyphenated plugin directories are not importable
#: module paths; the two must move together.
_FAILED_STATUSES: frozenset[str] = frozenset(
    {"error", "errored", "failed", "failure", "refused", "blocked", "denied"}
)


def _read_call_failed(status: Any, error_type: Any) -> bool:
    """True when the read POSITIVELY reported it produced no document."""
    if isinstance(status, str) and status.strip().lower() in _FAILED_STATUSES:
        return True
    return isinstance(error_type, str) and error_type.strip().lower() not in ("", "none", "null")


def on_post_tool_call(**kwargs: Any) -> None:
    """Hold the raw text of every connector document read (ss#2247).

    WHY THIS HOOK AND NOT ``transform_tool_result``: what lands in the store is
    the connector's raw text while the model still sees only the nonce-fenced
    wrap ``hermes-smd-inbound`` puts around it. That is a strict improvement on
    the path this replaces, which asked the model to retype content it had never
    seen unfenced. The fence is untouched.

    THE ORDERING IS NO LONGER AN INVARIANT (ss#2444, 2026-08-20). This docstring
    used to justify the choice with "``post_tool_call`` fires FIRST
    (docs/hook-surface.md §2, ordering invariant)". Hermes v0.20.4 inverted it:
    ``transform_tool_result`` now fires BEFORE ``post_tool_call``, so the fence
    is already applied when we get here and ``json.loads`` died at char 1 on
    every document read. The capture no longer depends on the order at all —
    :func:`shared.inbound.unwrap_inbound` peels a fence when there is one and
    passes the text through untouched when there is not, which is correct under
    both orders. Do not reintroduce an ordering assumption here.

    Observer only — ``post_tool_call`` returns are not interpreted, and this
    must never become a gate. Exception-safe: a capture miss costs one refused
    stage (recoverable, and the refusal says how), never the turn.
    """
    try:
        tool_name = kwargs.get("tool_name")
        connector = _CAPTURED_READ_TOOLS.get(tool_name) if isinstance(tool_name, str) else None
        if connector is None:
            return
        # Outcome kwargs are load-bearing, not telemetry (docs/hook-surface.md
        # §2): this hook fires for FAILED calls too, and recording an error
        # payload as a window would assemble garbage into a staged document.
        # Detection is POSITIVE-only, matching hermes-smd-reply's relay.py:152 —
        # an ALLOW-list of success words would silently disable capture the day
        # Hermes renames its status vocabulary, and the resulting refusal
        # ("no capture — read it again") would loop forever because re-reading
        # cannot fix it. Over-capturing degrades safely instead: an error result
        # carries no `text` key, so step 5 below drops it anyway.
        if _read_call_failed(kwargs.get("status"), kwargs.get("error_type")):
            return
        # Makes the plugin self-sufficient for session resolution rather than
        # depending on hermes-smd-trust having noted this session first.
        session_id = kwargs.get("session_id")
        provenance.note_session(session_id if isinstance(session_id, str) else None)

        raw = kwargs.get("result")
        if not isinstance(raw, str) or not raw:
            return
        payload = _unwrap_read_result(json.loads(unwrap_inbound(raw)))
        if not isinstance(payload, dict):
            return
        # The unsupported-type branch returns no `text` key at all; a document
        # that yielded nothing returns "" with total_chars 0, which IS recorded
        # so staging can say "drop it" instead of "read it again".
        if "text" not in payload:
            return
        args = kwargs.get("args")
        args = args if isinstance(args, dict) else {}
        # The RESULT echoes both ids and is more trustworthy than args, which
        # the model composed; args are the fallback.
        matter_id = payload.get("matterId") or payload.get("matter_id") or args.get("matter_id")
        document_id = (
            payload.get("fileId")
            or payload.get("file_id")
            or payload.get("document_id")
            or args.get("file_id")
            or args.get("document_id")
        )
        read_capture.record(
            connector,
            matter_id,
            document_id,
            session_id=session_id,
            name=payload.get("name") or payload.get("fileName"),
            offset=payload.get("offset", args.get("offset", 0)),
            text=payload.get("text"),
            total_chars=payload.get("total_chars", payload.get("totalChars")),
        )
    except Exception:  # noqa: BLE001 — hook callbacks must be exception-safe
        logger.warning(
            "hermes-smd-establishment: read capture failed; the stage will refuse "
            "and name the remedy",
            exc_info=True,
        )


def _unwrap_read_result(payload: Any) -> Any:
    """Peel the dispatcher envelopes off a ``post_tool_call`` result.

    Moved to :func:`shared.result_unwrap.peel_envelopes` (the audit plugin's
    outcome inference needs the same peel); kept as the name this plugin and
    its tests use.
    """
    return peel_envelopes(payload)


def _prepare_reference_stage(session_id: Any, args: dict[str, Any]) -> dict[str, Any] | None:
    """Assemble the document this stage names, or block with the reason why.

    THIS IS WHERE THE SESSION CHECK LIVES, and it lives here because this is the
    only establishment seam that sees a session AND can refuse. Tool handlers get
    no reliable ``session_id`` (overlay #141), so an assembly done in the handler
    could only ask "did ANY session read this document?" — and one session's read
    would then satisfy another session's stage, letting an establishment turn
    stage a document nobody in that conversation ever opened.

    On success the assembled bytes are stashed for :func:`_stage`; ``None`` is
    returned because a ``pre_tool_call`` return is interpreted ONLY as a block
    directive. Same write-here/read-there shape as ``_ADMIN_STASH``.
    """
    outcome = _plan_reference_stage(provenance.resolve_session(_as_session(session_id)), args)
    if isinstance(outcome, str):
        logger.info("hermes-smd-establishment: %s refused by reference staging", TOOL_STAGE)
        return {"action": "block", "message": outcome}
    if isinstance(outcome, tuple):
        source = _source_of(args)
        _remember_plan(
            read_capture.make_key(
                source.get("connector"), source.get("matter_id"), source.get("document_id")
            ),
            outcome,
        )
    return None


def _as_session(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _output_class_gate(output_class: Any) -> dict[str, Any] | None:
    """Refuse a spec aimed at a class the registry does not have.

    THE SEAT'S QUESTION, NOT THE BROKER'S, and the module header's "no validation
    beyond shape lives here" is not being broken by this. The broker validates
    that a slug is WELL-FORMED, which is all a component that cannot read the
    seat's contracts is entitled to check. Whether a well-formed slug NAMES
    something is a question about the registry, and the registry ships to the
    seat (see :mod:`shared.output_classes`).

    ABSENCE IS NOT CHECKED HERE. A firm spec with no class at all is refused by
    the broker's ``_require_class_slug``, and duplicating that refusal in the
    untrusted layer is exactly the drifting second schema the header warns about.
    Only a present value is tested.
    """
    if output_class is None or output_class == "":
        return None
    if is_output_class(output_class):
        return None
    logger.info(
        "hermes-smd-establishment: spec refused (output class %r is not in the registry)",
        output_class,
    )
    return {
        "action": "block",
        "message": _UNKNOWN_CLASS_MESSAGE.format(
            output_class=output_class, catalogue=output_class_catalogue()
        ),
    }


def on_pre_tool_call(**kwargs: Any) -> dict[str, Any] | None:
    """One hook, two predicates, one ceremony — every path fails closed.

    * FIRM predicate (``establish_stage_document``, and ``establish_submit``
      without ``scope: "person"``): the session's stashed classification must
      say admin; then, on an AgentMail-custody seat, the admin
      mailbox-possession ceremony (ss#2164; module docstring).
    * PERSON predicate (``establish_submit`` with ``scope: "person"``): the
      ``person`` argument must EXACTLY equal the stashed attributed sender —
      admin identity neither satisfies nor bypasses it; then the PERSON
      possession ceremony on AgentMail custody (same attack as the admin
      forgery, smaller blast radius — Captain-directed ruling 2026-08-02).
    * ``establish_status`` requires only that the session IS classified (a
      stash entry exists): a non-admin who established their own preferences
      must be able to poll their run. Run ids are broker-minted secrets known
      only to the submitting session.

    There is deliberately NO session-taint check — Captain decision 2026-08-02
    (see the module header): the establishment turn necessarily read connector
    content, so a taint gate would refuse every legitimate establishment.

    For every OTHER tool: the recipient lock — a call carrying a live
    challenge code may only ship to exactly the rostered address
    (:func:`_containment_gate`).

    A ``establish_stage_document`` that clears both gates then goes through
    :func:`_prepare_reference_stage`, which is where a connector document is
    resolved to the bytes the seat actually holds — after the authority checks,
    never before, so a non-admin still gets the refusal that names who can
    establish rather than one about document coverage.
    """
    tool_name = kwargs.get("tool_name")
    if tool_name == TOOL_OPERATIONS:
        # Attribution only. It writes nothing to the firm's records and reaches
        # only SMD's own desk, so what it needs is a verified person to record
        # the request against; the send itself is gated downstream exactly as a
        # composed one is.
        session_id = kwargs.get("session_id")
        entry = _ADMIN_STASH.get(session_id) if isinstance(session_id, str) else None
        if not entry or not _normalize_address(entry.get("sender")):
            return {"action": "block", "message": _OPERATIONS_NO_SENDER}
        return None
    if tool_name not in ESTABLISH_TOOLS:
        withheld = _containment_gate(tool_name, kwargs.get("args"))
        if withheld is not None:
            return withheld
        if isinstance(tool_name, str) and tool_name and _is_send_shaped(tool_name):
            # Every gate that can refuse a send runs BEFORE the readback gate,
            # which has a side effect: it clears the debt on delivery, and a debt
            # spent by a send that another gate then blocks is a debt the retry no
            # longer owes.
            # 2026-11-04: "still being prepared" with no job running.
            withheld = _work_underway_gate(kwargs.get("session_id"), tool_name, kwargs.get("args"))
            if withheld is not None:
                return withheld
            # ss-console#2546.
            withheld = _operations_gate(kwargs.get("session_id"), tool_name, kwargs.get("args"))
            if withheld is not None:
                return withheld
            # ss-console#2546, the false-closure half.
            withheld = _ops_closure_gate(kwargs.get("session_id"), tool_name, kwargs.get("args"))
            if withheld is not None:
                return withheld
            return _readback_gate(kwargs.get("session_id"), tool_name, kwargs.get("args"))
        return None
    try:
        session_id = kwargs.get("session_id")
        entry = _ADMIN_STASH.get(session_id) if isinstance(session_id, str) else None
        args = kwargs.get("args")
        args = args if isinstance(args, dict) else {}
        if tool_name == TOOL_PROPOSE:
            # Anyone on the staff may state a rule. The tool itself checks that
            # the sender is known and that the words are theirs
            # (shared.stated_rules), and answers rather than blocks when not.
            return None
        if tool_name == TOOL_SUBMIT:
            if args.get("proposal_id") or args.get("scope") == "firm_adjust":
                return {"action": "block", "message": _SUBMIT_RULE_MESSAGE}
            # ss-console#2546 follow-up. BEFORE the scope branches, because the
            # class is wrong or right whichever scope the submit names.
            refused = _output_class_gate(args.get("output_class"))
            if refused is not None:
                return refused
        if tool_name == TOOL_SUBMIT and args.get("scope") == "person":
            subject = _normalize_address(args.get("person"))
            sender = _normalize_address(entry.get("sender")) if entry else ""
            if subject and sender and subject == sender:
                return _person_possession_gate(sender, tool_name)
            logger.info(
                "hermes-smd-establishment: person-scoped submit refused "
                "(subject does not match the attributed sender)"
            )
            return {"action": "block", "message": _PERSON_MISMATCH_MESSAGE}
        if tool_name == TOOL_STATUS:
            if entry is not None:
                return None
        elif entry is not None and entry.get("is_admin") is True:
            withheld = _possession_gate(str(entry.get("sender") or ""), tool_name)
            if withheld is not None:
                return withheld
            # A firm establishment tool cleared its admin gate: establishment is
            # underway in this session, so its cross-matter reads are the job.
            if isinstance(session_id, str):
                _grant_read_exemption(session_id, str(entry.get("sender") or ""))
            if tool_name == TOOL_STAGE:
                return _prepare_reference_stage(session_id, args)
            return None
    except Exception:  # noqa: BLE001 — an unresolvable stash refuses
        logger.exception("hermes-smd-establishment: admin stash unreadable; refusing")
    logger.info(
        "hermes-smd-establishment: %s refused (session not admin-classed)",
        tool_name,
    )
    return {"action": "block", "message": _REFUSAL_MESSAGE}


def register(ctx: Any) -> None:
    """Register the establishment tools, the admin gate, and the nudge."""
    stated_tools.register(ctx)
    register_wrapped_tool(
        ctx,
        name=TOOL_STAGE,
        toolset="establishment",
        schema=_STAGE_SCHEMA,
        handler=_stage,
        requires_env=[_SOCKET_ENV],
        description=_STAGE_DESCRIPTION,
        emoji="",
    )
    register_wrapped_tool(
        ctx,
        name=TOOL_PROPOSE,
        toolset="establishment",
        handler=_propose,
        requires_env=[_SOCKET_ENV],
        schema=stated_tools.PROPOSE_SCHEMA,
        description=stated_tools.PROPOSE_DESCRIPTION,
        emoji="",
    )
    register_wrapped_tool(
        ctx,
        name=TOOL_SUBMIT,
        toolset="establishment",
        schema=_SUBMIT_SCHEMA,
        handler=_submit,
        requires_env=[_SOCKET_ENV],
        description=_SUBMIT_DESCRIPTION,
        emoji="",
    )
    register_wrapped_tool(
        ctx,
        name=TOOL_STATUS,
        toolset="establishment",
        schema=_STATUS_SCHEMA,
        handler=_status,
        requires_env=[_SOCKET_ENV],
        description=_STATUS_DESCRIPTION,
        emoji="",
    )
    register_wrapped_tool(
        ctx,
        name=TOOL_OPERATIONS,
        toolset="establishment",
        schema=_OPERATIONS_TOOL_SCHEMA,
        handler=_operations_request,
        requires_env=[_SOCKET_ENV],
        description=_OPERATIONS_TOOL_DESCRIPTION,
        emoji="",
    )
    ctx.register_hook("pre_tool_call", on_pre_tool_call)
    ctx.register_hook("pre_llm_call", on_pre_llm_call)
    ctx.register_hook("post_tool_call", on_post_tool_call)
    # ss-console#2546. An act nobody answers has to lapse and be reported even
    # when nobody is talking to the seat, and A&P's crons are all off, so the
    # trigger cannot be a scheduled routine. One daemon thread, the
    # hermes-smd-reply sweeper shape, started unconditionally and no-op on a
    # seat with nothing outstanding.
    start_lapse_sweeper()
    logger.info(
        "hermes-smd-establishment registered %s + admin gate + nudge + read capture",
        ", ".join(ESTABLISH_TOOLS),
    )


__all__ = [
    "ESTABLISH_TOOLS",
    "start_lapse_sweeper",
    "TOOL_OPERATIONS",
    "SPEC_PROPERTIES",
    "TOOL_PROPOSE",
    "TOOL_STAGE",
    "TOOL_STATUS",
    "TOOL_SUBMIT",
    "on_post_tool_call",
    "on_pre_llm_call",
    "on_pre_tool_call",
    "register",
]
