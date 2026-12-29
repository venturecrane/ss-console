/**
 * A request the seat handed to the firm's workspace is carded (migration 0155).
 *
 * The seat writes tests/fixtures/request-card-handed.json (overlay
 * tests/test_handed_cards.py): the handed, handed_done and handed_waiting
 * cards exactly as it POSTs them, every value invented. Each must parse, be
 * recorded with numbers and keys only (ADR 0052 s5), and reach team@ alone as
 * an email that says what happened in plain words.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  createTestD1,
  discoverNumericMigrations,
  runMigrations,
  installWorkerdPolyfills,
} from '@venturecrane/crane-test-harness'
import path from 'node:path'
import { readFileSync } from 'node:fs'
import { env as testEnv } from 'cloudflare:workers'
import { seedMachineCredential } from './helpers/machine-credential'
import { POST } from '../src/pages/api/internal/operator-request-card'
import { cardRecipients, cardSubject, cardText } from '../src/lib/operator/request-card-email'
import { parseRequestCard, type RequestCard } from '../src/lib/operator/request-card'
import { cardReportsSuccess } from '../src/lib/operator/request-card-quiet'

installWorkerdPolyfills()

const root = path.resolve(__dirname, '..')
const migrationsDir = path.join(root, 'migrations')
const MACHINE_KEY = 'test-machine-request-card-key-32ch'
const SLUG = 'handed-co'

const FIXTURE = JSON.parse(
  readFileSync(path.join(root, 'tests/fixtures/request-card-handed.json'), 'utf8')
) as Record<string, unknown>[]

function card(kind: string, subject?: string): Record<string, unknown> {
  const found = FIXTURE.find((c) => c.kind === kind && (!subject || c.subject === subject))
  if (!found) throw new Error(`no ${kind} card in the fixture`)
  return found
}

function parsed(body: Record<string, unknown>): RequestCard {
  const r = parseRequestCard(body)
  if (!r.ok) throw new Error(`parse failed on ${r.field}`)
  return r.card
}

describe('the handed cards, as the seat posts them', () => {
  it('every card in the seat fixture parses', () => {
    expect(FIXTURE.map((c) => c.kind).sort()).toEqual([
      'handed',
      'handed',
      'handed_done',
      'handed_waiting',
    ])
    for (const body of FIXTURE) expect(parseRequestCard(body).ok, String(body.kind)).toBe(true)
  })

  it('a handed card says which system has it, and why', () => {
    const c = parsed(card('handed', 'Invented subject line'))
    expect(cardSubject(SLUG, c)).toBe(
      `[SMD Ops] ${SLUG}: handed to the Document Deliverables System: associate@lawfirm.example: Invented subject line`
    )
    const text = cardText(SLUG, c)
    expect(text).toContain(
      'WHAT HAPPENED: The Operator handed it to the Document Deliverables System, because it asked for work that system does.'
    )
    expect(text).toContain(
      'WHAT YOU NEED TO DO: Nothing. You get another email when it is finished.'
    )
    expect(text).toContain('Invented words of the request.')
    expect(text).toContain('Why it was handed over: request. Kind of work: drafting.')
  })

  it('the delivered card says the reply reached them, and needs nothing', () => {
    const c = parsed(card('handed_done'))
    expect(cardSubject(SLUG, c)).toContain(': delivered by the Document Deliverables System: ')
    expect(cardText(SLUG, c)).toContain(
      'The Document Deliverables System finished it and its reply reached them'
    )
    expect(cardText(SLUG, c)).not.toContain('No tools ran')
    expect(cardText(SLUG, c)).not.toContain('Replies sent: 0')
    expect(cardReportsSuccess(c)).toBe(true)
  })

  it('a handed request nobody picked up is a NO REPLY that asks for an agent', () => {
    const c = parsed(card('handed_waiting'))
    expect(cardSubject(SLUG, c)).toContain(
      'NO REPLY after 72m, the Document Deliverables System has not started'
    )
    const text = cardText(SLUG, c)
    expect(text).toContain('because nothing had answered it in 30 minutes')
    expect(text).toContain('WHAT YOU NEED TO DO: Someone needs to answer them.')
    expect(cardReportsSuccess(c)).toBe(false)
  })

  it('a could-not ending and a delivery with no reply recorded are failures (variation)', () => {
    const done = card('handed_done')
    const couldNot = parsed({
      ...done,
      handover: { ...(done.handover as object), ending: 'could_not', reply_sent: false },
      job: { ...(done.job as object), state: 'failed', reason: 'could_not' },
    })
    expect(cardSubject(SLUG, couldNot)).toContain(
      'COULD NOT be finished by the Document Deliverables System'
    )
    expect(cardReportsSuccess(couldNot)).toBe(false)
    const silent = parsed({
      ...done,
      handover: { ...(done.handover as object), reply_sent: false },
    })
    expect(cardSubject(SLUG, silent)).toContain(
      ': filed by the Document Deliverables System, NO REPLY RECORDED: '
    )
    expect(cardText(SLUG, silent)).toContain('but no reply to them is recorded as sent')
    expect(cardText(SLUG, silent)).toContain('Someone needs to answer them')
  })

  it('an ending that delivered nothing never says delivered (variation)', () => {
    const done = card('handed_done')
    const ending = (e: string) =>
      cardSubject(
        SLUG,
        parsed({
          ...done,
          job: null,
          handover: { ...(done.handover as object), ending: e, reply_sent: false },
        })
      )
    expect(ending('nothing_asked')).toContain(': nothing was asked for: ')
    expect(ending('closed')).toContain(': hand-over closed: ')
    expect(ending('already_answered')).not.toContain('delivered')
  })

  it('the workspace is named only as the place to go and look', () => {
    for (const body of FIXTURE) {
      const c = parsed(body)
      const said = `${cardSubject(SLUG, c)}\n${cardText(SLUG, c)}`
      expect(said.replaceAll('Look on the ops workspace', '')).not.toMatch(/workspace/i)
    }
  })

  it('card emails go to team@ only, never to the firm', () => {
    for (const body of FIXTURE) {
      expect(cardRecipients({ ALERT_TO_EMAIL: 'team@smd.services' }, parsed(body))).toEqual([
        'team@smd.services',
      ])
    }
  })

  it('a malformed hand-over is a 400 field, never a partial card', () => {
    const h = card('handed')
    const bad = (handover: unknown) => parseRequestCard({ ...h, handover })
    expect(bad(undefined)).toEqual({ ok: false, field: 'handover' })
    expect(bad({ ...(h.handover as object), reason: 'Invented Reason' })).toEqual({
      ok: false,
      field: 'handover',
    })
    // Only a handed_done card names an ending.
    expect(bad({ ...(h.handover as object), ending: 'delivered' })).toEqual({
      ok: false,
      field: 'handover',
    })
    // Another kind carries no hand-over.
    const replied = {
      ...h,
      kind: 'replied',
      card_key: String(h.card_key).replace(':handed', ':replied'),
    }
    expect(parseRequestCard(replied)).toEqual({ ok: false, field: 'handover' })
    // A handed card carries no job; a handed_done may.
    expect(parseRequestCard({ ...h, job: card('handed_done').job })).toEqual({
      ok: false,
      field: 'job',
    })
  })
})

describe('POST a handed card (0155)', () => {
  let db: D1Database
  let fetchMock: ReturnType<typeof vi.fn>

  beforeEach(async () => {
    db = createTestD1()
    await runMigrations(db, { files: discoverNumericMigrations(migrationsDir) })
    await db
      .prepare(
        `INSERT INTO organizations (id, name, slug, created_at, updated_at)
         VALUES ('org-h', 'Handed Org', 'handed-org', datetime('now'), datetime('now'))`
      )
      .run()
    await db
      .prepare(
        `INSERT INTO entities (id, org_id, name, slug, stage, stage_changed_at, created_at, updated_at)
         VALUES ('ent-h', 'org-h', ?, ?, 'ongoing', datetime('now'), datetime('now'), datetime('now'))`
      )
      .bind(SLUG, SLUG)
      .run()
    await db
      .prepare(
        `INSERT INTO customer_configs
           (entity_id, org_id, customer_slug, schema_version, personas_json, git_sha, synced_at, seat_json)
         VALUES ('ent-h', 'org-h', ?, '1.0.0', '[]', 'sha', '2026-12-01T00:00:00Z', ?)`
      )
      .bind(SLUG, JSON.stringify({ kind: 'customer', product: 'operator' }))
      .run()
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

  async function post(payload: unknown): Promise<Response> {
    const request = new Request('http://test.local/api/internal/operator-request-card', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${MACHINE_KEY}`,
        'X-Tenant-Slug': SLUG,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
    })
    return POST({ request, params: {}, locals: {} } as unknown as Parameters<typeof POST>[0])
  }

  it('every card the seat posts is recorded and emailed once, with numbers only in D1', async () => {
    // FALSIFIER: drop migration 0155 and the kind CHECK rejects the INSERT (500);
    // drop the handed kinds from CARD_KINDS and the parse refuses (400).
    for (const body of FIXTURE) expect((await post(body)).status, String(body.kind)).toBe(200)
    expect(fetchMock).toHaveBeenCalledTimes(FIXTURE.length)
    const rows = (
      await db
        .prepare(
          'SELECT kind, work_kind, task_state, status FROM operator_request_cards ORDER BY kind'
        )
        .all<Record<string, unknown>>()
    ).results
    expect(rows).toEqual([
      { kind: 'handed', work_kind: 'drafting', task_state: null, status: 'sent' },
      { kind: 'handed', work_kind: null, task_state: null, status: 'sent' },
      { kind: 'handed_done', work_kind: 'drafting', task_state: 'delivered', status: 'sent' },
      { kind: 'handed_waiting', work_kind: null, task_state: null, status: 'sent' },
    ])
    const all = JSON.stringify(
      (await db.prepare('SELECT * FROM operator_request_cards').all()).results
    )
    for (const word of ['Invented', 'lawfirm.example', 'associate']) expect(all).not.toContain(word)
    // A re-post is a duplicate, not a second email.
    expect(await (await post(FIXTURE[0])).json()).toEqual({ ok: true, duplicate: true })
    expect(fetchMock).toHaveBeenCalledTimes(FIXTURE.length)
  })
})
