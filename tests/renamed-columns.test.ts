/**
 * Migration 0156 and the writers that fill each renamed column under both names.
 *
 * The fault this guards: an old column and its new one holding different values,
 * which would make every reader change its answer the day it moves over.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import {
  createTestD1,
  discoverNumericMigrations,
  installWorkerdPolyfills,
  runMigrations,
} from '@venturecrane/crane-test-harness'
import { env as testEnv } from 'cloudflare:workers'

import { ORG_ID } from '../src/lib/constants'
import { NEW_COLUMN_NAME } from '../src/lib/db/renamed-columns'
import {
  CARD_KINDS,
  JOB_LANES,
  JOB_STATES,
  recordCard,
  type RequestCard,
} from '../src/lib/operator/request-card'
import { POST as heartbeat } from '../src/pages/api/internal/heartbeat'
import { seedMachineCredential } from './helpers/machine-credential'

installWorkerdPolyfills()

const SLUG = 'seat-one'
const KEY = 'test-machine-key-for-renamed-columns'
const ALL = discoverNumericMigrations(path.resolve(__dirname, '../migrations'))
const numberOf = (file: string) => Number(path.basename(file).slice(0, 4))
const BEFORE = ALL.filter((f) => numberOf(f) < 156)
const THIS = ALL.filter((f) => numberOf(f) === 156)
const ROLLBACK = path.resolve(
  __dirname,
  '../migrations/rollbacks/0156_product_definition_columns_down.sql'
)
const TABLES = ['operator_request_cards', 'fleet_status'] as const

let db: D1Database

async function pairsOf(table: string): Promise<[string, string][]> {
  const { results } = await db
    .prepare('SELECT name FROM pragma_table_info(?)')
    .bind(table)
    .all<{ name: string }>()
  const names = new Set(results.map((r) => r.name))
  return Object.entries(NEW_COLUMN_NAME).filter(([old]) => names.has(old))
}

/** Rows of `table` where any new column differs from its old one, NULL and '' told apart. */
async function differing(table: string): Promise<unknown[]> {
  const pairs = await pairsOf(table)
  const where = pairs.map(([old, now]) => `${now} IS NOT ${old}`).join(' OR ')
  return (await db.prepare(`SELECT * FROM ${table} WHERE ${where}`).all()).results
}

async function count(table: string): Promise<number> {
  return (await db.prepare(`SELECT COUNT(*) AS n FROM ${table}`).first<{ n: number }>())!.n
}

async function seedSeat(): Promise<void> {
  await db
    .prepare("INSERT OR IGNORE INTO organizations (id, name, slug) VALUES (?, 'O', 'o')")
    .bind(ORG_ID)
    .run()
  await db
    .prepare("INSERT INTO entities (id, org_id, name, slug) VALUES ('ent', ?, 'Firm', 'firm')")
    .bind(ORG_ID)
    .run()
  await db
    .prepare(
      `INSERT INTO customer_configs
         (entity_id, org_id, customer_slug, schema_version, personas_json, git_sha, synced_at)
       VALUES ('ent', ?, ?, '1.0.0', '[]', 'sha', '2026-12-27T00:00:00Z')`
    )
    .bind(ORG_ID, SLUG)
    .run()
}

/** The columns the Worker before 0156 names, in its own statement shape. */
async function oldCardInsert(key: string, laneKey: string | null, queued: string | null) {
  await db
    .prepare(
      `INSERT INTO operator_request_cards
         (customer_slug, card_key, kind, received_at, event_at, minutes, tools_count,
          replies, refused, failed, job_lane, job_state, lane_key, jobs_queued, could_not)
       VALUES (?, ?, 'job_done', 't', 't', 1, 0, 0, 0, 0, 'drafting', 'held', ?, ?, NULL)
       ON CONFLICT (customer_slug, card_key) DO NOTHING`
    )
    .bind(SLUG, key, laneKey, queued)
    .run()
}

async function oldStatusUpsert(slug: string, running: number | null, queued: number | null) {
  await db
    .prepare(
      `INSERT INTO fleet_status
         (entity_id, customer_slug, heartbeat_status, scheduler_job_count, jobs_running, jobs_queued)
       VALUES ('ent', ?, 'green', 7, ?, ?)
       ON CONFLICT(customer_slug) DO UPDATE SET
         jobs_running = excluded.jobs_running, jobs_queued = excluded.jobs_queued`
    )
    .bind(slug, running, queued)
    .run()
}

describe('migration 0156', () => {
  beforeEach(async () => {
    db = createTestD1()
    await runMigrations(db, { files: BEFORE })
    await seedSeat()
    await oldCardInsert('none', null, '')
    await oldCardInsert('unknown', 'a.b', null)
    await oldCardInsert('two', 'x'.repeat(105), 'demand,medchron')
    await oldStatusUpsert('counts', 2, 0)
    await oldStatusUpsert('no-counts', null, null)
  })

  it("copies every value, and keeps '' and NULL apart", async () => {
    await runMigrations(db, { files: THIS })
    for (const table of TABLES) expect(await differing(table)).toEqual([])
    const { results } = await db
      .prepare('SELECT card_key, tasks_queued FROM operator_request_cards ORDER BY card_key')
      .all()
    expect(results).toEqual([
      { card_key: 'none', tasks_queued: '' },
      { card_key: 'two', tasks_queued: 'demand,medchron' },
      { card_key: 'unknown', tasks_queued: null },
    ])
    expect(
      (
        await db
          .prepare(
            'SELECT tasks_running, tasks_queued, scheduler_routine_count FROM fleet_status ORDER BY customer_slug'
          )
          .all()
      ).results
    ).toEqual([
      { tasks_running: 2, tasks_queued: 0, scheduler_routine_count: 7 },
      { tasks_running: null, tasks_queued: null, scheduler_routine_count: 7 },
    ])
  })

  it('leaves a Worker that names only the old columns working', async () => {
    await runMigrations(db, { files: THIS })
    await oldCardInsert('after', 'a.b', '')
    await oldStatusUpsert('counts', 5, 6)
    await oldStatusUpsert('new-seat', 1, 1)
    expect(await count('operator_request_cards')).toBe(4)
    expect(await count('fleet_status')).toBe(3)
  })

  it('refuses in a new column what the old one refuses', async () => {
    await runMigrations(db, { files: THIS })
    for (const [column, value] of [
      ['job_state', 'finished'],
      ['task_state', 'finished'],
      ['lane_key', ''],
      ['task_kind', ''],
      ['lane_key', 'x'.repeat(106)],
      ['task_kind', 'x'.repeat(106)],
    ]) {
      await expect(
        db.prepare(`UPDATE operator_request_cards SET ${column} = ?`).bind(value).run()
      ).rejects.toThrow(/CHECK/)
    }
  })

  it('rolls back to the exact old schema, with every row', async () => {
    const schema = async () =>
      (
        await db
          .prepare(
            `SELECT type, name, tbl_name, sql FROM sqlite_master
              WHERE name NOT LIKE '%migration%' ORDER BY type, name`
          )
          .all<{ type: string; name: string; tbl_name: string; sql: string | null }>()
      ).results.map((r) => ({ ...r, sql: r.sql?.replace(/IF NOT EXISTS /g, '') ?? null }))
    const rows = async () =>
      Promise.all(TABLES.map(async (t) => (await db.prepare(`SELECT * FROM ${t}`).all()).results))
    const before = { schema: await schema(), rows: await rows() }
    await runMigrations(db, { files: THIS })
    expect(await schema()).not.toEqual(before.schema)
    await db.exec(readFileSync(ROLLBACK, 'utf8'))
    expect({ schema: await schema(), rows: await rows() }).toEqual(before)
  })
})

describe('the writers fill both names with the same value', () => {
  beforeEach(async () => {
    db = createTestD1()
    await runMigrations(db, { files: ALL })
    await seedSeat()
    await seedMachineCredential(db, SLUG, KEY)
    Object.assign(testEnv, { DB: db })
  })

  const card = (over: Partial<RequestCard>): RequestCard => ({
    cardKey: 'k',
    kind: 'replied',
    receivedAt: 't',
    eventAt: 't',
    minutes: 1,
    who: 'w',
    whoName: null,
    subject: 's',
    requestText: null,
    replyOpening: null,
    replyText: null,
    requestOpening: null,
    matter: null,
    tools: [],
    actions: null,
    replies: 0,
    refused: 0,
    failed: 0,
    couldNot: null,
    job: null,
    lane: null,
    handover: null,
    textWithheld: false,
    ...over,
  })

  it('every kind of card, with and without a task, a lane and queued work', async () => {
    const jobs: RequestCard['job'][] = [null]
    for (const lane of JOB_LANES) {
      for (const state of JOB_STATES) {
        jobs.push({ lane, state, reason: null, id: null, kind: null })
        jobs.push({ lane, state, reason: null, id: null, kind: 'skill.kind' })
      }
    }
    const lanes: RequestCard['lane'][] = [
      null,
      { key: 'x'.repeat(105), jobLane: JOB_LANES[0], heldJob: null, why: 'never_proven' } as never,
    ]
    const toolSets = [[], JOB_LANES.map((lane) => `${lane}_job_submit`)]
    let n = 0
    for (const kind of CARD_KINDS)
      for (const job of jobs)
        for (const lane of lanes)
          for (const tools of toolSets)
            await recordCard(db, SLUG, card({ cardKey: `k${n++}`, kind, job, lane, tools }))
    for (const lane of [null, ...JOB_LANES]) {
      const handover = { reason: 'any', lane, added: false, claimed: true } as never
      await recordCard(db, SLUG, card({ cardKey: `k${n++}`, kind: 'handed', handover }))
    }

    expect(await count('operator_request_cards')).toBe(n)
    expect(await differing('operator_request_cards')).toEqual([])
    // Not agreement by both being empty: every column was filled somewhere.
    for (const [, now] of await pairsOf('operator_request_cards')) {
      const row = await db
        .prepare(`SELECT COUNT(${now}) AS filled FROM operator_request_cards`)
        .first<{ filled: number }>()
      expect(row!.filled, now).toBeGreaterThan(0)
    }
  })

  it('every heartbeat: counts, zeroes, a field missing, and back to nothing', async () => {
    const beats: Record<string, unknown>[] = [
      { jobs_running: 3, jobs_queued: 2, scheduler_job_count: 9 },
      { jobs_running: 0, jobs_queued: 0, scheduler_job_count: 0 },
      { jobs_running: 4 },
      { jobs_queued: 5 },
      { scheduler_job_count: 6 },
      { jobs_running: 'junk', jobs_queued: -1, scheduler_job_count: 1.5 },
      { jobs_running: 1, jobs_queued: 1, scheduler_job_count: 1 },
      { jobs_running: null, jobs_queued: null, scheduler_job_count: null },
      { jobs_running: 1, jobs_queued: 1, scheduler_job_count: 1 },
      {},
    ]
    const stored: unknown[] = []
    for (const counts of beats) {
      const request = new Request('http://test.local/api/internal/heartbeat', {
        method: 'POST',
        headers: { Authorization: `Bearer ${KEY}`, 'X-Tenant-Slug': SLUG },
        body: JSON.stringify({ heartbeat_ts: new Date().toISOString(), ...counts }),
      })
      const res = await heartbeat({ request, params: {}, locals: {} } as never)
      expect(res.status).toBe(200)
      expect(await differing('fleet_status')).toEqual([])
      stored.push(
        await db
          .prepare('SELECT tasks_running, tasks_queued, scheduler_routine_count FROM fleet_status')
          .first()
      )
    }
    const empty = { tasks_running: null, tasks_queued: null, scheduler_routine_count: null }
    expect(stored[0]).toEqual({ tasks_running: 3, tasks_queued: 2, scheduler_routine_count: 9 })
    expect(stored[1]).toEqual({ tasks_running: 0, tasks_queued: 0, scheduler_routine_count: 0 })
    expect(stored[7]).toEqual(empty)
    expect(stored.at(-1)).toEqual(empty)
  })
})
