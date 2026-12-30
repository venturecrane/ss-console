/**
 * Client-language allowlist for Operator activity (portal IA rebuild,
 * Captain decision 7, 2026-07-07): clients see curated human-language
 * summaries only. Raw runtime vocabulary ("INVARIANT_VIOLATION",
 * "LLM_TURN_COMPLETED") never renders on a client surface.
 *
 * Every raw action string is either MAPPED (has authored client copy) or
 * SUPPRESSED (renders nothing, with a written reason). The exhaustiveness test in
 * activity-language.test.ts asserts that every member of
 * AUDIT_ACTION_TYPES appears in exactly one of the two sets, so a new
 * writer-side action forces a deliberate client-language decision at
 * merge time.
 *
 * THE THIRD STATE (ss#2316). An action string that is in NEITHER set is
 * UNDECLARED. It renders nothing, exactly like a suppressed one, which is the
 * hazard: "we decided the client should not see this" and "nobody added it" look
 * identical on the feed. Undeclared is therefore a defect state, not a design
 * state, and {@link activityDisposition} names it so callers and tests can tell
 * the three apart. It stays non-rendering because the alternative is inventing
 * client-facing copy, which the venture forbids outright.
 *
 * An earlier version of this comment cited LLM_TURN_COMPLETED as an example of a
 * type "beyond the enum" that the absent-key rule suppressed implicitly. Both
 * halves stopped being true on 2026-08-02: #2122 added it to AUDIT_ACTION_TYPES
 * and suppressed it explicitly below. As of ss#2316, every action type the
 * overlay runtime is known to emit is declared and dispositioned; the guard that
 * keeps it that way is tests/activity-language-producers.test.ts.
 *
 * Copy rules: authored template sentences describing SHIPPED system
 * behavior only; entry.skill / entry.target / entry.reason are real data
 * and may be interpolated; nothing is invented (anti-fabrication policy).
 * The raw SCREAMING_SNAKE vocabulary never reaches a client surface; this
 * module is the only client-facing renderer of an audit action.
 */

import { LANE_SKILL, currentAction } from '../../operator/work-kinds.generated'
import type { AuditEntry } from './audit'
import { STATED_PREFERENCE_LINE, isStatedInRevision } from './stated-preference'

export interface ClientActivityCategory {
  /** Stable filter value used in URLs. */
  key: string
  /** Human label for the filter control. */
  label: string
  /** Actions this bucket absorbs, by the names they have now. */
  actions: readonly string[]
}

/**
 * History of a retired lane, for display only. The case file manager lane
 * (casefile) was retired on 2026-12-09, removal not migration: nothing writes
 * these action types any more (they are not in AUDIT_ACTION_TYPES), but the
 * rows it wrote stay on the seat's ledger, and removing the lane does not
 * remove the firm's record of what it did. Frozen and read-only: the words it
 * showed before, so an old row still reads as it did.
 */
const RETIRED_LANE_LANGUAGE: Readonly<Record<string, (entry: AuditEntry) => string>> =
  Object.freeze({
    CASEFILE_TASK_SUBMITTED: () => 'Started bringing case files up to date',
    CASEFILE_TASK_RUNNING: () => 'Is bringing case files up to date',
    CASEFILE_TASK_HELD: () => 'Paused bringing case files up to date and surfaced why',
    CASEFILE_TASK_DELIVERED: () => 'Filed a current File Status in each case file',
    CASEFILE_TASK_FAILED: () => 'Could not finish bringing case files up to date',
    CASEFILE_TASK_RESUME_REQUESTED: () => 'Was asked to resume bringing case files up to date',
    CASEFILE_LINES_PROPOSED: () => 'Sent numbered case file changes for your approval',
    CASEFILE_APPLY_SUBMITTED: () => 'Started making the case file changes you approved',
  })

export const CLIENT_ACTIVITY_CATEGORIES: readonly ClientActivityCategory[] = [
  {
    key: 'drafts',
    label: 'Drafts and replies',
    actions: [
      'DRAFT_CREATED',
      'DRAFT_APPROVED',
      'DRAFT_REJECTED',
      'DRAFT_EXPIRED',
      'REPLY_SENT',
      'REPLY_HELD',
      'REPLY_FAILED',
      'CONFIRM_SEND_DISPATCHED',
      'CONFIRM_SEND_FAILED',
      'SEND_AS_PROPOSED',
      'SEND_AS_REVISED',
      'SEND_AS_CANCELLED',
      'SEND_AS_SENT',
      'SEND_AS_FAILED',
      'SEND_AS_REFUSED',
      'SEND_AS_REPLY_NOTICED',
    ],
  },
  {
    key: 'escalations',
    label: 'Escalations',
    actions: ['ESCALATION_FIRED', 'ESCALATION_ACKNOWLEDGED'],
  },
  {
    key: 'status',
    label: 'Operator status',
    actions: ['AGENT_STOPPED', 'AGENT_RESUMED'],
  },
  {
    key: 'access',
    label: 'Team and access',
    actions: ['PORTAL_LOGIN', 'TEAM_ROLE_GRANTED', 'TEAM_ROLE_REVOKED', 'TEAM_INVITE_SENT'],
  },
  {
    key: 'configuration',
    label: 'Configuration',
    actions: [
      'SKILL_ENABLED',
      'SKILL_DISABLED',
      'ROUTINE_ENABLED',
      'ROUTINE_DISABLED',
      'TRUST_PROMOTED',
      'TRUST_DEMOTED',
      'PERMISSION_CHANGED',
      'SCOPE_CHANGED',
      'CONFIG_CHANGE_SUBMITTED',
      'CONFIG_CHANGE_REJECTED',
      'OUTPUT_SPEC_AUTHORED',
      'OUTPUT_SPEC_REJECTED',
      'CORRECTION_PROPOSED',
      'RULE_PROPOSED',
      'RULE_REQUEST_NOTIFIED',
      'RULE_DECLINED',
      'RULE_LAPSED',
      'ESTABLISHMENT_SUBMITTED',
      'ESTABLISHMENT_RESULT',
      'ACT_PROPOSED',
      'ACT_COMMITTED',
      'ACT_DECLINED',
      'OPS_REQUEST_RECORDED',
      'OPS_REQUEST_RESOLVED',
      'OPS_REQUEST_LAPSED',
      'OPS_REQUEST_CLOSED_BY_SMD',
      'RULE_CLOSED_BY_SMD',
      'RULE_RECORDED_BY_SMD',
      'TASK_STARTED',
      'TASK_FILED',
      'MEDCHRON_TASK_SUBMITTED',
      'MEDCHRON_TASK_RUNNING',
      'MEDCHRON_TASK_HELD',
      'MEDCHRON_TASK_DELIVERED',
      'MEDCHRON_TASK_FAILED',
      'REPLY_BINDING',
      'DEMAND_TASK_SUBMITTED',
      'DEMAND_TASK_RUNNING',
      'DEMAND_TASK_HELD',
      'DEMAND_TASK_DELIVERED',
      'DEMAND_TASK_FAILED',
      'DEMAND_TASK_RESUME_REQUESTED',
      'DRAFTING_TASK_SUBMITTED',
      'DRAFTING_TASK_RUNNING',
      'DRAFTING_TASK_HELD',
      'DRAFTING_TASK_DELIVERED',
      'DRAFTING_TASK_FAILED',
      'DRAFTING_TASK_RESUME_REQUESTED',
      'DRAFTING_TASK_REQUEST_ADDED',
      'LIBRARY_SETUP_SUBMITTED',
      'LIBRARY_SETUP_DELIVERED',
      'LIBRARY_SETUP_CHOSEN',
      'LIBRARY_SETUP_ACCEPTED',
      'LIBRARY_SETUP_HELD',
      'LIBRARY_SETUP_FAILED',
      'LITIGATION_TASK_SUBMITTED',
      'LITIGATION_TASK_RUNNING',
      'LITIGATION_TASK_HELD',
      'LITIGATION_TASK_DELIVERED',
      'LITIGATION_TASK_FAILED',
      'LITIGATION_TASK_RESUME_REQUESTED',
      ...Object.keys(RETIRED_LANE_LANGUAGE),
      'NEGOTIATION_TASK_SUBMITTED',
      'NEGOTIATION_TASK_RUNNING',
      'NEGOTIATION_TASK_DELIVERED',
      'NEGOTIATION_TASK_FAILED',
      'NEGOTIATION_TASK_RESUME_REQUESTED',
      'NOTE_TASK_RECORDED',
      'CASEWORK_APPROVED',
      'CASEWORK_HELD',
      'CASEWORK_CLOSED_BY_RECORD',
    ],
  },
  {
    key: 'connections',
    label: 'Client systems',
    actions: [
      'CONNECTOR_BOUND',
      'CONNECTOR_UNBOUND',
      'CONNECTOR_AUTH_EXPIRED',
      'CONNECTOR_AUTH_RESTORED',
      'CONNECTOR_RECONSENT_REQUESTED',
    ],
  },
  {
    key: 'compliance',
    label: 'Compliance',
    actions: ['COMPLIANCE_PACKET_EXPORTED', 'COMPLIANCE_RECORD_EXPORTED'],
  },
] as const

/**
 * Raw actions that deliberately render NOTHING on client surfaces, each with the
 * reason it is withheld (ss#2316).
 *
 * This was a bare `Set` of 43 strings under one blanket header. That made the
 * membership explicit but not the DECISION: for most entries there was no record
 * of why a client should not see it, so a deliberate withholding could not be
 * told apart from an oversight, and neither could be reviewed. Every entry now
 * carries a reason, and a test asserts none is empty.
 *
 * Reasons are engineering rationale for a reviewer, not client-facing copy.
 * Nothing here is rendered anywhere.
 *
 * Four grounds recur, and each entry names which one applies:
 *   TELEMETRY   volume-scaled machine bookkeeping; one row per tool call, turn,
 *               or route. Not an act the client asked for or would recognize.
 *   INSTRUMENT  a gate's own measurement. It fires on the ORDINARY case, so
 *               surfacing it reads as a near-miss on routine work. The honest
 *               client-facing event is the one where the gate actually held
 *               something, and that event is separately mapped.
 *   INTERNAL    our operations on our own infrastructure. Real, but ours.
 *   NEEDS COPY  plausibly client-visible, blocked only on authored wording.
 *               Tracked in ss#2320; these are the promotion candidates.
 */
export const SUPPRESSED_ACTION_REASONS: Readonly<Record<string, string>> = {
  // --- INSTRUMENT: safety_substrate gates measuring their own routine work ---
  INVARIANT_VIOLATION:
    'INSTRUMENT. Substrate invariant tripped, including every WARN/SOFT_STOP transition. Ours to act on, and a client cannot repair it.',
  INVARIANT_BOOT_CHECK_FAILED:
    'INSTRUMENT. Boot-time binding mismatch on the Machine. A provisioning fault, not an act taken on the client behalf.',
  FABRICATION_FILTER_TRIGGERED:
    'INSTRUMENT. The fabrication filter ran at skill-output time. The client-facing event is the draft that resulted, already mapped.',
  IDENTIFIER_UNVERIFIED:
    'INSTRUMENT. The identifier gate is report-only and non-blocking, so a row here means nothing changed for the client.',
  VOICE_GATE_TRIGGERED:
    'INSTRUMENT. Report-only voice-gate signal, fires on ordinary drafting turns.',
  VOICE_GATE_PASSED: 'INSTRUMENT. The gate passing is the unremarkable case, by design.',
  VOICE_GATE_NEAR_PASS:
    'INSTRUMENT. Internal scoring band used to tune the gate, not a client event.',
  VOICE_GATE_FAILED:
    'INSTRUMENT. A failed voice gate routes the work to a draft; that draft is the mapped, client-visible event.',
  SPEC_GATE_TRIGGERED:
    'INSTRUMENT. Output failed the client-authored format spec and was rerouted. The reroute surfaces through the draft, already mapped.',
  // ss#2167. Kept verbatim from the original annotation: the gate fires on the
  // ordinary case (the matter party list simply was not read that turn), so a
  // line here would read like a near-miss on most replies the firm sees. The
  // honest client-facing event is the one where we DID hold something, which is
  // REPLY_HELD. Promote only if the measurement shows these rows mean something
  // a client should act on.
  MATTER_UNRESOLVED:
    'INSTRUMENT. The outbound matter-identity gate could neither confirm nor deny party membership. Fires on the ordinary case; REPLY_HELD is the honest client-facing event.',

  // --- TELEMETRY: per-call, per-turn, per-route machine bookkeeping ---------
  TOOL_CALL_COMPLETED:
    'TELEMETRY. One row per tool invocation; the highest-volume type on both seats (about 69 percent of pilot rows, live-probed 2026-08-02).',
  LLM_TURN_COMPLETED: 'TELEMETRY. One row per completed agent turn. Machine bookkeeping.',
  WEBHOOK_ROUTED: 'TELEMETRY. One row per inbound webhook routed to a skill.',
  WEBHOOK_SUPPRESSED:
    'TELEMETRY. One row per suppressed inbound. Nothing reached the Operator, so nothing happened for the client to read.',
  BROKER_DECISION_ALLOWED:
    'TELEMETRY. Capability-broker decision row written before a mediated-connector grant is redeemed.',
  BROKER_EXECUTED: 'TELEMETRY. Capability-broker execution row paired with a signed receipt.',
  INBOUND_RECEIVED:
    'TELEMETRY. One row per untrusted inbound item as it lands in quarantine (ADR 0027). Arrival is not yet an act.',
  SUBAGENT_STOPPED: 'TELEMETRY. One row per child subagent completion (ADR 0021).',
  SUBAGENT_INCOMPLETE:
    'TELEMETRY. The parent skill refused to assemble an incomplete draft. Internal composition detail.',
  // #2253, the wake half of the cron gate. Both wake types are gate telemetry:
  // "the Operator scheduler decided to run" is not an act the client performed
  // or asked about.
  SUPPRESSED_WAKE: 'TELEMETRY. A gated cron declined to wake. Scheduler bookkeeping.',
  EMITTED_WAKE: 'TELEMETRY. A gated cron woke. Scheduler bookkeeping.',

  // --- INTERNAL: our operations on our own infrastructure -------------------
  MEDCHRON_ALLOWANCE_CREDITED:
    'INTERNAL. SMD waived pages from the cycle page allowance; a billing record. The firm sees the result in its used and remaining pages, not a feed row with no authored wording.',
  DELIVERY_PROOF_FAILED:
    'INTERNAL. Proven delivery: a job whose delivery could not be proven (its review held it, its read-back failed, or the requester reply was not seen in Sent Items). It pages SMD to act; the job itself shows on this feed through its own held or failed line.',
  DELIVERY_PROVEN:
    'INTERNAL. Proven delivery: the evidence a delivered job rests on (files re-read by id, size and hash; the review status and its cost). The filing shows on this feed through its own line: the task’s delivered line, or for a request handed to the firm’s workspace its filed line (TASK_FILED).',
  DELIVERY_CORRECTED:
    'INTERNAL. SMD recorded that a file a request delivered was corrected on the matter, by file id and hash, so a later note and the next request use the corrected one. The save itself is on the audit record as a Smokeball write.',
  HAND_FILING_NONE:
    'INTERNAL. SMD recorded that a drafting job it stopped gets no hand filing (withdrawn, answered by email, or redone by the Operator as a new job). A record for SMD; the job shows on this feed through its own line.',
  // Invite-code enrollment (ADR 0106): guide seats only, which are SMD's own.
  SENDER_ENROLLMENT_ATTEMPT:
    'INTERNAL. An invite-code attempt on a guide seat, accepted or refused, with its outcome. Guide seats are SMD-run seats with no client feed; the welcome itself shows through its sent line. Complete in the audit record.',
  SENDER_ENROLLMENT_CODE_ISSUED:
    "INTERNAL. An invite code sent to a guide seat's administrator, by id and terms. The message itself shows through its sent line. Complete in the audit record.",
  PREFERENCE_PURGED:
    "INTERNAL. A rule recorded from a person's own words was removed: they or an administrator took it back by email, or SMD removed it when the firm asked or the attorney left. Kept on the audit record.",
  RULE_RETIRED_BY_SMD:
    'INTERNAL. SMD took out a copy of a firm rule that was stored twice; the rule itself stays, so nothing the firm stated changed. Kept on the audit record.',
  // Record-before-send (2026-10-20), the email twin of SMOKEBALL_WRITE.
  ACT_NOT_DONE:
    'INTERNAL. An approved act that was started and is known not to have happened; it is open for another yes, and the person was told in the reply. Kept on the audit record.',
  CONFIRM_SEND_INTENT:
    'INTERNAL. Written before every message the Operator sends and every approved act it runs, so neither can happen without a record. The message or act itself shows on this feed through its own line; an intent alone is one in flight, or one SMD is paged to look at. Complete in the audit record and its export.',
  SMOKEBALL_WRITE:
    'INTERNAL. Every write to the firm’s Smokeball is recorded twice (intent before it is sent, result after), by the Operator or SMD. A raw intent/result pair would show a refused write as a change. Documents filed for a request show on this feed through its delivered or filed line; a write that has no line of its own is on the audit record only. Complete in the audit record and its export.',
  MEMORY_RULE_ADDED:
    'INTERNAL. Memory rules live in the per-customer store on the Machine; the portal teach-a-rule producer was removed per ADR 0052.',
  MEMORY_RULE_EDITED: 'INTERNAL. Machine-side memory store edit; no client-initiated producer.',
  MEMORY_RULE_DELETED: 'INTERNAL. Machine-side memory store delete; no client-initiated producer.',
  CONNECTOR_TOKEN_REFRESHED:
    'INTERNAL. Routine Machine-local credential refresh. The client-visible connector events are bind, unbind, expiry and restore, all mapped.',
  CONNECTOR_HEALTH_PROBE_FAILED:
    'INTERNAL. A single probe failure is not an outage; sustained failure surfaces as CONNECTOR_AUTH_EXPIRED, which is mapped.',
  AGENT_SKILL_CREATED:
    'INTERNAL. Agent-authored skill created at runtime (ADR 0017). The client sees skills through the settings surface, not as feed events.',
  AGENT_SKILL_REMOVED: 'INTERNAL. Agent-authored skill removed at runtime (ADR 0017).',
  CUSTOMER_YAML_SYNCED:
    'INTERNAL. The config sidecar applied an R2-source customer.yaml change (ADR 0019). Client-initiated config changes surface as CONFIG_CHANGE_SUBMITTED, which is mapped.',
  CUSTOMER_YAML_STRUCTURAL_CHANGE_DEFERRED:
    'INTERNAL. The sidecar deferred a structural change for Captain re-provision (ADR 0019).',
  CONFIG_WRITE:
    'INTERNAL. One row per live customer.yaml apply. Digests carry provenance, never content.',
  HONCHO_CONCLUSION_DISMISSED:
    'INTERNAL. Captain dismissed a memory-mirror conclusion in the admin console (ADR 0016). An admin action on our tooling.',
  RBAC_EVENT:
    'INTERNAL. Access-control bookkeeping. Produced since ss#2429 by the overlay corrections plugin: a refusal row (subAction correction_capture_refused) when a non-admin message would have installed a standing correction. Suppressed from the client feed; the portal RBAC writer (rbac-audit.ts) remains gated on #821/#891.',
  DECOMMISSION_INITIATED: 'INTERNAL. Decommission pipeline boundary, run by us.',
  DECOMMISSION_DRAIN_COMPLETE: 'INTERNAL. Decommission pipeline boundary, run by us.',
  DECOMMISSION_STEP_BEGIN: 'INTERNAL. Per-step decommission marker for the compliance trail.',
  DECOMMISSION_STEP_COMPLETE: 'INTERNAL. Per-step decommission marker for the compliance trail.',
  DECOMMISSION_STEP_FAILED: 'INTERNAL. Per-step decommission marker for the compliance trail.',
  DECOMMISSION_FINAL: 'INTERNAL. Decommission pipeline boundary, run by us.',
  DRAFTING_TASK_PROGRESS:
    'INSTRUMENT. A running drafting job moved a stage or a files-pulled count, for SMD to tell a long pull from a stuck one. The firm sees the job start and finish, already mapped.',
  MEDCHRON_TASK_RELEASED:
    'INTERNAL. The firm’s workspace handed a chronology it took back to the wait for its kind of job. The firm sees the job’s own started and finished lines, already mapped; a second "started" line here is what this row replaced.',
  NEGOTIATION_TASK_RELEASED:
    'INTERNAL. The firm’s workspace handed a check for new offers it took back to the wait for its kind of job. The firm sees the check’s own started and finished lines, already mapped; a second "started" line here is what this row replaced.',
  NEGOTIATION_TASK_KIND_HELD:
    'INTERNAL. The wait note on a check for new offers that has not started yet. The firm sees the check’s own started line, already mapped.',
  NEGOTIATION_TASK_PROGRESS:
    'INSTRUMENT. A check for new offers the firm’s workspace runs moved a stage or its cost so far, for SMD to tell a long check from a stuck one. The firm sees the check start and finish, already mapped.',
  MEDCHRON_COVERAGE_BACKFILLED:
    'INTERNAL. SMD recorded what a chronology delivered before coverage was kept covers. Bookkeeping on our record of the job, not an act on the matter.',
  MEDCHRON_UNITS_BACKFILLED:
    'INTERNAL. SMD kept an older chronology job’s count of document units. Bookkeeping on our record of the job.',
  MEDCHRON_COVERAGE_RECOMPUTED:
    'INTERNAL. SMD recomputed a delivered chronology’s coverage record. Bookkeeping on our record of the job.',
  MEDCHRON_TASK_KIND_HELD:
    'INSTRUMENT. A waiting chronology is held until its kind of job is proven on the seat (or that hold cleared), recorded so SMD’s miss collector and the work runner’s pickup read it. The firm sees the job’s own started and finished lines, already mapped; a second "started" line here is what this row replaced.',
  MEDCHRON_DELIVERY_ADDED:
    'INTERNAL. SMD added files by hand to a chronology already delivered (its missing exhibits), kept on our record of that delivery. The firm sees the job’s own finished line, already mapped; a second "delivered" line here is what this row replaced.',
  MEDCHRON_TASK_PROGRESS:
    'INSTRUMENT. A chronology the firm’s workspace runs recorded its cost so far, a wait on SMD’s approval of pages past the allowance, or that approval. The firm sees the job’s one "Is building" line and its finished line, already mapped.',
  DEMAND_TASK_RELEASED:
    'INTERNAL. The firm’s workspace handed a gap audit and draft demand it took back to the wait for its kind of job. A second "started" line here is what this row replaced.',
  DEMAND_TASK_KIND_HELD:
    'INTERNAL. The wait note on a gap audit and draft demand that has not started yet. The firm sees the job’s own started line, already mapped.',
  DEMAND_TASK_PROGRESS:
    'INSTRUMENT. A gap audit and draft demand the firm’s workspace runs moved a stage or its cost so far, for SMD to tell a long run from a stuck one.',
  LITIGATION_TASK_RELEASED:
    'INTERNAL. The firm’s workspace handed a litigation status list it took back to the wait for its kind of job. A second "started" line here is what this row replaced.',
  LITIGATION_TASK_KIND_HELD:
    'INTERNAL. The wait note on a litigation status list that has not started yet. The firm sees the job’s own started line, already mapped.',
  LITIGATION_TASK_PROGRESS:
    'INSTRUMENT. A litigation status list the firm’s workspace runs moved a stage or its cost so far, for SMD to tell a long run from a stuck one.',
  DRAFTING_TASK_KIND_HELD:
    'INSTRUMENT. A queued drafting job is held until its kind of job is proven on the seat, recorded so SMD’s miss collector counts the hold. Kept off this feed, and written with no matter, so the firm’s per-matter audit record and its export do not list it; the firm sees the job’s own submitted and finished lines, already mapped.',
}

/**
 * Raw actions that render nothing. Derived from {@link SUPPRESSED_ACTION_REASONS}
 * so membership and rationale cannot drift apart. Kept as a `Set` for callers.
 */
export const SUPPRESSED_ACTIONS: ReadonlySet<string> = new Set(
  Object.keys(SUPPRESSED_ACTION_REASONS)
)

type SummaryBuilder = (entry: AuditEntry) => string

const withSkill = (base: string) => (entry: AuditEntry) =>
  entry.skill ? `${base}: ${entry.skill}` : base

/**
 * The line a kind of work's own entry has, for an entry that names its kind only
 * by its skill: `ending` is that entry's (SUBMITTED, DELIVERED). A kind with no
 * such line, several kinds, or none reads as `general`.
 */
const wordsOfItsKind =
  (ending: string, general: string): SummaryBuilder =>
  (entry) => {
    const kind = Object.entries(LANE_SKILL).find(([, skill]) => skill === entry.skill)?.[0]
    const words = kind && wordingFor(`${kind.toUpperCase()}_TASK_${ending}`)
    return words ? words(entry) : general
  }

const CLIENT_LANGUAGE: Record<string, SummaryBuilder> = {
  ...RETIRED_LANE_LANGUAGE,
  DRAFT_CREATED: withSkill('Prepared a draft for your review'),
  DRAFT_APPROVED: () => 'A draft was approved and sent',
  DRAFT_REJECTED: () => 'A draft was declined',
  DRAFT_EXPIRED: () => 'A draft expired without review',
  REPLY_SENT: () => 'Replied to a message',
  REPLY_HELD: () => 'Held a reply for your review',
  // ss#2320, Captain-approved 2026-08-12. A client who sees REPLY_SENT and
  // REPLY_HELD but not REPLY_FAILED is shown a filtered version of their own
  // operation, and eventually notices a reply that never arrived with no record
  // of the attempt. Past tense, and deliberately no promise of a retry: the
  // system does not retry these, and copy implying it would is an uncontracted
  // outbound commitment (Pattern A).
  REPLY_FAILED: () => 'A reply could not be sent',
  CONFIRM_SEND_DISPATCHED: () => 'Sent a confirmed message',
  CONFIRM_SEND_FAILED: () => 'A confirmed message could not be sent',
  // ADR 0089. Written from the firm's side: what happened to the draft, never
  // which verb ran.
  SEND_AS_PROPOSED: () => 'Drafted an email for a staff member to approve',
  SEND_AS_REVISED: () => 'A staff member asked for changes to a draft email',
  SEND_AS_CANCELLED: () => 'A draft email was cancelled; nothing was sent',
  SEND_AS_SENT: () => 'Sent an email a staff member approved, from their address',
  SEND_AS_FAILED: () => 'An approved email could not be sent',
  SEND_AS_REFUSED: () => 'Declined to send a draft email',
  SEND_AS_REPLY_NOTICED: () => 'Told a staff member their email got a reply',
  CORRECTION_PROPOSED: () => 'Captured your correction',
  // ADR 0085 / ss#2529. Three lines for three different things, because a
  // client reading their feed needs to tell them apart: a rule waiting on
  // someone, a rule that was agreed to, and the rule taking effect on the work.
  // Deliberately no timing promise on the middle one (Pattern A): "committed"
  // is a fact about the record, "applied" is the one that says the next
  // document of that kind is written to it.
  // A rule SMD recorded from an attorney's email (actor 'smd', rule_record_verbs.py)
  // was never read back to anyone and never confirmed by the firm: these two rows
  // render nothing, and RULE_RECORDED_BY_SMD says what happened, once.
  RULE_PROPOSED: (e) => (e.actor === 'smd' ? '' : 'Stated a rule back for confirmation'),
  // ss#2546. Three more lines, for the three things that used to happen in
  // silence when the person who asked was not an administrator. Each is written
  // from the reader's side: what happened to the request they made, never which
  // verb ran. No timing promise on any of them (Pattern A).
  RULE_REQUEST_NOTIFIED: () => 'Asked an administrator to apply a rule',
  RULE_DECLINED: () => 'An administrator declined a rule',
  RULE_LAPSED: () => 'A rule request lapsed unanswered',
  ESTABLISHMENT_SUBMITTED: (e) => (e.actor === 'smd' ? '' : 'Committed a rule you confirmed'),
  // A rule kept from an attorney's own revision request (stated-preference.ts): its
  // recorder's row says what happened, once, and this row renders nothing.
  ESTABLISHMENT_RESULT: (e) =>
    isStatedInRevision(e) ? '' : 'Applied a rule to how work is written',
  // ss#2536. Two lines for the two halves of an act, and the first one has to
  // read as a QUESTION: nothing happened, somebody was asked. The second says
  // the thing was done, which is a fact about the firm's own records and the
  // sentence a client should be able to find later.
  ACT_PROPOSED: () => 'Asked you to confirm something before doing it',
  ACT_COMMITTED: () => 'Did what you confirmed',
  ACT_DECLINED: () => 'Did not do something because an administrator said no',
  // A request the firm's workspace makes. Each says what happened and nothing of the
  // reply or of what comes next; the reply has its own line.
  TASK_STARTED: wordsOfItsKind('SUBMITTED', 'Started work on a request'),
  TASK_FILED: wordsOfItsKind('DELIVERED', 'Filed documents on the matter'),
  // ss#2614 routine 11. Five lines for a chronology package's life on the
  // seat, in the reader's words: what was asked, that it is under way, that it
  // stopped and why, that it landed on the matter, or that it did not.
  MEDCHRON_TASK_SUBMITTED: () => 'Started a medical chronology package for a matter',
  MEDCHRON_TASK_RUNNING: () => 'Is building a medical chronology package',
  MEDCHRON_TASK_HELD: () => 'Paused a medical chronology package and surfaced why',
  MEDCHRON_TASK_DELIVERED: () => 'Filed a medical chronology package on the matter',
  MEDCHRON_TASK_FAILED: () => 'Could not finish a medical chronology package',
  REPLY_BINDING: () => 'Checked whether a reply could answer an earlier email',
  DEMAND_TASK_SUBMITTED: () => 'Started a gap audit and draft demand for a matter',
  DEMAND_TASK_RUNNING: () => 'Is preparing a gap audit and draft demand',
  DEMAND_TASK_HELD: () => 'Paused a gap audit and draft demand and surfaced why',
  DEMAND_TASK_DELIVERED: () => 'Filed a gap audit and draft demand on the matter',
  DEMAND_TASK_FAILED: () => 'Could not finish a gap audit and draft demand',
  DEMAND_TASK_RESUME_REQUESTED: () => 'Was asked to resume a gap audit and draft demand',
  DRAFTING_TASK_SUBMITTED: () => 'Started drafting a document for a matter',
  DRAFTING_TASK_RUNNING: () => 'Is drafting a document',
  DRAFTING_TASK_HELD: () => 'Paused drafting a document and surfaced why',
  DRAFTING_TASK_DELIVERED: () => 'Filed a drafted document on the matter',
  DRAFTING_TASK_FAILED: () => 'Could not finish drafting a document',
  DRAFTING_TASK_RESUME_REQUESTED: () => 'Was asked to resume drafting a document',
  DRAFTING_TASK_REQUEST_ADDED: () => 'Was asked to add to a document being drafted',
  // The words are operator/workspace_broker/library_setup_wording.py ACTIVITY's
  // (the Captain reads them there); tests/library-setup-activity.test.ts pins them.
  LIBRARY_SETUP_SUBMITTED: () =>
    "Started looking through the firm's own documents for a library file",
  LIBRARY_SETUP_DELIVERED: () =>
    'Told the firm which of its own documents a library file could be made from',
  LIBRARY_SETUP_CHOSEN: () => 'Was told which document to make a library file from',
  LIBRARY_SETUP_ACCEPTED: () => "Made and filed a library file from the firm's own document",
  LIBRARY_SETUP_HELD: () => 'Paused setting up a library file for SMD to look at',
  LIBRARY_SETUP_FAILED: () => 'Could not finish setting up a library file',
  LITIGATION_TASK_SUBMITTED: () => 'Started a litigation status list',
  LITIGATION_TASK_RUNNING: () => 'Is preparing a litigation status list',
  LITIGATION_TASK_HELD: () => 'Paused a litigation status list and surfaced why',
  LITIGATION_TASK_DELIVERED: () => 'Filed a litigation status list in the firm library',
  LITIGATION_TASK_FAILED: () => 'Could not finish a litigation status list',
  LITIGATION_TASK_RESUME_REQUESTED: () => 'Was asked to resume a litigation status list',
  NEGOTIATION_TASK_SUBMITTED: () => 'Started a check for new offers',
  NEGOTIATION_TASK_RUNNING: () => 'Is checking for new offers',
  NEGOTIATION_TASK_DELIVERED: () => 'Checked for new offers and kept Negotiation Details current',
  NEGOTIATION_TASK_FAILED: () => 'Could not finish a check for new offers',
  NEGOTIATION_TASK_RESUME_REQUESTED: () => 'Was asked to resume a check for new offers',
  NOTE_TASK_RECORDED: () => 'Was given a note from SMD to send to your team',
  // Case-manager casework. Each line is a fact about the firm's own task list:
  // what a person answered, and what the Operator closed because the record
  // already showed it done.
  CASEWORK_APPROVED: () => 'Recorded your go-ahead on a task change',
  CASEWORK_HELD: () => 'Left a task as it is, as you asked',
  CASEWORK_CLOSED_BY_RECORD: () => 'Closed a task the matter record shows is done',
  // ss#2546 (the operations half). Three lines for a change the firm asked for
  // and SMD makes. Written from the reader's side, and the middle one stays
  // deliberately vague about WHICH answer: the outcome the client cares about
  // arrives in the email they get, and a feed line that said "declined" would
  // put a business decision on a row that carries no reason with it (Pattern A).
  OPS_REQUEST_RECORDED: () => 'Passed a setup request to SMD',
  OPS_REQUEST_RESOLVED: () => 'SMD answered a setup request',
  OPS_REQUEST_LAPSED: () => 'A setup request to SMD lapsed unanswered',
  // SMD finished the request by hand and the requester was already answered
  // in their own thread, so the seat sends no letter. Same vagueness rule.
  OPS_REQUEST_CLOSED_BY_SMD: () => 'SMD closed a setup request',
  // SMD records rules by hand on a seat with the rules-by-hand stopgap.
  RULE_CLOSED_BY_SMD: () => 'SMD closed a stated rule',
  // SMD recorded a rule the firm asked for in writing.
  RULE_RECORDED_BY_SMD: (e) =>
    isStatedInRevision(e)
      ? STATED_PREFERENCE_LINE
      : "SMD recorded a firm rule from an attorney's email",
  ESCALATION_FIRED: (e) => e.reason ?? 'Flagged something for your attention',
  ESCALATION_ACKNOWLEDGED: () => 'An escalation was acknowledged',
  AGENT_STOPPED: () => 'Your operator was paused',
  AGENT_RESUMED: () => 'Your operator resumed work',
  PERMISSION_CHANGED: (e) =>
    e.target ? `A permission was changed (${e.target})` : 'A permission was changed',
  SKILL_ENABLED: withSkill('A skill was turned on'),
  SKILL_DISABLED: withSkill('A skill was turned off'),
  // #2498. Distinct from the two above in the client's terms too, not just
  // ours: a skill being on is permission, a routine being on is a schedule. A
  // Named Administrator reading a silent week needs to see which one changed,
  // and "no routines are scheduled" is the sentence the record could not say.
  ROUTINE_ENABLED: withSkill('A routine was scheduled'),
  ROUTINE_DISABLED: withSkill('A routine was unscheduled'),
  TRUST_PROMOTED: withSkill('An approval level was raised'),
  TRUST_DEMOTED: withSkill('An approval level was lowered'),
  CONNECTOR_BOUND: (e) => (e.target ? `Connected ${e.target}` : 'Connected a client system'),
  CONNECTOR_UNBOUND: (e) =>
    e.target ? `Disconnected ${e.target}` : 'Disconnected a client system',
  CONNECTOR_AUTH_EXPIRED: () => 'Credentials need re-authorization',
  CONNECTOR_AUTH_RESTORED: () => 'Credentials were restored',
  SCOPE_CHANGED: () => 'Working scope was updated',
  COMPLIANCE_PACKET_EXPORTED: () => 'A compliance export was produced',
  // Console-plane events (CONSOLE_ACTION_TYPES in audit.ts): sign-in history
  // and team/config actions recorded by the console itself, unioned into the
  // feed by activity-read.ts. Copy states only what durably happened; the
  // actor and target render in their own cells.
  PORTAL_LOGIN: () => 'Signed in to the client portal',
  TEAM_ROLE_GRANTED: () => 'A team member role was granted',
  TEAM_ROLE_REVOKED: () => 'A team member role was revoked',
  TEAM_INVITE_SENT: () => 'A team invitation was sent',
  CONFIG_CHANGE_SUBMITTED: () => 'An advanced configuration change was submitted',
  CONFIG_CHANGE_REJECTED: () => 'An advanced configuration change was not accepted',
  CONNECTOR_RECONSENT_REQUESTED: () => 'Re-authorization of credentials was requested',
  OUTPUT_SPEC_AUTHORED: () => 'An output spec was saved to the Operator',
  OUTPUT_SPEC_REJECTED: () => 'An output spec was not saved',
  COMPLIANCE_RECORD_EXPORTED: () => 'The Record for a matter was downloaded',
}

/**
 * The authored wording for a stored action. This file is keyed by the names
 * actions have now; an entry keeps the name it was written under, so every
 * lookup goes through the rule (operator/bin/lib/work_kinds_gen.py).
 */
function wordingFor(action: string): SummaryBuilder | undefined {
  return CLIENT_LANGUAGE[currentAction(action)]
}

/** Actions with authored client copy, by the names they have now. */
export const MAPPED_ACTIONS: readonly string[] = Object.keys(CLIENT_LANGUAGE)

/**
 * The action filter for the chosen categories. It is applied in memory
 * (`applyAuditFilters` in audit.ts), after the page has read the window's
 * entries from the seat; nothing is filtered in the seat's own query.
 */
export function mappedActionsForCategories(categoryKeys: readonly string[]): string[] {
  if (categoryKeys.length === 0) return [...MAPPED_ACTIONS]
  const wanted = new Set(categoryKeys)
  return CLIENT_ACTIVITY_CATEGORIES.filter((c) => wanted.has(c.key)).flatMap((c) => [...c.actions])
}

/** Client-language summary for one entry, or null when unmapped. */
export function clientSummaryFor(entry: AuditEntry): string | null {
  const build = wordingFor(entry.action)
  return build ? build(entry) || null : null
}

/**
 * True for a row of a mapped action that is withheld for THIS row: its builder
 * returns ''. Today that is a rule SMD recorded from an attorney's email, whose
 * RULE_PROPOSED and ESTABLISHMENT_SUBMITTED rows would otherwise repeat the
 * RULE_RECORDED_BY_SMD line. The feed drops these rows (AuditLogTable.astro).
 */
export function isWithheldEntry(entry: AuditEntry): boolean {
  const build = wordingFor(entry.action)
  return build !== undefined && build(entry) === ''
}

/** True when the entry has authored client language. */
export function isClientVisibleAction(action: string): boolean {
  return wordingFor(action) !== undefined
}

/**
 * How an action string is treated on client surfaces (ss#2316).
 *
 *   'mapped'     authored client copy exists; the line renders.
 *   'suppressed' deliberately withheld, with a reason in
 *                SUPPRESSED_ACTION_REASONS.
 *   'undeclared' NOT a design state. The action reached a client surface
 *                without anyone deciding what to do with it, so it renders as
 *                nothing indistinguishably from a suppressed one.
 */
export type ActivityDisposition = 'mapped' | 'suppressed' | 'undeclared'

export function activityDisposition(action: string): ActivityDisposition {
  if (wordingFor(action) !== undefined) return 'mapped'
  if (SUPPRESSED_ACTIONS.has(currentAction(action))) return 'suppressed'
  return 'undeclared'
}

/**
 * Distinct undeclared action strings in a batch: emitted by the runtime, shown
 * to nobody, decided by no one. Exists so the state is observable instead of
 * being an absent-key accident. Callers may log or count it; the guard test
 * (tests/activity-language-producers.test.ts) asserts the set is empty for every
 * action type with a declared runtime producer.
 *
 * @public Producer guard. tests/activity-language-producers.test.ts imports it and asserts the
 * set is empty for every declared producer. No runtime caller, by design.
 */
export function undeclaredClientActions(entries: readonly AuditEntry[]): string[] {
  const seen = new Set<string>()
  for (const entry of entries) {
    if (activityDisposition(entry.action) === 'undeclared') seen.add(entry.action)
  }
  return [...seen].sort()
}
