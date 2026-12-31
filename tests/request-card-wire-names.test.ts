/**
 * A request card in the Product Definition's words is the card in the old ones
 * (src/lib/operator/request-card-wire-names.ts), and the table's check takes
 * both (migration 0161). Every value here is invented.
 */

import { beforeEach, describe, expect, it } from 'vitest'
import { resolve } from 'path'
import {
  createTestD1,
  discoverNumericMigrations,
  runMigrations,
} from '@venturecrane/crane-test-harness'
import type { D1Database } from '@cloudflare/workers-types'
import { withKnownCardNames } from '../src/lib/operator/request-card-wire-names'
import { parseRequestCard } from '../src/lib/operator/request-card'

const HASH = 'a'.repeat(64)
const TASK = '01M4RW99P9XHWPJ228MSSWEXGG'

const base = {
  received_at: '2026-10-06T15:00:00.000Z',
  event_at: '2026-10-06T15:30:00.000Z',
  who: 'Pat <pat@firm.example>',
  subject: 'An invented subject',
  reply_opening: null,
  request_opening: 'Invented words.',
  matter: null,
  tools: [],
  replies: 0,
  refused: 0,
  failed: 0,
  minutes: 30,
}

/** [name, the card in the old words, the same card in the new ones] */
const CARDS: [string, Record<string, unknown>, Record<string, unknown>][] = [
  [
    'a task that ended',
    {
      card_key: `${HASH}:job_done:delivered-1`,
      kind: 'job_done',
      job: { lane: 'medchron', state: 'delivered', id: TASK },
    },
    {
      card_key: `${HASH}:task_done:delivered-1`,
      kind: 'task_done',
      task: { work_kind: 'medchron', state: 'delivered', id: TASK },
    },
  ],
  [
    'a task that waits for the workspace',
    {
      card_key: `${HASH}:lane_unproven:document-drafter.memo`,
      kind: 'lane_unproven',
      lane: { key: 'document-drafter.memo', job_lane: 'drafting', held_job: TASK, why: 'revoked' },
    },
    {
      card_key: `${HASH}:task_for_workspace:document-drafter.memo`,
      kind: 'task_for_workspace',
      work_kind: {
        key: 'document-drafter.memo',
        task_work_kind: 'drafting',
        held_task: TASK,
        why: 'revoked',
      },
    },
  ],
  [
    'a request handed on after its task stopped',
    {
      card_key: `${HASH}:handed`,
      kind: 'handed',
      handover: {
        lane: 'drafting',
        reason: 'job_stopped',
        added: false,
        claimed: false,
        ending: null,
        reply_sent: null,
      },
    },
    {
      card_key: `${HASH}:handed`,
      kind: 'handed',
      handed: {
        work_kind: 'drafting',
        reason: 'task_stopped',
        added: false,
        claimed: false,
        ending: null,
        reply_sent: null,
      },
    },
  ],
]

describe('withKnownCardNames', () => {
  it.each(CARDS)('%s: both spellings are one card', (_name, old, now) => {
    const stored = { card_key: old.card_key, kind: old.kind }
    expect(withKnownCardNames({ ...base, ...now })).toEqual({ ...base, ...now, ...stored })
    expect(withKnownCardNames({ ...base, ...old })).toEqual({ ...base, ...now, ...stored })
    expect(parseRequestCard({ ...base, ...now })).toEqual(parseRequestCard({ ...base, ...old }))
  })

  it.each(CARDS)('%s: the parser takes it', (_name, _old, now) => {
    expect(parseRequestCard({ ...base, ...now })).toMatchObject({ ok: true })
  })

  it('a card that says a word both ways keeps the known one, and other text is untouched', () => {
    const said = {
      ...base,
      kind: 'replied',
      task: null,
      job: { lane: 'x' },
      subject: 'job_stopped',
    }
    expect(withKnownCardNames(said)).toEqual({
      ...base,
      kind: 'replied',
      task: null,
      subject: 'job_stopped',
    })
    const odd = { ...base, card_key: `${HASH}:task_done_later`, kind: 'toString' }
    expect(withKnownCardNames(odd)).toEqual(odd)
  })
})

describe('migration 0161', () => {
  const files = discoverNumericMigrations(resolve(__dirname, '../migrations'))
  const numberOf = (f: string) => Number(/(\d+)_[^/]*$/.exec(f)?.[1])
  const DOWN = resolve(__dirname, '../migrations/rollbacks/0161_request_card_task_kinds_down.sql')
  let db: D1Database

  const add = (key: string, kind: string, minutes = 1) =>
    db
      .prepare(
        `INSERT INTO operator_request_cards
           (customer_slug, card_key, kind, received_at, event_at, minutes, work_kind, tasks_queued)
         VALUES ('acme', ?, ?, '2026-10-06', '2026-10-06', ?, 'medchron', 'medchron')`
      )
      .bind(key, kind, minutes)
      .run()
  const all = async (sql: string) => (await db.prepare(sql).all()).results
  const stored = () => all('SELECT * FROM operator_request_cards ORDER BY card_key')
  const schema = async () =>
    (
      await all(
        "SELECT name, sql FROM sqlite_master WHERE tbl_name = 'operator_request_cards' AND sql IS NOT NULL ORDER BY name"
      )
    ).map((r) => String(r.sql).replace(/["\s]+/g, ' '))

  beforeEach(async () => {
    db = createTestD1()
    await runMigrations(db, { files: files.filter((f) => numberOf(f) < 161) })
  })

  it('keeps every row and column, and takes both names of the two kinds', async () => {
    await add(`${HASH}:job_done:delivered-1`, 'job_done')
    await add(`${HASH}:replied`, 'replied')
    const columns = await all(
      "SELECT name FROM pragma_table_info('operator_request_cards') ORDER BY name"
    )
    const before = await stored()
    await expect(add('x', 'task_done')).rejects.toThrow(/CHECK/)
    await runMigrations(db, { files: files.filter((f) => numberOf(f) === 161) })
    expect(await stored()).toEqual(before)
    expect(
      await all("SELECT name FROM pragma_table_info('operator_request_cards') ORDER BY name")
    ).toEqual(columns)
    await add('x', 'task_done')
    await add('y', 'task_for_workspace')
    await expect(add('z', 'invented')).rejects.toThrow(/CHECK/)
  })

  it('rolls back to the same table, each new kind under its old name, no event twice', async () => {
    const before = await schema()
    await runMigrations(db, { files: files.filter((f) => numberOf(f) === 161) })
    await add(`${HASH}:task_done:delivered-1`, 'task_done', 2)
    await add(`${HASH}:job_done:delivered-1`, 'job_done', 1)
    await add(`${HASH}:task_for_workspace:k`, 'task_for_workspace', 3)
    await runMigrations(db, { files: [DOWN] })
    expect((await stored()).map((r) => [r.card_key, r.kind, r.minutes])).toEqual([
      [`${HASH}:job_done:delivered-1`, 'job_done', 1],
      [`${HASH}:lane_unproven:k`, 'lane_unproven', 3],
    ])
    expect(await schema()).toEqual(before)
  })
})
