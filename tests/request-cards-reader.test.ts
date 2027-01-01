/**
 * `.claude/bin/requests`, the terminal reader for Operator request cards
 * (migration 0122).
 *
 * The property that matters is the footer's "still unanswered" count: a NO
 * REPLY alarm whose request has no reply card is a person who asked and got
 * nothing. It is counted per REQUEST (the hash half of the card key), so a
 * reply that lands after the alarm clears it and an alarm on another request
 * does not. The subprocess cases run the real wrapper against a SQLite file
 * built from the real migration, and prove a failed read exits 1 with a reason
 * rather than printing as an empty list.
 */

import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { execFileSync } from 'child_process'
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'fs'
import { tmpdir } from 'os'
import { join, resolve } from 'path'
import { discoverNumericMigrations } from '@venturecrane/crane-test-harness'
import {
  fulfilledLabel,
  parseArgs,
  queuedLabel,
  renderLine,
  renderReport,
  summarize,
  type CardRow,
} from '../scripts/request-cards'

const A = 'a'.repeat(64)
const B = 'b'.repeat(64)

function row(key: string, kind: string, overrides: Partial<CardRow> = {}): CardRow {
  return {
    customer_slug: 'card-co',
    card_key: `${key}:${kind}`,
    kind,
    received_at: '2026-10-06T15:00:00.000Z',
    event_at: '2026-10-06T15:30:00.000Z',
    minutes: 30,
    tools_count: 0,
    replies: 0,
    refused: 0,
    failed: 0,
    work_kind: null,
    task_state: null,
    status: 'sent',
    attempts: 1,
    ...overrides,
  }
}

describe("a card stored in the Product Definition's words (0161)", () => {
  it('is read and counted as the same card', () => {
    const report = (done: string, waits: string) => {
      const rows = [
        row(A, done, { work_kind: 'medchron', task_state: 'delivered' }),
        row(B, waits, { work_kind: 'medchron' }),
      ]
      const { taskEndings, newKinds } = summarize(rows)
      return { taskEndings, newKinds, waiting: renderLine(rows[1]).replace(waits, 'KIND') }
    }
    const old = report('job_done', 'lane_unproven')
    expect(old).toMatchObject({ taskEndings: 1, newKinds: 1 })
    expect(report('task_done', 'task_for_workspace')).toEqual(old)
  })
})

describe('arguments', () => {
  it('reads client, since and json', () => {
    expect(parseArgs(['--client', 'ashton-price', '--since', '48h', '--json'])).toEqual({
      client: 'ashton-price',
      sinceMs: 48 * 3_600_000,
      json: true,
    })
  })

  it('refuses what it does not understand', () => {
    expect(parseArgs(['--since', 'forever'])).toHaveProperty('error')
    expect(parseArgs(['--client'])).toHaveProperty('error')
    expect(parseArgs(['--client', "x' OR 1=1"])).toHaveProperty('error')
    expect(parseArgs(['--what'])).toHaveProperty('error')
  })
})

describe('the footer', () => {
  it('an alarm cleared by a later reply is not unanswered; one with no reply is', () => {
    const rows = [
      row(A, 'no_reply'),
      row(A, 'replied', { minutes: 41 }),
      row(B, 'no_reply'),
      row(B, 'job_done', { work_kind: 'demand', task_state: 'delivered' }),
    ]
    const s = summarize(rows)
    expect(s).toMatchObject({
      requests: 2,
      noReply: 2,
      replied: 1,
      taskEndings: 1,
      stillUnanswered: 1,
    })
    const text = renderReport(rows, 'then')
    expect(text).toContain('Still unanswered (an alarm with no later reply card): 1.')
    expect(text).toContain('NO REPLY after 30m')
    expect(text).toContain('demand delivered')
  })

  it('a new kind of ask is listed and counted', () => {
    const rows = [
      row(A, 'lane_unproven', {
        work_kind: 'drafting',
        task_kind: 'document-drafter.discovery_set',
      }),
      row(B, 'lane_unproven', { task_kind: 'file-work-requests' }),
    ]
    expect(summarize(rows).newKinds).toBe(2)
    const text = renderReport(rows, 'then')
    expect(text).toContain('NEW KIND document-drafter.discovery_set task waiting')
    expect(text).toContain('NEW KIND file-work-requests first use')
    expect(text).toContain(
      '2 new kinds of ask, 0 requester messages on held tasks, 0 later replies sent.'
    )
  })

  it('a reply line says what the request queued; a pre-0134 card says unknown, never none', () => {
    // FALSIFIER: render a NULL tasks_queued as 'queued none' and the third
    // expectation fails. That conflation is the 2026-10-22 defect: a queued
    // chronology read as "no task" because the only task field was empty.
    expect(queuedLabel(row(A, 'replied', { tasks_queued: 'medchron' }))).toBe('QUEUED medchron')
    expect(queuedLabel(row(A, 'replied', { tasks_queued: '' }))).toBe('queued none')
    expect(queuedLabel(row(A, 'replied', { tasks_queued: null }))).toBe('queued ?')
    expect(queuedLabel(row(A, 'replied'))).toBe('queued ?')
    expect(renderReport([row(A, 'replied', { tasks_queued: 'medchron' })], 'then')).toContain(
      'replied in 30m, QUEUED medchron'
    )
  })

  it('a card deliberately not emailed never reads NOT EMAILED or counts as one (0147)', () => {
    const row = {
      customer_slug: 'pilot',
      card_key: 'k:replied',
      kind: 'replied',
      received_at: '2026-11-02T00:00:00Z',
      event_at: '2026-11-02T00:00:00Z',
      minutes: 1,
      tools_count: 0,
      replies: 1,
      refused: 0,
      failed: 0,
      work_kind: null,
      task_state: null,
      status: 'pending',
      attempts: 0,
    }
    expect(renderLine({ ...row, email_skipped: 1 })).toContain('not emailed (nothing to act on)')
    expect(renderLine({ ...row, email_skipped: 0 })).toContain('NOT EMAILED (0 tries)')
  })

  it('a reply that declined reads NOT FULFILLED with its code; an answer reads as before (0146)', () => {
    // 2026-11-01: "replied in 1m" for a reply that said it could not find any
    // of five records. FALSIFIER: drop fulfilledLabel from outcome() and the
    // report expectation fails.
    expect(fulfilledLabel(row(A, 'replied', { could_not: 'cannot_find' }))).toBe(
      ', NOT FULFILLED (cannot_find)'
    )
    expect(fulfilledLabel(row(A, 'replied', { could_not: null }))).toBe('')
    expect(fulfilledLabel(row(A, 'replied'))).toBe('')
    expect(
      renderReport([row(A, 'replied', { could_not: 'cannot_find', minutes: 1 })], 'then')
    ).toContain('replied in 1m, NOT FULFILLED (cannot_find)')
  })

  it('a requester message on a held task is listed and counted (0136)', () => {
    const rows = [row(A, 'held_reply', { work_kind: 'medchron', task_state: 'held', minutes: 98 })]
    expect(summarize(rows).heldReply).toBe(1)
    const text = renderReport(rows, 'then')
    expect(text).toContain('REQUESTER WROTE on held medchron task at +98m')
    expect(text).toContain('1 requester messages on held tasks, 0 later replies sent.')
  })

  it('a handed request nobody picked up stays unanswered until a reply reached them (0155)', () => {
    const waiting = row(A, 'handed_waiting', { minutes: 40 })
    const couldNot = row(A, 'handed_done', { task_state: 'failed', replies: 0, minutes: 700 })
    expect(summarize([waiting]).stillUnanswered).toBe(1)
    expect(summarize([waiting, couldNot]).stillUnanswered).toBe(1)
    const delivered = row(A, 'handed_done', { task_state: 'delivered', replies: 1, minutes: 90 })
    expect(summarize([waiting, delivered]).stillUnanswered).toBe(0)
    const text = renderReport([row(B, 'handed', { minutes: 2 }), waiting], 'then')
    expect(text).toContain('handed to the Document Deliverables System at +2m')
    expect(text).toContain('NO REPLY after 40m, the Document Deliverables System has not started')
  })

  it('a later reply is listed under its request and counted (0141)', () => {
    const rows = [row(A, 'replied'), row(A, 'followup', { minutes: 50 })]
    const s = summarize(rows)
    expect(s.laterReplies).toBe(1)
    // Grouped under the request it answers: one request, two cards.
    expect(s.requests).toBe(1)
    const text = renderReport(rows, 'then')
    expect(text).toContain('later reply sent at +50m')
    expect(text).toContain('1 later replies sent.')
  })

  it('a card not yet emailed says so', () => {
    const text = renderReport([row(A, 'replied', { status: 'pending', attempts: 3 })], 'then')
    expect(text).toContain('NOT EMAILED (3 tries)')
    expect(text).toContain('Not emailed yet: 1.')
  })

  it('no rows reads as no cards, not as a blank', () => {
    expect(renderReport([], 'then')).toMatch(/no request cards since then/)
  })
})

describe('the CLI as a subprocess', { timeout: 30_000 }, () => {
  const SQLITE_STUB = `#!/usr/bin/env -S node --no-warnings
const { DatabaseSync } = require('node:sqlite')
const db = new DatabaseSync(process.env.REQUESTS_SQLITE)
const results = db.prepare(process.argv[3] || '').all()
process.stdout.write(JSON.stringify([{ results, success: true }]))
`
  let dir: string

  function run(args: string[], env: Record<string, string>): { code: number; out: string } {
    try {
      const out = execFileSync(resolve('.claude/bin/requests'), args, {
        encoding: 'utf8',
        env: { ...process.env, ...env },
        stdio: ['ignore', 'pipe', 'pipe'],
      })
      return { code: 0, out }
    } catch (err) {
      const e = err as { status?: number; stdout?: string; stderr?: string }
      return { code: e.status ?? -1, out: `${e.stdout ?? ''}${e.stderr ?? ''}` }
    }
  }

  beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), 'requests-'))
  })

  afterEach(() => {
    rmSync(dir, { recursive: true, force: true })
  })

  it('a failed read exits 1 with the reason', () => {
    const r = run([], { SS_REQUESTS_D1_CMD: join(dir, 'no-such-binary') })
    expect(r.code).toBe(1)
    expect(r.out).toMatch(/cannot read the request cards/)
  })

  it('lists cards from a database built by the real migration', async () => {
    const { DatabaseSync } = await import('node:sqlite')
    const file = join(dir, 'd1.sqlite')
    const db = new DatabaseSync(file)
    // Every migration, in order: the reader selects the newest columns, so a
    // database short of the one that adds them fails here.
    for (const m of discoverNumericMigrations(resolve('migrations'))) {
      db.exec(readFileSync(m, 'utf8'))
    }
    const recent = new Date(Date.now() - 3_600_000).toISOString()
    const old = new Date(Date.now() - 30 * 86_400_000).toISOString()
    const insert = db.prepare(
      `INSERT INTO operator_request_cards
         (customer_slug, card_key, kind, received_at, event_at, minutes, status, attempts)
       VALUES (?, ?, ?, ?, ?, ?, 'sent', 1)`
    )
    insert.run('ashton-price', `${A}:no_reply`, 'no_reply', recent, recent, 30)
    insert.run('pilot-smokeball', `${B}:replied`, 'replied', recent, recent, 4)
    insert.run('ashton-price', `${B}:replied`, 'replied', old, old, 4)
    db.prepare('UPDATE operator_request_cards SET tasks_queued = ? WHERE customer_slug = ?').run(
      'medchron',
      'pilot-smokeball'
    )
    db.prepare('UPDATE operator_request_cards SET could_not = ? WHERE customer_slug = ?').run(
      'cannot_attach',
      'pilot-smokeball'
    )
    db.close()
    const stub = join(dir, 'd1.cjs')
    writeFileSync(stub, SQLITE_STUB)
    chmodSync(stub, 0o755)
    const env = { SS_REQUESTS_D1_CMD: stub, REQUESTS_SQLITE: file }

    const all = run([], env)
    expect(all.code).toBe(0)
    expect(all.out).toContain('2 requests, 2 cards')
    expect(all.out).toContain('Still unanswered (an alarm with no later reply card): 1.')
    expect(all.out).toContain('QUEUED medchron')
    expect(all.out).toContain('NOT FULFILLED (cannot_attach)')

    const ours = run(['--client', 'smd-services', '--json'], env)
    expect(ours.code).toBe(0)
    const parsed = JSON.parse(ours.out) as { rows: CardRow[] }
    expect(parsed.rows.map((r) => r.customer_slug)).toEqual(['pilot-smokeball'])
    expect(parsed.rows[0].tasks_queued).toBe('medchron')
  })
})

describe('the report names where a request actually lives', () => {
  // Two sessions asked to monitor the A&P Operator read this ledger and then
  // searched Gmail (2026-10-19, 2026-11-02). Every report, empty or not, must
  // point at the seat's request index instead.
  it('ends every report, including an empty one, with the seat source', () => {
    for (const text of [renderReport([], 'then'), renderReport([row(A, 'replied')], 'then')]) {
      expect(text).toContain('/opt/data/requests.db')
      expect(text).toContain('ops-requests <client>')
      expect(text).toMatch(/Never Gmail/)
    }
  })
})
