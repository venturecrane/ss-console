/**
 * Operator request cards (migration 0122): the wire parse, the email, and the
 * endpoint's send ledger.
 *
 * Posted at the REAL handler against a D1 built from the real migrations, so
 * the properties below are the ones the seat depends on: auth fails closed, a
 * card is marked sent only when Resend accepted it, a re-post after a send is
 * a duplicate and not a second email, a failed send is a 502 the seat retries,
 * and no card text (sender, name, subject, request, reply, matter) reaches D1.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  createTestD1,
  discoverNumericMigrations,
  runMigrations,
  installWorkerdPolyfills,
} from '@venturecrane/crane-test-harness'
import path from 'node:path'
import { existsSync, readFileSync } from 'node:fs'
import { env as testEnv } from 'cloudflare:workers'
import { seedMachineCredential } from './helpers/machine-credential'
import { POST } from '../src/pages/api/internal/operator-request-card'
import { nothingTakes } from '../src/lib/operator/work-kind-takers.generated'
import {
  cardSubject,
  cardText,
  minutes,
  phoenixTime,
  toolLabel,
} from '../src/lib/operator/request-card-email'
import {
  cleanText,
  COULD_NOT_CODES,
  tasksQueued,
  parseRequestCard,
  type RequestCard,
} from '../src/lib/operator/request-card'

installWorkerdPolyfills()

const migrationsDir = path.join(path.resolve(__dirname, '..'), 'migrations')
const MACHINE_KEY = 'test-machine-request-card-key-32ch'
const SLUG = 'card-co'
const HASH = 'c'.repeat(64)

// Distinctive strings so a leak into any D1 column is findable by search.
const WHO = 'Pat Paralegal <pat@firm.example>'
const SUBJECT = 'Please pull the records for UNIQUESUBJECTMARK'
const OPENING = 'Hi Pat, I have pulled the records UNIQUEOPENINGMARK'
const MATTER = 'UNIQUEMATTERMARK 2026-001'

function body(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    card_key: `${HASH}:replied`,
    kind: 'replied',
    received_at: '2026-10-06T15:00:00Z',
    event_at: '2026-10-06T15:12:00Z',
    minutes: 12,
    who: WHO,
    subject: SUBJECT,
    reply_opening: OPENING,
    matter: MATTER,
    tools: ['smokeball_get_matter', 'smokeball_list_documents'],
    replies: 1,
    refused: 0,
    failed: 0,
    task: null,
    ...overrides,
  }
}

function parsed(overrides: Record<string, unknown> = {}): RequestCard {
  const r = parseRequestCard(body(overrides))
  if (!r.ok) throw new Error(`expected a valid card, field ${r.field} refused`)
  return r.card
}

describe('parseRequestCard: the wire contract', () => {
  it('accepts a replied card and normalizes its timestamps', () => {
    const card = parsed()
    expect(card.kind).toBe('replied')
    expect(card.receivedAt).toBe('2026-10-06T15:00:00.000Z')
    expect(card.tools).toEqual(['smokeball_get_matter', 'smokeball_list_documents'])
  })

  it.each([
    ['card_key', { card_key: 'abc:replied' }],
    ['card_key', { card_key: `${HASH}:no_reply` }], // suffix disagrees with kind
    ['card_key', { card_key: `${HASH}:replied:delivered-2` }], // only job_done carries an ending
    ['card_key', { card_key: `${HASH}:job_done:delivered-2` }], // kind replied, key job_done
    ['kind', { kind: 'other' }],
    ['received_at', { received_at: 'yesterday' }],
    ['event_at', { event_at: 1700000000 }],
    ['minutes', { minutes: -1 }],
    ['minutes', { minutes: 1.5 }],
    ['who', { who: '   ' }],
    ['subject', { subject: null }],
    ['reply_opening', { reply_opening: 42 }],
    ['tools', { tools: ['Bad Token'] }],
    ['tools', { tools: Array.from({ length: 41 }, (_, i) => `t${i}`) }],
    ['refused', { refused: '0' }],
    ['task', { task: { work_kind: 'demand', state: 'delivered', reason: null } }], // task on a reply card
    ['request_opening', { request_opening: 42 }],
    ['could_not', { could_not: 'the Testclient records' }], // never free text
    ['could_not', { could_not: 7 }],
  ])('refuses a bad %s', (field, overrides) => {
    const r = parseRequestCard(body(overrides))
    expect(r.ok).toBe(false)
    if (!r.ok) expect(r.field).toBe(field)
  })

  it('accepts the seat placeholders for a missing sender and subject (overlay#428)', () => {
    const card = parsed({ who: '(unknown sender)', subject: '(no subject)' })
    expect(card.who).toBe('(unknown sender)')
    expect(cardSubject(SLUG, card)).toMatch(/: \(no subject\)$/)
  })

  it('a job_done card must carry its task', () => {
    const base = { card_key: `${HASH}:job_done`, kind: 'job_done' }
    expect(parseRequestCard(body(base)).ok).toBe(false)
    const ok = parseRequestCard(
      body({ ...base, task: { work_kind: 'medchron', state: 'failed', reason: 'ocr_timeout' } })
    )
    expect(ok.ok).toBe(true)
    const badReason = parseRequestCard(
      body({ ...base, task: { work_kind: 'medchron', state: 'failed', reason: 'free text here' } })
    )
    expect(badReason.ok).toBe(false)
  })

  it('a job_done key may carry its task ending, so a resumed task cards again', () => {
    // FALSIFIER: the pre-fix key pattern (`<hash>:job_done` only) refuses these,
    // and a resumed task's real ending never reaches SMD.
    const task = { work_kind: 'demand', state: 'delivered', reason: null }
    for (const ending of ['delivered-2', 'failed-1', 'held-12']) {
      const r = parseRequestCard(
        body({ card_key: `${HASH}:job_done:${ending}`, kind: 'job_done', task })
      )
      expect(r.ok).toBe(true)
      if (r.ok) expect(r.card.cardKey.split(':')[0]).toBe(HASH)
    }
    for (const bad of ['running-1', 'delivered-0', 'delivered-x', 'delivered-12345', 'delivered']) {
      const r = parseRequestCard(
        body({ card_key: `${HASH}:job_done:${bad}`, kind: 'job_done', task })
      )
      expect(r.ok).toBe(false)
    }
  })

  it('a held_reply card carries the requester words and a HELD task, and nothing else does (0136)', () => {
    // FALSIFIER: before 0136 the kind is refused outright; a held_reply whose
    // task is delivered, or that names no task, is refused on `task`.
    const held = { work_kind: 'medchron', state: 'held', reason: 'identity', id: HELD }
    const r = parseRequestCard(heldReplyBody())
    expect(r.ok).toBe(true)
    if (r.ok) {
      expect(r.card.kind).toBe('held_reply')
      expect(r.card.requestOpening).toBe(WROTE)
      expect(r.card.task).toEqual({
        workKind: 'medchron',
        state: 'held',
        reason: 'identity',
        id: HELD,
        taskKind: null,
      })
    }
    const bad = [
      heldReplyBody({ task: null }),
      heldReplyBody({ task: { ...held, state: 'delivered' } }),
      heldReplyBody({ task: { ...held, id: 'not-a-ulid' } }),
      body({ card_key: `${HASH}:held_reply` }), // kind replied, key held_reply
    ]
    for (const b of bad) expect(parseRequestCard(b).ok).toBe(false)
    // A requester message with no words (an attachment alone) is still a card.
    expect(parseRequestCard(heldReplyBody({ request_opening: null })).ok).toBe(true)
    // The id is optional on every other task card; a job_done without one still parses.
    const done = parseRequestCard(
      body({
        card_key: `${HASH}:job_done`,
        kind: 'job_done',
        task: { work_kind: 'medchron', state: 'held', reason: null },
      })
    )
    expect(done.ok && done.card.task?.id).toBeNull()
  })

  it('a job_done card may name its request kind; absent or null reads as null (2026-12-01)', () => {
    // FALSIFIER: drop `kind` from parseTask and the first card's taskKind is
    // undefined, so recordCard writes NULL and `.claude/bin/kinds` cannot count kinds.
    const base = { card_key: `${HASH}:job_done:delivered-1`, kind: 'job_done' }
    const task = { work_kind: 'drafting', state: 'delivered', reason: null }
    const named = parsed({
      ...base,
      task: { ...task, kind: 'document-drafter.discovery_response' },
    })
    expect(named.task?.taskKind).toBe('document-drafter.discovery_response')
    expect(parsed({ ...base, task }).task?.taskKind).toBeNull()
    expect(parsed({ ...base, task: { ...task, kind: null } }).task?.taskKind).toBeNull()
    // An unknown extra field in `task` is ignored, as before.
    expect(parsed({ ...base, task: { ...task, attempt_note: 'anything' } }).task).toEqual({
      workKind: 'drafting',
      state: 'delivered',
      reason: null,
      id: null,
      taskKind: null,
    })
    for (const bad of ['Document Drafter', 'a'.repeat(65), `x.${'y'.repeat(41)}`, '', 7, {}]) {
      const r = parseRequestCard(body({ ...base, task: { ...task, kind: bad } }))
      expect(r.ok).toBe(false)
      if (!r.ok) expect(r.field).toBe('task')
    }
  })

  it('strips line breaks and bidi controls and caps display text', () => {
    expect(cleanText(`a\r\nBcc: x@y${String.fromCharCode(0x202e)}`, 200)).toBe('a Bcc: x@y')
    expect(cleanText('x'.repeat(500), 200)).toHaveLength(200)
    const card = parsed({ subject: `line one\nline two ${'y'.repeat(300)}` })
    expect(card.subject).not.toMatch(/\n/)
    expect(card.subject.length).toBeLessThanOrEqual(200)
  })
})

const HELD = '01M4RW99P9XHWPJ228MSSWEXGG'
const WROTE = 'Just leave it out of the chronology. UNIQUEWROTEMARK'
function heldReplyBody(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return body({
    card_key: `${HASH}:held_reply`,
    kind: 'held_reply',
    reply_opening: null,
    request_opening: WROTE,
    tools: [],
    replies: 0,
    task: { work_kind: 'medchron', state: 'held', reason: 'identity', id: HELD },
    ...overrides,
  })
}
function waitingBody(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return body({
    card_key: `${HASH}:lane_unproven:document-drafter.discovery_set`,
    kind: 'lane_unproven',
    reply_opening: null,
    work_kind: {
      key: 'document-drafter.discovery_set',
      task_work_kind: 'drafting',
      held_task: HELD,
      why: 'never_proven',
    },
    ...overrides,
  })
}

describe('a reply that declined (0146, 2026-11-01)', () => {
  // ashton-price: an attorney asked for five records, the Operator replied in a
  // minute that it could not find or attach any, every tool call was ok, and
  // the card read "replied in 1m, refused 0 failed 0".
  it('leads the subject with the client waiting and the status with what the reply said', () => {
    const card = parsed({ could_not: 'cannot_find', minutes: 1 })
    expect(card.couldNot).toBe('cannot_find')
    expect(cardSubject(SLUG, card)).toBe(`Client waiting: ${SLUG}: ${WHO} asked: ${SUBJECT}`)
    const text = cardText(SLUG, card)
    expect(text).toContain(
      'WHAT HAPPENED: The Operator answered in 1 minute and told them it could not find what they asked for.'
    )
    expect(text).toContain('WHAT YOU NEED TO DO: Read the reply below')
    expect(text).toContain('NOT FULFILLED: the reply told the requester')
    expect(text).not.toMatch(/—/)
  })

  it('an answer, or a card from an older seat, reads as before', () => {
    for (const card of [parsed(), parsed({ could_not: null })]) {
      expect(card.couldNot).toBeNull()
      expect(cardSubject(SLUG, card)).not.toContain('NOT FULFILLED')
      expect(cardText(SLUG, card)).not.toContain('NOT FULFILLED')
    }
  })

  it('a later reply can decline too; no other kind may carry a code', () => {
    const followup = parsed({
      card_key: `${HASH}:followup-${'a'.repeat(16)}`,
      kind: 'followup',
      could_not: 'none_available',
    })
    expect(cardSubject(SLUG, followup)).toMatch(/^Client waiting: card-co: /)
    expect(cardText(SLUG, followup)).toContain('NOT FULFILLED: the reply told the requester')
    const r = parseRequestCard(
      body({ card_key: `${HASH}:no_reply`, kind: 'no_reply', could_not: 'cannot_find' })
    )
    expect(r.ok).toBe(false)
    if (!r.ok) expect(r.field).toBe('could_not')
  })

  it("the codes are the seat classifier's, plus other (pinned to the Python)", () => {
    const py = readFileSync(
      path.join(__dirname, '../operator/hermes-smd-overlay/shared/reply_could_not.py'),
      'utf8'
    )
    const block = /^CODES = frozenset\(\s*\{([^}]*)\}/m.exec(py)
    expect(block).not.toBeNull()
    const seat = [...(block?.[1] ?? '').matchAll(/"([a-z_]+)"/g)].map((m) => m[1]).sort()
    expect(seat.length).toBeGreaterThan(0)
    expect([...COULD_NOT_CODES].sort()).toEqual([...seat, 'other'].sort())
  })
})

describe('tasksQueued', () => {
  it('names each known kind of work a turn submitted, once, sorted; ignores the rest', () => {
    expect(tasksQueued([])).toBe('')
    expect(tasksQueued(['medchron_job_status', 'read_file'])).toBe('')
    expect(tasksQueued(['medchron_job_submit'])).toBe('medchron')
    expect(tasksQueued(['drafting_job_submit', 'demand_job_submit', 'drafting_job_submit'])).toBe(
      'demand,drafting'
    )
    expect(tasksQueued(['unknown_job_submit', 'litigation_job_submit'])).toBe('litigation')
    expect(tasksQueued(['staff_reassign'])).toBe('litigation')
    expect(tasksQueued(['staff_reassign_move'])).toBe('litigation')
    // A retired kind of work's submit names nothing (the case file kind of work, 2026-12-09).
    expect(tasksQueued(['casefile_job_submit'])).toBe('')
    // The same submits by their later names.
    expect(tasksQueued(['drafting_task_submit', 'demand_task_submit'])).toBe('demand,drafting')
    expect(tasksQueued(['drafting_job_submit', 'drafting_task_submit'])).toBe('drafting')
    expect(tasksQueued(['medchron_task_status', 'casefile_task_submit'])).toBe('')
  })
})

describe('parseRequestCard: the lane_unproven card (0125)', () => {
  it('accepts a held-task card and an in-turn first-use card', () => {
    const held = parseRequestCard(waitingBody())
    expect(held.ok && held.card.unproven).toEqual({
      taskKind: 'document-drafter.discovery_set',
      workKind: 'drafting',
      heldTask: HELD,
      why: 'never_proven',
    })
    const inTurn = parseRequestCard(
      waitingBody({
        card_key: `${HASH}:lane_unproven:file-work-requests`,
        work_kind: {
          key: 'file-work-requests',
          task_work_kind: null,
          held_task: null,
          why: 'never_proven',
        },
      })
    )
    expect(inTurn.ok && inTurn.card.unproven?.heldTask).toBeNull()
  })

  it.each([
    [
      'the key names a different kind of work',
      { card_key: `${HASH}:lane_unproven:demand-letter-drafter` },
    ],
    ['no `work_kind` object', { work_kind: null }],
    [
      'a task id that is not one',
      {
        work_kind: {
          key: 'document-drafter.discovery_set',
          task_work_kind: 'drafting',
          held_task: 'x',
          why: 'never_proven',
        },
      },
    ],
    [
      'a held task with no kind of work',
      {
        work_kind: {
          key: 'document-drafter.discovery_set',
          task_work_kind: null,
          held_task: HELD,
          why: 'never_proven',
        },
      },
    ],
    [
      'an unknown why',
      {
        work_kind: {
          key: 'document-drafter.discovery_set',
          task_work_kind: 'drafting',
          held_task: HELD,
          why: 'because',
        },
      },
    ],
  ])('refuses %s', (_name, overrides) => {
    const r = parseRequestCard(waitingBody(overrides))
    expect(r.ok).toBe(false)
  })

  it('no other card kind may carry a kind of work', () => {
    const r = parseRequestCard(body({ work_kind: waitingBody().work_kind }))
    expect(r.ok === false && r.field).toBe('work_kind')
  })
})

describe('the email', () => {
  it('says a wait the way a person would', () => {
    expect(minutes(1)).toBe('1 minute')
    expect(minutes(89)).toBe('89 minutes')
    expect(minutes(90)).toBe('2 hours')
    expect(minutes(1910)).toBe('32 hours')
    expect(minutes(2880)).toBe('2 days')
  })

  it('subject lines per kind, with the subject cut to 70', () => {
    expect(cardSubject(SLUG, parsed())).toBe(
      `[SMD Ops] ${SLUG}: answered in 12m: ${WHO}: ${SUBJECT}`
    )
    const alarm = parsed({
      card_key: `${HASH}:no_reply`,
      kind: 'no_reply',
      minutes: 31,
      reply_opening: null,
    })
    expect(cardSubject(SLUG, alarm)).toMatch(/^\[SMD Ops\] card-co: NO REPLY after 31m: /)
    const task = parsed({
      card_key: `${HASH}:job_done`,
      kind: 'job_done',
      task: { work_kind: 'demand', state: 'delivered', reason: null },
      subject: 'z'.repeat(150),
    })
    const s = cardSubject(SLUG, task)
    const head = `[SMD Ops] card-co: demand delivered: ${WHO}: `
    expect(s.startsWith(head)).toBe(true)
    expect(s.length).toBe(head.length + 70)
  })

  it('the body carries the card and no em dash', () => {
    const text = cardText(SLUG, parsed())
    for (const s of [WHO, SUBJECT, OPENING, MATTER, 'Tools run (2)', 'Refused: 0']) {
      expect(text).toContain(s)
    }
    expect(text).not.toMatch(new RegExp(String.fromCharCode(0x2014)))
  })

  it('a held_reply email leads with the requester words and tells SMD to record the decision', () => {
    const card = parsed(heldReplyBody())
    expect(cardSubject(SLUG, card)).toBe(
      `[SMD Ops] ${SLUG}: REQUESTER WROTE on held chronology: ${WHO}: ${SUBJECT}`
    )
    const text = cardText(SLUG, card)
    for (const s of [
      `Task: medchron ${HELD} is HELD (identity).`,
      'WHAT THEY WROTE',
      WROTE,
      'record the',
      'decision on the seat',
      'will not act on it',
    ]) {
      expect(text).toContain(s)
    }
    expect(text).not.toContain('Reply opening:')
    expect(text).not.toMatch(/—/)
    expect(cardText(SLUG, parsed(heldReplyBody({ request_opening: null })))).toContain(
      '(no words in the message)'
    )
  })

  it('says who asked, what they asked, the reply, and what the Operator did (Captain, 2026-10-27)', () => {
    const request = 'Can you redo the litigation list?\n\nOne sheet per case, please.'
    const reply = 'I cannot change that layout from here.\n\nI have asked SMD to look at it.'
    const card = parsed({
      who: 'chris@firm.example',
      who_name: 'Chris Price',
      request_text: request,
      reply_text: reply,
      tools: [
        'mcp_msgraph_mail_read_message',
        'operations_request',
        'mcp_msgraph_mail_send',
        'litigation_job_submit',
      ],
      actions: [
        { tool: 'mcp_msgraph_mail_read_message', class: 'read', count: 2 },
        { tool: 'operations_request', class: 'internal_write', count: 1 },
        { tool: 'mcp_msgraph_mail_send', class: 'external_send_internal', count: 1 },
        { tool: 'litigation_job_submit', class: 'internal_write', count: 1 },
      ],
    })
    const text = cardText(SLUG, card)
    const at = (s: string) => text.indexOf(s)
    // What a person needs first, then the words, then the agent's half.
    expect(at('WHO: Chris Price,')).toBe(0)
    expect(at('WHAT HAPPENED: ')).toBeGreaterThan(0)
    expect(at('WHAT YOU NEED TO DO: Nothing.')).toBeGreaterThan(at('WHAT HAPPENED: '))
    expect(at('WHAT THEY ASKED')).toBeGreaterThan(at('WHAT YOU NEED TO DO: '))
    expect(at('WHAT THE OPERATOR SAID')).toBeGreaterThan(at('WHAT THEY ASKED'))
    expect(at('DETAILS, for the agent')).toBeGreaterThan(at('WHAT THE OPERATOR SAID'))
    expect(at('Sent:')).toBeGreaterThan(at('DETAILS, for the agent'))
    expect(text).toContain('From: Chris Price <chris@firm.example>')
    // The whole messages, paragraphs kept, never the 300-character opening.
    expect(text).toContain('  Can you redo the litigation list?\n\n  One sheet per case, please.')
    expect(text).toContain(
      '  I cannot change that layout from here.\n\n  I have asked SMD to look at it.'
    )
    expect(text).not.toContain(OPENING)
    // Work grouped by what each tool can do; sends first, reads last.
    expect(at('Sent:')).toBeLessThan(at('Recorded or drafted (nothing sent):'))
    expect(at('Recorded or drafted (nothing sent):')).toBeLessThan(at('Looked up:'))
    expect(text).toContain(
      '  - Microsoft 365: mail read message x2 [mcp_msgraph_mail_read_message]'
    )
    expect(text).toContain('  - operations request [operations_request]')
    expect(text).toContain('Started a task: litigation')
    expect(text).not.toContain('Tools run (')
    // Arizona time, never UTC.
    expect(text).toContain('Received Tue, Oct 6, 8:00 AM MST')
    expect(text).not.toContain('2026-10-06T15:00')
    expect(text).not.toMatch(new RegExp(String.fromCharCode(0x2014)))
  })

  it('a no_reply card labels its words as the note the Operator left, never as something said', () => {
    const note = 'Moved the file. Which depositions are left is not answered.'
    const card = { card_key: `${HASH}:no_reply`, kind: 'no_reply', reply_text: note }
    const text = cardText(SLUG, parsed(card))
    expect(text).toContain(`THE OPERATOR'S NOTE (not sent)`)
    expect(text).toContain(`  ${note}`)
    expect(text).not.toContain('WHAT THE OPERATOR SAID')
  })

  it('a card from an older seat still reads: openings and the raw tool list', () => {
    const text = cardText(SLUG, parsed())
    expect(text).toContain(`WHO: ${WHO},`)
    expect(text).toContain(`  ${OPENING}`)
    expect(text).toContain('Tools run (2): smokeball_get_matter, smokeball_list_documents')
    expect(text).toContain('(the seat did not record the words of this message)')
  })

  it('the wire refuses a malformed action list and accepts none', () => {
    expect(parsed({ actions: null }).actions).toBeNull()
    for (const actions of [
      'read',
      [{ tool: 'BAD TOOL', class: 'read', count: 1 }],
      [{ tool: 'x', class: 'sudo', count: 1 }],
      [{ tool: 'x', class: 'read', count: 0 }],
    ]) {
      const r = parseRequestCard(body({ actions }))
      expect(r.ok === false && r.field).toBe('actions')
    }
    expect(parseRequestCard(body({ who_name: 7 })).ok).toBe(false)
    expect(parseRequestCard(body({ request_text: 7 })).ok).toBe(false)
  })

  it('tool labels are mechanical and Arizona time has no daylight shift', () => {
    expect(toolLabel('mcp_smokeball_create_task')).toBe('Smokeball: create task')
    expect(toolLabel('mcp_unknownsrv_do_thing')).toBe('mcp unknownsrv do thing')
    expect(phoenixTime('2026-07-01T19:00:00Z')).toBe('Wed, Jul 1, 12:00 PM MST')
    expect(phoenixTime('2026-12-01T19:00:00Z')).toBe('Tue, Dec 1, 12:00 PM MST')
  })

  it('names a matter only when the seat named one (no law-firm line on other seats)', () => {
    expect(cardText(SLUG, parsed())).toContain(`Matter: ${MATTER}`)
    expect(cardText(SLUG, parsed({ matter: null }))).not.toContain('Matter:')
  })
})

describe('POST /api/internal/operator-request-card', () => {
  let db: D1Database
  let fetchMock: ReturnType<typeof vi.fn>

  async function seed(): Promise<void> {
    await db
      .prepare(
        `INSERT INTO organizations (id, name, slug, created_at, updated_at)
         VALUES ('org-card', 'Card Org', 'card-org', datetime('now'), datetime('now'))`
      )
      .run()
    await db
      .prepare(
        `INSERT INTO entities (id, org_id, name, slug, stage, stage_changed_at, created_at, updated_at)
         VALUES ('ent-card', 'org-card', ?, ?, 'ongoing', datetime('now'), datetime('now'), datetime('now'))`
      )
      .bind(SLUG, SLUG)
      .run()
    await db
      .prepare(
        `INSERT INTO customer_configs
           (entity_id, org_id, customer_slug, schema_version, personas_json, git_sha, synced_at)
         VALUES ('ent-card', 'org-card', ?, '1.0.0', '[]', 'sha', '2026-10-06T00:00:00Z')`
      )
      .bind(SLUG)
      .run()
  }

  async function post(payload: unknown, key = MACHINE_KEY): Promise<Response> {
    const request = new Request('http://test.local/api/internal/operator-request-card', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${key}`,
        'X-Tenant-Slug': SLUG,
        'Content-Type': 'application/json',
      },
      body: typeof payload === 'string' ? payload : JSON.stringify(payload),
    })
    return POST({ request, params: {}, locals: {} } as unknown as Parameters<typeof POST>[0])
  }

  async function rows(): Promise<Record<string, unknown>[]> {
    const r = await db
      .prepare('SELECT * FROM operator_request_cards')
      .all<Record<string, unknown>>()
    return r.results
  }

  beforeEach(async () => {
    db = createTestD1()
    await runMigrations(db, { files: discoverNumericMigrations(migrationsDir) })
    await seed()
    await seedMachineCredential(db, SLUG, MACHINE_KEY)
    for (const k of Object.keys(testEnv)) delete (testEnv as unknown as Record<string, unknown>)[k]
    Object.assign(testEnv, {
      DB: db,
      RESEND_API_KEY: 're_test',
      ALERT_TO_EMAIL: 'team@smd.services',
      ALERT_FROM_EMAIL: 'SMD Services Ops <team@smd.services>',
    })
    fetchMock = vi.fn(async () => new Response(JSON.stringify({ id: 'r1' }), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  describe("a card said in the Product Definition's words (0161)", () => {
    it('sent again after the seat is renamed is the same card: one row, one email', async () => {
      // FALSIFIER: drop the card_key rewrite in request-card-wire-names.ts and there are two of each.
      const before = waitingBody({
        work_kind: undefined,
        lane: {
          key: 'document-drafter.discovery_set',
          job_lane: 'drafting',
          held_job: HELD,
          why: 'never_proven',
        },
      })
      expect((await post(before)).status).toBe(200)
      const [first] = await rows()
      const again = waitingBody({
        card_key: `${HASH}:task_for_workspace:document-drafter.discovery_set`,
        kind: 'task_for_workspace',
        work_kind: {
          key: 'document-drafter.discovery_set',
          task_work_kind: 'drafting',
          held_task: HELD,
          why: 'never_proven',
        },
      })
      expect((await post(again)).status).toBe(200)
      expect(await rows()).toEqual([first])
      expect(fetchMock).toHaveBeenCalledTimes(1)
    })
  })

  describe('a card reporting success on a seat that is not a customer (0147)', () => {
    async function setKind(kind: string | null): Promise<void> {
      await db
        .prepare('UPDATE customer_configs SET seat_json = ? WHERE customer_slug = ?')
        .bind(kind === null ? null : JSON.stringify({ kind, product: 'operator' }), SLUG)
        .run()
    }

    it('is ledgered and not emailed, and says so', async () => {
      await setKind('proving')
      const res = await post(body())
      expect(res.status).toBe(200)
      expect(await res.json()).toEqual({ ok: true, quiet: true })
      expect(fetchMock).not.toHaveBeenCalled()
      const [row] = await rows()
      expect(row.email_skipped).toBe(1)
      expect(row.status).toBe('pending')
    })

    it.each(['customer', null])('still emails on a seat of kind %s', async (kind) => {
      await setKind(kind)
      expect(await (await post(body())).json()).toEqual({ ok: true })
      expect(fetchMock).toHaveBeenCalledTimes(1)
      expect((await rows())[0].email_skipped).toBe(0)
    })

    it('still emails a reply that told the person it could not do it', async () => {
      await setKind('proving')
      expect(await (await post(body({ could_not: 'cannot_find' }))).json()).toEqual({ ok: true })
      expect(fetchMock).toHaveBeenCalledTimes(1)
    })

    it('a notice nobody asked for is not emailed, even on a customer seat', async () => {
      await setKind('customer')
      const notice = body({
        card_key: `${HASH}:followup-${'b'.repeat(16)}`,
        kind: 'followup',
        subject: '(no request on record)',
      })
      expect(await (await post(notice)).json()).toEqual({ ok: true, quiet: true })
      expect(fetchMock).not.toHaveBeenCalled()
    })

    it('a notice that declined still emails', async () => {
      await setKind('customer')
      const notice = body({
        card_key: `${HASH}:followup-${'c'.repeat(16)}`,
        kind: 'followup',
        subject: '(no request on record)',
        could_not: 'cannot_find',
      })
      expect(await (await post(notice)).json()).toEqual({ ok: true })
      expect(fetchMock).toHaveBeenCalledTimes(1)
    })

    it('a reply that left the client waiting also goes to the Captain (2026-11-25)', async () => {
      // FALSIFIER: send to [ALERT_TO_EMAIL] alone (the code before this fix) and
      // the Captain is not a recipient: the looking-into reply sat 19 hours.
      await setKind('customer')
      await post(body({ could_not: 'looking_into' }))
      expect(fetchMock).toHaveBeenCalledTimes(1)
      const sent = JSON.parse(String((fetchMock.mock.calls[0] as [string, RequestInit])[1].body))
      expect(sent.to).toEqual(['team@smd.services', 'scott@smd.services'])
      expect(String(sent.subject)).toMatch(/^Client waiting: card-co: Pat Paralegal/)
      expect(String(sent.subject)).toContain(SUBJECT)
    })

    it('the Captain address honours its override', async () => {
      Object.assign(testEnv, { CAPTAIN_ALERT_EMAIL: 'ops-lead@smd.services' })
      await post(body({ could_not: 'cannot_attach' }))
      const sent = JSON.parse(String((fetchMock.mock.calls[0] as [string, RequestInit])[1].body))
      expect(sent.to).toEqual(['team@smd.services', 'ops-lead@smd.services'])
    })

    it('an answer, a NO REPLY alarm and a reply to SMD itself go to team@ only', async () => {
      await setKind('customer')
      await post(body())
      await post(
        body({ card_key: `${HASH}:no_reply`, kind: 'no_reply', minutes: 31, reply_opening: null })
      )
      await post(
        body({
          card_key: `${'f'.repeat(64)}:replied`,
          who: 'Ops <team@smd.services>',
          could_not: 'looking_into',
        })
      )
      expect(fetchMock).toHaveBeenCalledTimes(3)
      for (const call of fetchMock.mock.calls as [string, RequestInit][]) {
        const sent = JSON.parse(String(call[1].body))
        expect(sent.to).toEqual(['team@smd.services'])
        expect(String(sent.subject)).toMatch(/^\[SMD Ops\] /)
      }
    })

    it('emails the alarm for mail the Operator has not taken in, exactly as the seat writes it', async () => {
      // The seat half asserts it produces this file (test_held_mail.py). A Sentry
      // error for the same email would reach nobody (mail-policy.ts).
      await setKind('customer')
      const card = JSON.parse(
        readFileSync(
          path.resolve(
            __dirname,
            '../operator/hermes-smd-overlay/tests/fixtures/held_mail_card.json'
          ),
          'utf8'
        )
      )
      expect((await post(card)).status).toBe(200)
      expect(fetchMock).toHaveBeenCalledTimes(1)
      const sent = JSON.parse(String((fetchMock.mock.calls[0] as [string, RequestInit])[1].body))
      expect(sent.to).toEqual(['team@smd.services'])
      expect(String(sent.subject)).toContain('NO REPLY')
      expect(String(sent.text)).toContain('has not confirmed taking this email in')
      expect(String(sent.text)).toContain('ca0df2c95aa144c1')
    })

    it('still emails the NO REPLY alarm', async () => {
      await setKind('proving')
      await post(
        body({ card_key: `${HASH}:no_reply`, kind: 'no_reply', minutes: 31, reply_opening: null })
      )
      expect(fetchMock).toHaveBeenCalledTimes(1)
    })
  })

  it('a wrong key is 401 and nothing is recorded or sent', async () => {
    const res = await post(body(), 'wrong-key-wrong-key-wrong-key-xx')
    expect(res.status).toBe(401)
    expect(fetchMock).not.toHaveBeenCalled()
    expect(await rows()).toHaveLength(0)
  })

  it('a bad body is 400 naming the field, and nothing is sent', async () => {
    const res = await post(body({ minutes: 'twelve' }))
    expect(res.status).toBe(400)
    const refused: { field?: string } = await res.json()
    expect(refused.field).toBe('minutes')
    expect(fetchMock).not.toHaveBeenCalled()
    expect((await post('not json')).status).toBe(400)
  })

  it('emails the card once to SMD ops with an idempotency key, then reports duplicates', async () => {
    const first = await post(body())
    expect(first.status).toBe(200)
    expect(await first.json()).toEqual({ ok: true })
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('https://api.resend.com/emails')
    const headers = init.headers as Record<string, string>
    expect(headers['Idempotency-Key']).toBe(`${SLUG}:${HASH}:replied`)
    const sent = JSON.parse(String(init.body)) as Record<string, unknown>
    expect(sent.to).toEqual(['team@smd.services'])
    expect(String(sent.subject)).toContain('answered in 12m')
    expect(String(sent.text)).toContain(OPENING)

    const again = await post(body())
    expect(again.status).toBe(200)
    expect(await again.json()).toEqual({ ok: true, duplicate: true })
    expect(fetchMock).toHaveBeenCalledTimes(1)

    const [row] = await rows()
    expect(row.status).toBe('sent')
    expect(row.attempts).toBe(1)
    expect(row.tools_count).toBe(2)
  })

  it('a reply card records the tasks its turn queued; none is empty, never NULL (0134)', async () => {
    // FALSIFIER: drop tasksQueued from recordCard's INSERT and the first row's
    // tasks_queued is NULL, so a queued chronology reads as no task (2026-10-22).
    const queuing = 'd'.repeat(64)
    await post(
      body({
        card_key: `${queuing}:replied`,
        tools: ['smokeball_get_matter', 'medchron_job_submit', 'medchron_job_status'],
      })
    )
    await post(body())
    const byKey = Object.fromEntries((await rows()).map((r) => [r.card_key, r.tasks_queued]))
    expect(byKey[`${queuing}:replied`]).toBe('medchron')
    expect(byKey[`${HASH}:replied`]).toBe('')
  })

  it('a reply card records whether its reply declined; an answer is NULL (0146)', async () => {
    // FALSIFIER: drop couldNot from recordCard's INSERT and the first row's
    // could_not is NULL, so .claude/bin/requests reads the decline as a clean reply.
    const declined = 'e'.repeat(64)
    await post(body({ card_key: `${declined}:replied`, could_not: 'cannot_attach' }))
    await post(body())
    const byKey = Object.fromEntries((await rows()).map((r) => [r.card_key, r.could_not]))
    expect(byKey[`${declined}:replied`]).toBe('cannot_attach')
    expect(byKey[`${HASH}:replied`]).toBeNull()
  })

  it('a task card stores its request kind in task_kind; one without stays NULL (2026-12-01)', async () => {
    // FALSIFIER: write task_kind from card.work_kind only (as before) and the first
    // row's task_kind is NULL.
    const kinded = 'a'.repeat(64)
    const task = { work_kind: 'drafting', state: 'delivered', reason: null }
    const done = { kind: 'job_done', reply_opening: null }
    const k = 'document-drafter.discovery_response'
    expect(
      (
        await post(
          body({ ...done, card_key: `${kinded}:job_done:delivered-1`, task: { ...task, kind: k } })
        )
      ).status
    ).toBe(200)
    expect(
      (await post(body({ ...done, card_key: `${HASH}:job_done:delivered-1`, task }))).status
    ).toBe(200)
    // A lane_unproven card still writes its own key.
    expect((await post(waitingBody())).status).toBe(200)
    // A malformed kind is a 400 naming the field, and nothing is stored.
    const bad = await post(
      body({
        ...done,
        card_key: `${'b'.repeat(64)}:job_done`,
        task: { ...task, kind: 'Not A Key' },
      })
    )
    expect(bad.status).toBe(400)
    expect(await bad.json()).toMatchObject({ field: 'task' })
    const byKey = Object.fromEntries((await rows()).map((r) => [r.card_key, r.task_kind]))
    expect(byKey).toEqual({
      [`${kinded}:job_done:delivered-1`]: k,
      [`${HASH}:job_done:delivered-1`]: null,
      [`${HASH}:lane_unproven:document-drafter.discovery_set`]: 'document-drafter.discovery_set',
    })
  })

  it('every payload the seat posts with a request kind is accepted and stores it (wire fixture)', async () => {
    // tests/fixtures/request-card-job-kind.json is written by the seat side
    // (overlay shared/request_cards.py): the cards exactly as a seat POSTs them.
    const fixture = path.join(path.resolve(__dirname), 'fixtures/request-card-job-kind.json')
    if (!existsSync(fixture)) {
      throw new Error(`missing ${fixture}: the seat side writes it; run once both sides are built`)
    }
    const payloads = JSON.parse(readFileSync(fixture, 'utf8')) as Record<string, unknown>[]
    expect(payloads.length).toBeGreaterThan(0)
    for (const payload of payloads) {
      const r = parseRequestCard(payload)
      expect(r.ok, JSON.stringify(r)).toBe(true)
      expect((await post(payload)).status).toBe(200)
    }
    const stored = Object.fromEntries((await rows()).map((r) => [r.card_key, r.task_kind]))
    const taskCards = payloads.filter((p) => p.kind === 'task_done')
    expect(taskCards.some((p) => (p.task as { kind?: unknown } | null)?.kind)).toBe(true)
    for (const payload of taskCards) {
      const task = payload.task as { kind?: string | null } | null
      // Stored under the key the console has always used, so a card sent before the seat's release is not sent again.
      const key = String(payload.card_key).replace(':task_done', ':job_done')
      expect(stored[key]).toBe(task?.kind ?? null)
    }
  })

  it('a refused send is 502, stays pending, and the retry sends', async () => {
    fetchMock.mockResolvedValueOnce(new Response('nope', { status: 500 }))
    const failed = await post(body())
    expect(failed.status).toBe(502)
    let [row] = await rows()
    expect(row.status).toBe('pending')
    expect(row.attempts).toBe(1)

    const retry = await post(body())
    expect(retry.status).toBe(200)
    ;[row] = await rows()
    expect(row.status).toBe('sent')
    expect(row.attempts).toBe(2)
  })

  it('a drafting task card is recorded and sent for every terminal state (0123)', async () => {
    // FALSIFIER: drop 'drafting' from WORK_KINDS and the parse refuses it (400).
    for (const state of ['delivered', 'failed', 'held'] as const) {
      const key = `${state
        .padEnd(64, '0')
        .replace(/[^0-9a-f]/g, 'a')
        .slice(0, 64)}:job_done`
      const res = await post(
        body({
          card_key: key,
          kind: 'job_done',
          task: { work_kind: 'drafting', state, reason: null },
        })
      )
      expect(res.status, state).toBe(200)
    }
    const recorded = (await rows()).filter((r) => r.work_kind === 'drafting')
    expect(recorded.map((r) => r.task_state).sort()).toEqual(['delivered', 'failed', 'held'])
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })

  it('a litigation task card is recorded and sent for every terminal state (0124)', async () => {
    // FALSIFIER: drop 'litigation' from WORK_KINDS and the parse refuses it (400).
    for (const state of ['delivered', 'failed', 'held'] as const) {
      const key = `${`l${state}`
        .padEnd(64, '0')
        .replace(/[^0-9a-f]/g, 'b')
        .slice(0, 64)}:job_done`
      const res = await post(
        body({
          card_key: key,
          kind: 'job_done',
          task: { work_kind: 'litigation', state, reason: null },
        })
      )
      expect(res.status, state).toBe(200)
    }
    const recorded = (await rows()).filter((r) => r.work_kind === 'litigation')
    expect(recorded.map((r) => r.task_state).sort()).toEqual(['delivered', 'failed', 'held'])
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })

  it('every kind of work a seat can author is recorded, with no table copy of the list (0145)', async () => {
    // FALSIFIER: drop a kind of work from the capability table and the parse refuses it (400);
    // give work_kind its own CHECK list and a kind of work missing from it is a 500.
    const res = await post(
      body({
        card_key: `${'d'.repeat(64)}:job_done`,
        kind: 'job_done',
        task: { work_kind: 'note', state: 'delivered', reason: null },
      })
    )
    expect(res.status).toBe(200)
    const unknown = await post(
      body({
        card_key: `${'e'.repeat(64)}:job_done`,
        kind: 'job_done',
        task: { work_kind: 'not-a-kind', state: 'delivered', reason: null },
      })
    )
    expect(unknown.status).toBe(400)
    expect((await rows()).map((r) => r.work_kind)).toEqual(['note'])
  })

  it('a lane_unproven card is recorded with its kind of work and task kind, and its email says how to prove it (0125)', async () => {
    // FALSIFIER: drop migration 0125 and the kind CHECK rejects the INSERT
    // (500); drop 'lane_unproven' from CARD_KINDS and the parse refuses (400).
    const res = await post(
      waitingBody({
        card_key: `${HASH}:lane_unproven:negotiation-watch`,
        work_kind: {
          key: 'negotiation-watch',
          task_work_kind: 'negotiation',
          held_task: HELD,
          why: 'never_proven',
        },
      })
    )
    expect(res.status).toBe(200)
    const [row] = await rows()
    expect(row).toMatchObject({
      kind: 'lane_unproven',
      task_kind: 'negotiation-watch',
      work_kind: 'negotiation',
    })
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    const sent = JSON.parse(String(init.body)) as { subject: string; text: string }
    expect(sent.subject).toContain('NEW KIND OF ASK, task waiting: negotiation-watch')
    // A kind of work with no proof and no revocation keeps today's card word for word.
    expect(sent.text).toContain(
      [
        'Kind: negotiation-watch is not proven on this seat: it has never been proven on this seat.',
        `The negotiation task ${HELD} is QUEUED and will not run until the kind is proven.`,
        'The requester has the acknowledgement the Operator already sent; nothing more goes out.',
        `Prove it: operator/bin/work-kind-proof.sh ${SLUG} dry-run ${HELD} --wait 3600`,
        'Runbook: docs/runbooks/operator/work-kind-proof.md',
      ].join('\n')
    )
    expect(sent.text).toContain(
      'WHAT HAPPENED: They asked for a kind of task this seat has never done. The task is waiting.'
    )
    expect(sent.text).not.toMatch(/\u2014/)
  })

  it('a task waiting on a kind SMD revoked is the workspace card, never a proof run (2026-12-07)', async () => {
    // The firm's seat, 12:23 MST: a chronology waited on a kind of work revoked at runtime
    // because the Document Deliverables System in the firm's workspace takes that kind, and team@
    // was told the kind was new and to run the dry run down the closed route.
    // FALSIFIER: drop forWorkRunner and the subject reads NEW KIND OF ASK.
    const why =
      'Closed 2026-12-07 on the Captain yes: the work runner in the firm workspace takes this kind.'
    const res = await post(
      waitingBody({
        card_key: `${HASH}:lane_unproven:medical-chronology-maintainer`,
        matter: '24-118',
        work_kind: {
          key: 'medical-chronology-maintainer',
          task_work_kind: 'medchron',
          held_task: HELD,
          why: 'revoked',
          revoked_why: why,
          revoked_at: '2026-12-07T15:02:11Z',
          revoked_taken_by: 'workrunner',
        },
      })
    )
    expect(res.status).toBe(200)
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    const sent = JSON.parse(String(init.body)) as { subject: string; text: string }
    expect(sent.subject).toContain(
      `[SMD Ops] ${SLUG}: Task waiting for the Document Deliverables System: medical-chronology-maintainer`
    )
    expect(sent.text).toContain(
      [
        `Task: ${HELD} (medical-chronology-maintainer), matter 24-118.`,
        `The seat's older route for this kind was closed on 2026-12-07 ("${why}").`,
        'The Document Deliverables System picks it up from the seat and replies in the thread.',
        'If it is still waiting after 30 minutes, look on the ops workspace: docs/handbook/ops-machine.md, ' +
          '"Document requests the workspace finishes by itself".',
      ].join('\n')
    )
    expect(sent.text).toContain(
      'WHAT YOU NEED TO DO: Nothing yet. If it is still waiting after 30 minutes, give this email to an agent.'
    )
    expect(sent.subject).not.toContain('NEW KIND OF ASK')
    expect(sent.text).not.toContain('dry-run')
    expect(sent.text).not.toContain('never')
    expect(sent.text).not.toMatch(/\u2014/)
  })

  it('a kind closed with no one named to take it is a closed-kind card, never the workspace (2026-12-07)', async () => {
    // A kind of work revoked for a defect: no `taken_by`. FALSIFIER: treat every revoked kind of work
    // as the workspace's and this card says the firm's workspace takes the task.
    const why = 'Closed 2026-12-07: the list filed to the wrong folder; fix first.'
    const res = await post(
      waitingBody({
        card_key: `${HASH}:lane_unproven:litigation-status`,
        work_kind: {
          key: 'litigation-status',
          task_work_kind: 'litigation',
          held_task: HELD,
          why: 'revoked',
          revoked_why: why,
          revoked_at: '2026-12-07T16:40:00Z',
        },
      })
    )
    expect(res.status).toBe(200)
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    const sent = JSON.parse(String(init.body)) as { subject: string; text: string }
    expect(sent.subject).toContain(
      `[SMD Ops] ${SLUG}: Task waiting: this kind is closed on this seat: litigation-status`
    )
    expect(sent.text).toContain('WHAT YOU NEED TO DO: Give this email to an agent.')
    expect(sent.text).toContain(
      [
        `Task: ${HELD} (litigation-status), matter UNIQUEMATTERMARK 2026-001.`,
        `The seat's older route for this kind was closed on 2026-12-07 ("${why}").`,
        'Nothing on the seat takes this kind while it is closed. Re-opening it is a decision for SMD.',
      ].join('\n')
    )
    for (const never of [
      'Document Deliverables System',
      "firm's workspace",
      'dry-run',
      'NEW KIND OF ASK',
      'never',
    ]) {
      expect(sent.subject + sent.text).not.toContain(never)
    }
  })

  it('a taken_by other than workrunner is not the workspace card', async () => {
    const res = await post(
      waitingBody({
        card_key: `${HASH}:lane_unproven:litigation-status`,
        work_kind: {
          key: 'litigation-status',
          task_work_kind: 'litigation',
          held_task: HELD,
          why: 'revoked',
          revoked_taken_by: 'someone-else',
        },
      })
    )
    expect(res.status).toBe(200)
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    const sent = JSON.parse(String(init.body)) as { subject: string; text: string }
    expect(sent.subject).toContain(
      'Task waiting: this kind is closed on this seat: litigation-status'
    )
    expect(sent.text).toContain("The seat's older route for this kind was closed.")
  })

  it.each([
    ['drafting', 'document-drafter.memo', 'unreadable'],
    ['drafting', 'document-drafter.a_class_added_later', 'never_proven'],
    ['demand', 'demand-letter-drafter', 'unreadable'],
    ['demand', 'demand-letter-drafter', 'revoked'],
  ])(
    'a queued %s task nothing takes (%s, %s) is a hand-finish card (2026-12-27)',
    async (workKind, key, why) => {
      // FALSIFIER: drop handFinishWords and these read "Prove it: ... dry-run" or
      // "the Document Deliverables System picks it up", neither of which can happen for the kind.
      expect(nothingTakes(key)).toBe(true)
      const res = await post(
        waitingBody({
          card_key: `${HASH}:lane_unproven:${key}`,
          work_kind: {
            key,
            task_work_kind: workKind,
            held_task: HELD,
            why,
            revoked_why: 'finished by the work runner in the workspace',
            revoked_taken_by: 'workrunner',
          },
        })
      )
      expect(res.status).toBe(200)
      const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
      const sent = JSON.parse(String(init.body)) as { subject: string; text: string }
      expect(sent.subject).toContain(`[SMD Ops] ${SLUG}: Task needs a hand finish: ${key}`)
      expect(sent.text).toContain(
        'WHAT YOU NEED TO DO: Give this email to an agent to finish the task by hand. It will not start by itself.'
      )
      expect(sent.text).toContain('repairing the switch file does not release it')
      expect(sent.text).toContain('was not handed to the Document Deliverables System')
      expect(sent.text.includes("The seat's switch file could not be read")).toBe(
        why === 'unreadable'
      )
      expect(sent.text).toContain(`withdraw ${workKind} ${HELD} --by`)
      for (const never of [
        'work runner',
        'picks it up',
        'dry-run',
        'Prove it',
        'NEW KIND OF ASK',
      ]) {
        expect(sent.subject + sent.text).not.toContain(never)
      }
      expect(sent.text).not.toMatch(/\u2014/)
    }
  )

  it.each(['medical-chronology-maintainer', 'negotiation-watch', 'litigation-status'])(
    'a kind of work something still takes keeps its words when the file is unreadable: %s',
    async (key) => {
      expect(nothingTakes(key)).toBe(false)
      await post(
        waitingBody({
          card_key: `${HASH}:lane_unproven:${key}`,
          work_kind: { key, task_work_kind: 'medchron', held_task: HELD, why: 'unreadable' },
        })
      )
      const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
      const sent = JSON.parse(String(init.body)) as { subject: string; text: string }
      expect(sent.subject).toContain(`NEW KIND OF ASK, task waiting: ${key}`)
      expect(sent.text).toContain('Prove it: operator/bin/work-kind-proof.sh')
      expect(sent.text).not.toContain('hand finish')
    }
  )

  it('a first-use card never claims the Operator did nothing (2026-10-30)', async () => {
    // FALSIFIER: print the tallies for lane_unproven again and this card reads
    // "No tools ran" and "Replies sent: 0", which the seat sets by construction.
    const res = await post(
      waitingBody({
        card_key: `${HASH}:lane_unproven:file-work-requests`,
        work_kind: {
          key: 'file-work-requests',
          task_work_kind: null,
          held_task: null,
          why: 'never_proven',
        },
      })
    )
    expect(res.status).toBe(200)
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    const sent = JSON.parse(String(init.body)) as { subject: string; text: string }
    expect(sent.subject).toContain('NEW KIND OF ASK, first use: file-work-requests')
    expect(sent.text).toContain("Not counted on this card. The request's first-reply card")
    expect(sent.text).toContain("on this request's first-reply card")
    expect(sent.text).not.toContain('No tools ran')
    expect(sent.text).not.toContain('Replies sent:')
  })

  it('a held_reply card is recorded with its held task and emailed with the requester words (0136)', async () => {
    // FALSIFIER: drop migration 0136 and the kind CHECK rejects the INSERT
    // (500); drop 'held_reply' from CARD_KINDS and the parse refuses (400).
    const res = await post(heldReplyBody())
    expect(res.status).toBe(200)
    const [row] = await rows()
    expect(row).toMatchObject({ kind: 'held_reply', work_kind: 'medchron', task_state: 'held' })
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    const sent = JSON.parse(String(init.body)) as { subject: string; text: string }
    expect(sent.subject).toContain('REQUESTER WROTE on held chronology')
    expect(sent.text).toContain(WROTE)
    expect(sent.text).toContain(HELD)
    // ADR 0052 s5: the words reach the email, never D1.
    expect(JSON.stringify(await rows())).not.toContain('UNIQUEWROTEMARK')
  })

  it('a followup card is recorded and emailed with the later reply words (0141)', async () => {
    // FALSIFIER: drop migration 0141 and the kind CHECK rejects the INSERT
    // (500); drop 'followup' from CARD_KINDS and the parse refuses (400).
    const res = await post(
      body({
        card_key: `${HASH}:followup-${'a'.repeat(16)}`,
        kind: 'followup',
        minutes: 50,
        reply_opening: 'Correction: both records are unreadable UNIQUELATERMARK',
        tools: [],
      })
    )
    expect(res.status).toBe(200)
    const [row] = await rows()
    expect(row).toMatchObject({ kind: 'followup', minutes: 50, work_kind: null })
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    const sent = JSON.parse(String(init.body)) as { subject: string; text: string }
    expect(sent.subject).toBe(`[SMD Ops] ${SLUG}: later reply: ${WHO}: ${SUBJECT}`)
    expect(sent.text).toContain('UNIQUELATERMARK')
    expect(sent.text).toContain('It is what the requester was told')
    expect(sent.text).not.toMatch(/—/)
    expect(JSON.stringify(await rows())).not.toContain('UNIQUELATERMARK')
  })

  it('a followup key must name its kind and carry no task (0141)', async () => {
    const followup = { kind: 'followup', tools: [] }
    // A followup key with the wrong suffix, a followup kind on a replied key,
    // and a followup carrying a task are each a 400, never a partial card.
    expect(
      (await post(body({ ...followup, card_key: `${HASH}:followup-${'a'.repeat(15)}` }))).status
    ).toBe(400)
    expect((await post(body({ ...followup, card_key: `${HASH}:replied` }))).status).toBe(400)
    expect(
      (
        await post(
          body({
            ...followup,
            card_key: `${HASH}:followup-${'b'.repeat(16)}`,
            task: { work_kind: 'medchron', state: 'held', reason: null },
          })
        )
      ).status
    ).toBe(400)
  })

  it('no Resend key is a failure, never a pretend send', async () => {
    delete (testEnv as unknown as Record<string, unknown>).RESEND_API_KEY
    expect((await post(body())).status).toBe(502)
    expect((await rows())[0].status).toBe('pending')
  })

  it('no card text reaches D1 (ADR 0052 s5)', async () => {
    await post(body())
    await post(
      body({
        card_key: `${HASH}:job_done`,
        kind: 'job_done',
        task: { work_kind: 'demand', state: 'held', reason: 'quote_check' },
      })
    )
    const dump = JSON.stringify(await rows())
    await post(
      body({
        card_key: `${HASH}:no_reply`,
        kind: 'no_reply',
        who_name: 'Pat UNIQUENAMEMARK',
        request_text: 'Pull the records UNIQUEREQUESTMARK',
        reply_text: 'Here they are UNIQUEREPLYMARK',
      })
    )
    for (const mark of [
      'UNIQUESUBJECTMARK',
      'UNIQUEOPENINGMARK',
      'UNIQUEMATTERMARK',
      'UNIQUENAMEMARK',
      'UNIQUEREQUESTMARK',
      'UNIQUEREPLYMARK',
      'pat@firm',
    ]) {
      expect(dump).not.toContain(mark)
    }
    const cols = await db
      .prepare("SELECT name FROM pragma_table_info('operator_request_cards')")
      .all<{ name: string }>()
    expect(cols.results.map((c) => c.name).sort()).toEqual(
      [
        'attempts',
        'card_key',
        'could_not',
        'email_skipped',
        'customer_slug',
        'event_at',
        'failed',
        'first_seen_at',
        'kind',
        'work_kind',
        'task_state',
        'task_kind',
        'tasks_queued',
        'minutes',
        'received_at',
        'refused',
        'replies',
        'sent_at',
        'status',
        'tools_count',
      ].sort()
    )
  })
})
