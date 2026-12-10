import { describe, it, expect } from 'vitest'
import {
  CLIENT_ACTIVITY_CATEGORIES,
  MAPPED_ACTIONS,
  SUPPRESSED_ACTIONS,
  mappedActionsForCategories,
  clientSummaryFor,
  isWithheldEntry,
} from '../src/lib/portal/operator/activity-language'
import { AUDIT_ACTION_TYPES } from '../src/lib/portal/operator/audit'
import type { AuditEntry } from '../src/lib/portal/operator/audit'

function entry(action: string, extra: Partial<AuditEntry> = {}): AuditEntry {
  return {
    id: `e-${action}`,
    ts: '2026-07-07T00:00:00Z',
    actor: 'agent',
    actorRole: 'agent',
    action,
    target: null,
    decision: null,
    reason: null,
    skill: null,
    ...extra,
  }
}

describe('activity-language exhaustiveness (writer parity)', () => {
  it('every writer-side action is deliberately MAPPED or SUPPRESSED, never both', () => {
    const mapped = new Set(MAPPED_ACTIONS)
    for (const action of AUDIT_ACTION_TYPES) {
      const inMapped = mapped.has(action)
      const inSuppressed = SUPPRESSED_ACTIONS.has(action)
      expect(inMapped || inSuppressed, `${action} has no client-language decision`).toBe(true)
      expect(inMapped && inSuppressed, `${action} is in both sets`).toBe(false)
    }
  })

  it('every category action has authored language', () => {
    const mapped = new Set(MAPPED_ACTIONS)
    for (const category of CLIENT_ACTIVITY_CATEGORIES) {
      for (const action of category.actions) {
        expect(mapped.has(action), `${category.key}:${action} lacks language`).toBe(true)
      }
    }
  })

  it('the mapped vocabulary is a deliberate snapshot (additions require editing this test)', () => {
    expect([...MAPPED_ACTIONS].sort()).toEqual(
      [
        // ss#2536. The two halves of an act the firm was asked to confirm: one
        // row for the question, one for the act. Both are broker-written and
        // both must render, because an unmapped type shows the client nothing
        // and reads exactly like a suppression.
        'ACT_COMMITTED',
        'ACT_PROPOSED',
        'AGENT_RESUMED',
        // Case-manager casework. A person's answer to a numbered line about the
        // firm's task list, and a task the Operator closed on the record's own
        // evidence. All render: a change to the firm's task list that shows
        // nothing on the feed reads exactly like it never happening.
        'CASEWORK_APPROVED',
        'CASEWORK_HELD',
        'CASEWORK_CLOSED_BY_RECORD',
        // ss#2546 (the operations half). A routine, a schedule, a channel, a
        // memory setting, an autonomy level, an on/off: the firm asks, SMD
        // decides. All three render, because a request whose answer shows
        // nothing on the feed reads exactly like the answer never coming.
        'OPS_REQUEST_RECORDED',
        'OPS_REQUEST_RESOLVED',
        'OPS_REQUEST_LAPSED',
        // SMD closed a request the requester was already answered on.
        'OPS_REQUEST_CLOSED_BY_SMD',
        'RULE_CLOSED_BY_SMD',
        'RULE_RECORDED_BY_SMD',
        // ADR 0089. A draft sent as a staff member on their approval: every
        // step renders, because the firm must be able to see that a message
        // went out under a person's name and that the person said send.
        'SEND_AS_PROPOSED',
        'SEND_AS_REVISED',
        'SEND_AS_CANCELLED',
        'SEND_AS_SENT',
        'SEND_AS_FAILED',
        'SEND_AS_REFUSED',
        'SEND_AS_REPLY_NOTICED',
        // ss#2614 (routine 11). A chronology package's life on the seat, five
        // rows the broker writes on the runner's report. All render: the one
        // that matters most to the firm is the hold, and a hold that shows
        // nothing on the feed reads exactly like a package that never came.
        'MEDCHRON_JOB_SUBMITTED',
        'MEDCHRON_JOB_RUNNING',
        'MEDCHRON_JOB_HELD',
        'MEDCHRON_JOB_DELIVERED',
        'MEDCHRON_JOB_FAILED',
        'REPLY_BINDING',
        'DEMAND_JOB_SUBMITTED',
        'DEMAND_JOB_RUNNING',
        'DEMAND_JOB_HELD',
        'DEMAND_JOB_DELIVERED',
        'DEMAND_JOB_FAILED',
        'DEMAND_JOB_RESUME_REQUESTED',
        'DRAFTING_JOB_SUBMITTED',
        'DRAFTING_JOB_RUNNING',
        'DRAFTING_JOB_HELD',
        'DRAFTING_JOB_DELIVERED',
        'DRAFTING_JOB_FAILED',
        'DRAFTING_JOB_RESUME_REQUESTED',
        'DRAFTING_JOB_REQUEST_ADDED',
        'LIBRARY_SETUP_SUBMITTED',
        'LIBRARY_SETUP_DELIVERED',
        'LIBRARY_SETUP_CHOSEN',
        'LIBRARY_SETUP_ACCEPTED',
        'LIBRARY_SETUP_HELD',
        'LIBRARY_SETUP_FAILED',
        'LITIGATION_JOB_SUBMITTED',
        'LITIGATION_JOB_RUNNING',
        'LITIGATION_JOB_HELD',
        'LITIGATION_JOB_DELIVERED',
        'LITIGATION_JOB_FAILED',
        'LITIGATION_JOB_RESUME_REQUESTED',
        // The retired case file manager lane's history (2026-12-09): display only.
        'CASEFILE_JOB_SUBMITTED',
        'CASEFILE_JOB_RUNNING',
        'CASEFILE_JOB_HELD',
        'CASEFILE_JOB_DELIVERED',
        'CASEFILE_JOB_FAILED',
        'CASEFILE_JOB_RESUME_REQUESTED',
        'CASEFILE_LINES_PROPOSED',
        'CASEFILE_APPLY_SUBMITTED',
        'NEGOTIATION_JOB_SUBMITTED',
        'NEGOTIATION_JOB_RUNNING',
        'NEGOTIATION_JOB_DELIVERED',
        'NEGOTIATION_JOB_FAILED',
        'NEGOTIATION_JOB_RESUME_REQUESTED',
        'NOTE_JOB_RECORDED',
        'AGENT_STOPPED',
        'COMPLIANCE_PACKET_EXPORTED',
        // ss#2122: a Named Administrator pulled the per-matter audit record
        // from the portal. Console-plane, synthesized from portal_action_events.
        'COMPLIANCE_RECORD_EXPORTED',
        'CONFIG_CHANGE_REJECTED',
        'CONFIG_CHANGE_SUBMITTED',
        'CONFIRM_SEND_DISPATCHED',
        'CONFIRM_SEND_FAILED',
        'CONNECTOR_AUTH_EXPIRED',
        'CONNECTOR_AUTH_RESTORED',
        'CONNECTOR_BOUND',
        'CONNECTOR_RECONSENT_REQUESTED',
        'CONNECTOR_UNBOUND',
        'CORRECTION_PROPOSED',
        'DRAFT_APPROVED',
        // ss#2529 / ADR 0085. The conversational establishment path, in the
        // three beats a client can tell apart: a rule stated back and waiting,
        // a rule they confirmed, and the rule reaching the work. The last two
        // have been written to client ledgers since establishment shipped and
        // rendered as nothing for want of a decision here.
        'ESTABLISHMENT_RESULT',
        'ESTABLISHMENT_SUBMITTED',
        'RULE_PROPOSED',
        // ss#2546. The three beats that used to happen in silence when the
        // person who asked was not an administrator: their request reaching an
        // administrator, that administrator refusing it, and nobody answering
        // at all. Each renders, because a request whose outcome shows nothing
        // on the feed is the same as the outcome never being reported.
        'RULE_DECLINED',
        'RULE_LAPSED',
        'RULE_REQUEST_NOTIFIED',
        'DRAFT_CREATED',
        'DRAFT_EXPIRED',
        'DRAFT_REJECTED',
        'ENTITLEMENT_CHANGED',
        'ESCALATION_ACKNOWLEDGED',
        'ESCALATION_FIRED',
        'OUTPUT_SPEC_AUTHORED',
        'OUTPUT_SPEC_REJECTED',
        'PORTAL_LOGIN',
        'REPLY_FAILED',
        'REPLY_HELD',
        'REPLY_SENT',
        // #2498: a routine crossing the scheduled line. Deliberately separate
        // from SKILL_ENABLED/SKILL_DISABLED below — a skill being on is
        // permission, a routine being on is a schedule, and a seat can have
        // every skill enabled while initiating nothing.
        'ROUTINE_DISABLED',
        'ROUTINE_ENABLED',
        'SCOPE_CHANGED',
        'SKILL_DISABLED',
        'SKILL_ENABLED',
        'TEAM_INVITE_SENT',
        'TEAM_ROLE_GRANTED',
        'TEAM_ROLE_REVOKED',
        'TRUST_DEMOTED',
        'TRUST_PROMOTED',
      ].sort()
    )
  })
})

/**
 * ss#2320. Every reply and confirmed-send OUTCOME reaches the client, not just
 * the ones that went well. Before this, REPLY_SENT and REPLY_HELD rendered
 * while REPLY_FAILED rendered nothing, so a client watching their own feed saw
 * a filtered operation: a reply that never arrived left no trace of the attempt.
 * These assert the rendering, not the table — a membership check would pass on
 * an entry mapped to an empty string.
 */
describe('failure outcomes are visible to the client (ss#2320)', () => {
  const outcomes: ReadonlyArray<[string, string]> = [
    ['REPLY_SENT', 'Replied to a message'],
    ['REPLY_HELD', 'Held a reply for your review'],
    ['REPLY_FAILED', 'A reply could not be sent'],
    ['CONFIRM_SEND_DISPATCHED', 'Sent a confirmed message'],
    ['CONFIRM_SEND_FAILED', 'A confirmed message could not be sent'],
    ['CORRECTION_PROPOSED', 'Captured your correction'],
    // ss#2529. Asserted as RENDERING, not membership: the two ESTABLISHMENT
    // types were already reaching client ledgers and showing nothing, and a
    // membership check would pass on an entry mapped to an empty string, which
    // is the same silence in a different place.
    ['RULE_PROPOSED', 'Stated a rule back for confirmation'],
    ['ESTABLISHMENT_SUBMITTED', 'Committed a rule you confirmed'],
    ['ESTABLISHMENT_RESULT', 'Applied a rule to how work is written'],
    // ss#2536, and the first line has to read as a QUESTION: at ACT_PROPOSED
    // nothing has happened and somebody has been asked. A client scanning the
    // feed must be able to tell the asking from the doing.
    ['ACT_PROPOSED', 'Asked you to confirm something before doing it'],
    ['ACT_COMMITTED', 'Did what you confirmed'],
    // ss#2546, and the same reason the two ESTABLISHMENT lines are asserted as
    // rendering: these three exist BECAUSE the outcome used to be invisible, so
    // a mapping that rendered an empty string would reproduce the defect the
    // work was done to fix. The wording is from the reader's side - what became
    // of the request they made - and carries no timing promise.
    ['RULE_REQUEST_NOTIFIED', 'Asked an administrator to apply a rule'],
    ['RULE_DECLINED', 'An administrator declined a rule'],
    ['RULE_LAPSED', 'A rule request lapsed unanswered'],
    // ss#2614. The five beats of a chronology package, from the reader's side
    // and with no timing promise; the hold names that there is a reason to read.
    ['MEDCHRON_JOB_SUBMITTED', 'Started a medical chronology package for a matter'],
    ['MEDCHRON_JOB_RUNNING', 'Is building a medical chronology package'],
    ['MEDCHRON_JOB_HELD', 'Paused a medical chronology package and surfaced why'],
    ['MEDCHRON_JOB_DELIVERED', 'Filed a medical chronology package on the matter'],
    ['MEDCHRON_JOB_FAILED', 'Could not finish a medical chronology package'],
    ['REPLY_BINDING', 'Checked whether a reply could answer an earlier email'],
    ['DEMAND_JOB_SUBMITTED', 'Started a gap audit and draft demand for a matter'],
    ['DEMAND_JOB_RUNNING', 'Is preparing a gap audit and draft demand'],
    ['DEMAND_JOB_HELD', 'Paused a gap audit and draft demand and surfaced why'],
    ['DEMAND_JOB_DELIVERED', 'Filed a gap audit and draft demand on the matter'],
    ['DEMAND_JOB_FAILED', 'Could not finish a gap audit and draft demand'],
    ['DEMAND_JOB_RESUME_REQUESTED', 'Was asked to resume a gap audit and draft demand'],
    ['DRAFTING_JOB_SUBMITTED', 'Started drafting a document for a matter'],
    ['DRAFTING_JOB_RUNNING', 'Is drafting a document'],
    ['DRAFTING_JOB_HELD', 'Paused drafting a document and surfaced why'],
    ['DRAFTING_JOB_DELIVERED', 'Filed a drafted document on the matter'],
    ['DRAFTING_JOB_FAILED', 'Could not finish drafting a document'],
    ['DRAFTING_JOB_RESUME_REQUESTED', 'Was asked to resume drafting a document'],
    ['DRAFTING_JOB_REQUEST_ADDED', 'Was asked to add to a document being drafted'],
    [
      'LIBRARY_SETUP_SUBMITTED',
      "Started looking through the firm's own documents for a library file",
    ],
    [
      'LIBRARY_SETUP_DELIVERED',
      'Told the firm which of its own documents a library file could be made from',
    ],
    ['LIBRARY_SETUP_CHOSEN', 'Was told which document to make a library file from'],
    ['LIBRARY_SETUP_ACCEPTED', "Made and filed a library file from the firm's own document"],
    ['LIBRARY_SETUP_HELD', 'Paused setting up a library file for SMD to look at'],
    ['LIBRARY_SETUP_FAILED', 'Could not finish setting up a library file'],
    ['LITIGATION_JOB_SUBMITTED', 'Started a litigation status list'],
    ['LITIGATION_JOB_RUNNING', 'Is preparing a litigation status list'],
    ['LITIGATION_JOB_HELD', 'Paused a litigation status list and surfaced why'],
    ['LITIGATION_JOB_DELIVERED', 'Filed a litigation status list in the firm library'],
    ['LITIGATION_JOB_FAILED', 'Could not finish a litigation status list'],
    ['LITIGATION_JOB_RESUME_REQUESTED', 'Was asked to resume a litigation status list'],
    ['NEGOTIATION_JOB_SUBMITTED', 'Started a check for new offers'],
    ['NEGOTIATION_JOB_RUNNING', 'Is checking for new offers'],
    ['NEGOTIATION_JOB_DELIVERED', 'Checked for new offers and kept Negotiation Details current'],
    ['NEGOTIATION_JOB_FAILED', 'Could not finish a check for new offers'],
    ['NEGOTIATION_JOB_RESUME_REQUESTED', 'Was asked to resume a check for new offers'],
    ['NOTE_JOB_RECORDED', 'Was given a note from SMD to send to your team'],
  ]

  for (const [action, copy] of outcomes) {
    it(`${action} renders for the client`, () => {
      const summary = clientSummaryFor(entry(action))
      expect(summary, `${action} rendered nothing on the client feed`).not.toBeNull()
      expect(summary).toBe(copy)
    })
  }

  it('no reply or confirmed-send outcome is silently withheld', () => {
    const withheld = outcomes
      .map(([action]) => action)
      .filter((action) => SUPPRESSED_ACTIONS.has(action))
    expect(withheld, 'an outcome the client cannot see').toEqual([])
  })

  it('the failure copy promises no retry the system does not perform', () => {
    // Pattern A: a sentence implying future business behaviour we have not
    // contracted. The system does not retry these sends.
    for (const [action] of outcomes) {
      const summary = clientSummaryFor(entry(action)) ?? ''
      expect(summary, `${action} implies a commitment`).not.toMatch(
        /\b(will|we'll|retry|retrying|shortly|follow up|try again)\b/i
      )
    }
  })
})

describe('clientSummaryFor', () => {
  // The batch mapper this block once exercised (`toClientActivity`) fed the
  // Home feeds that no page loaded; it was removed 2026-09-09. The language
  // table it read is live through this single-entry renderer, so the same
  // anti-fabrication guards hold here.
  it('renders nothing for unmapped and unknown actions', () => {
    const summaries = [
      entry('INVARIANT_VIOLATION'),
      entry('LLM_TURN_COMPLETED'),
      entry('HONCHO_CONCLUSION_DISMISSED'),
      entry('DRAFT_CREATED'),
    ].map(clientSummaryFor)
    expect(summaries.filter((s) => s !== null)).toHaveLength(1)
    expect(summaries[3]).toContain('draft')
  })

  it('never leaks raw action vocabulary into summaries', () => {
    for (const action of AUDIT_ACTION_TYPES) {
      const summary = clientSummaryFor(entry(action))
      if (summary === null) continue
      expect(summary).not.toMatch(/[A-Z]{2,}_[A-Z]/)
      expect(summary.toLowerCase()).not.toContain('invariant')
    }
  })

  it('a rule SMD recorded from an attorney email shows once, never as a read-back or a firm confirmation', () => {
    // rule_record_verbs.py writes RULE_PROPOSED and ESTABLISHMENT_SUBMITTED with
    // actor 'smd': nobody was read the rule back and nobody at the firm said yes.
    // Those two rows are withheld; RULE_RECORDED_BY_SMD says it once.
    const smd = { actor: 'smd', actorRole: 'captain' as const }
    for (const action of ['RULE_PROPOSED', 'ESTABLISHMENT_SUBMITTED']) {
      expect(clientSummaryFor(entry(action, smd)), action).toBeNull()
      expect(isWithheldEntry(entry(action, smd)), action).toBe(true)
    }
    const line = clientSummaryFor(entry('RULE_RECORDED_BY_SMD', smd))
    expect(line).toBe("SMD recorded a firm rule from an attorney's email")
    expect(isWithheldEntry(entry('RULE_RECORDED_BY_SMD', smd))).toBe(false)
    // A law firm reads "client" as its own client, and "you" as the viewer.
    expect(line).not.toMatch(/\b(you|your|client|confirm|confirmed|confirmation)\b/i)
    // The agent's own rows keep their lines and are never withheld.
    expect(clientSummaryFor(entry('RULE_PROPOSED'))).toBe('Stated a rule back for confirmation')
    expect(clientSummaryFor(entry('ESTABLISHMENT_SUBMITTED'))).toBe(
      'Committed a rule you confirmed'
    )
    expect(isWithheldEntry(entry('RULE_PROPOSED'))).toBe(false)
    expect(isWithheldEntry(entry('INVARIANT_VIOLATION'))).toBe(false)
  })

  it('interpolates real row data only where present', () => {
    expect(clientSummaryFor(entry('SKILL_ENABLED', { skill: 'inbox-triage' }))).toBe(
      'A skill was turned on: inbox-triage'
    )
    expect(clientSummaryFor(entry('SKILL_ENABLED'))).toBe('A skill was turned on')
    expect(clientSummaryFor(entry('ESCALATION_FIRED', { reason: 'Payment bounced' }))).toBe(
      'Payment bounced'
    )
  })

  it('the connections category owns CONNECTOR_BOUND', () => {
    expect(mappedActionsForCategories(['connections'])).toContain('CONNECTOR_BOUND')
    expect(clientSummaryFor(entry('CONNECTOR_BOUND', { target: 'Google Calendar' }))).toBe(
      'Connected Google Calendar'
    )
  })
})

describe('mappedActionsForCategories', () => {
  it('empty selection returns the full mapped vocabulary (the SQL-side default filter)', () => {
    expect(mappedActionsForCategories([]).sort()).toEqual([...MAPPED_ACTIONS].sort())
  })

  it('a category selection returns only its actions', () => {
    expect(mappedActionsForCategories(['escalations']).sort()).toEqual([
      'ESCALATION_ACKNOWLEDGED',
      'ESCALATION_FIRED',
    ])
  })
})

describe('SMOKEBALL_WRITE stays off the activity feed', () => {
  it('is suppressed with a stated reason, so a refused write never reads as a change', async () => {
    const mod = await import('../src/lib/portal/operator/activity-language')
    expect(mod.activityDisposition('SMOKEBALL_WRITE')).toBe('suppressed')
    expect(mod.SUPPRESSED_ACTION_REASONS['SMOKEBALL_WRITE']).toMatch(/audit record/i)
  })
})

describe('CONFIRM_SEND_INTENT stays off the activity feed', () => {
  // Record-before-send (2026-10-20). The intent is written before the send; the
  // client-visible event is the sent or failed line that settles it.
  it('is suppressed with a stated reason, so a send never shows twice', async () => {
    const mod = await import('../src/lib/portal/operator/activity-language')
    expect(mod.activityDisposition('CONFIRM_SEND_INTENT')).toBe('suppressed')
    expect(mod.SUPPRESSED_ACTION_REASONS['CONFIRM_SEND_INTENT']).toMatch(/audit record/i)
  })
})

describe('RULE_RETIRED_BY_SMD', () => {
  it('is suppressed with a stated reason: the client feed gains no new sentence', async () => {
    const mod = await import('../src/lib/portal/operator/activity-language')
    expect(mod.activityDisposition('RULE_RETIRED_BY_SMD')).toBe('suppressed')
    expect(mod.SUPPRESSED_ACTION_REASONS['RULE_RETIRED_BY_SMD']).toMatch(/audit record/i)
  })
})

describe("a chronology the firm's workspace runs shows the firm one building line (2026-12-07)", () => {
  // The broker writes the take as MEDCHRON_JOB_RUNNING, every later note on the
  // running job (cost so far, the allowance wait, SMD's approval) as
  // MEDCHRON_JOB_PROGRESS, and a release as MEDCHRON_JOB_RELEASED
  // (operator/workspace_broker/medchron_take.py). These are the rows of
  // test_medchron_allowance_overage.py's take-progress-wait-approval sequence.
  it('a whole workspace chronology reads as one start, one building line and the filing', () => {
    // The rows of test_medchron_allowance_overage.py's replay: submitted, the lane gate's note, the
    // take, three cost notes, the allowance wait, the approval, a release, the take again, delivered.
    const rows = [
      'MEDCHRON_JOB_SUBMITTED',
      'MEDCHRON_JOB_LANE_HELD',
      'MEDCHRON_JOB_RUNNING',
      ...Array<string>(5).fill('MEDCHRON_JOB_PROGRESS'),
      'MEDCHRON_JOB_RELEASED',
      'MEDCHRON_JOB_PROGRESS',
      'MEDCHRON_JOB_DELIVERED',
    ]
    const lines = rows.map((a) => clientSummaryFor(entry(a))).filter((s) => s !== null)
    expect(lines).toEqual([
      'Started a medical chronology package for a matter',
      'Is building a medical chronology package',
      'Filed a medical chronology package on the matter',
    ])
  })

  it('a release shows the firm nothing, never a second start', () => {
    expect(clientSummaryFor(entry('MEDCHRON_JOB_RELEASED'))).toBeNull()
  })

  it('no records row shows the firm a line it did not see before', async () => {
    const mod = await import('../src/lib/portal/operator/activity-language')
    // 2026-12-09: the firm's workspace route adds its release, its wait note and its progress, each
    // kept off the firm's feed as the chronology's and the negotiation watch's are.
    const workspace = ['RECORDS_JOB_RELEASED', 'RECORDS_JOB_LANE_HELD', 'RECORDS_JOB_PROGRESS']
    const records = AUDIT_ACTION_TYPES.filter((a) => a.startsWith('RECORDS_JOB_'))
    expect(records.length).toBe(10)
    for (const a of records) {
      expect(clientSummaryFor(entry(a)), a).toBeNull()
      // Its recorded ground first (activity-language-producers.test.ts), then the fact.
      expect(mod.SUPPRESSED_ACTION_REASONS[a]).toMatch(
        workspace.includes(a)
          ? /^(INTERNAL|INSTRUMENT)\. /
          : /^(NEEDS COPY|INTERNAL|INSTRUMENT)\. not shown to the firm before; unchanged by this fix$/
      )
    }
  })
})

describe('a retired lane keeps its history in the client feed (casefile, retired 2026-12-09)', () => {
  // Removing the case file manager lane does not remove the record of what it
  // did. Its rows stay on the seat's ledger; nothing writes them any more
  // (they are not in AUDIT_ACTION_TYPES), but the firm still reads them.
  const HISTORY: Array<[string, string]> = [
    ['CASEFILE_JOB_SUBMITTED', 'Started bringing case files up to date'],
    ['CASEFILE_JOB_RUNNING', 'Is bringing case files up to date'],
    ['CASEFILE_JOB_HELD', 'Paused bringing case files up to date and surfaced why'],
    ['CASEFILE_JOB_DELIVERED', 'Filed a current File Status in each case file'],
    ['CASEFILE_JOB_FAILED', 'Could not finish bringing case files up to date'],
    ['CASEFILE_JOB_RESUME_REQUESTED', 'Was asked to resume bringing case files up to date'],
    ['CASEFILE_LINES_PROPOSED', 'Sent numbered case file changes for your approval'],
    ['CASEFILE_APPLY_SUBMITTED', 'Started making the case file changes you approved'],
  ]

  it.each(HISTORY)(
    'an old %s row shows in the client feed with its wording',
    async (action, words) => {
      const mod = await import('../src/lib/portal/operator/activity-language')
      // The feed's SQL-side filter asks for it, on the default view and under its category.
      expect(mappedActionsForCategories([])).toContain(action)
      expect(mappedActionsForCategories(['configuration'])).toContain(action)
      // The page keeps it and renders the firm's words.
      expect(mod.isClientVisibleAction(action)).toBe(true)
      expect(clientSummaryFor(entry(action))).toBe(words)
    }
  )

  it('is history only: nothing in the writer vocabulary names it', () => {
    for (const [action] of HISTORY) {
      expect((AUDIT_ACTION_TYPES as readonly string[]).includes(action), action).toBe(false)
    }
  })
})
