/**
 * Migrations 0156 and 0157, and the writers, which name only the new columns.
 *
 * The faults this guards: a value lost or changed in the copy from an old column
 * to its new one, and a writer that stores a value under the wrong column. The
 * writers run on the whole schema, where 0159 has dropped the old columns, so one
 * that still named an old column would be refused.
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
import { WORK_KINDS } from '../src/lib/operator/customer-yaml/sections-capabilities'
import {
  CARD_KINDS,
  TASK_STATES,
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
const CATCH_UP = ALL.filter((f) => numberOf(f) === 157)
const rollback = (name: string) =>
  readFileSync(path.resolve(__dirname, `../migrations/rollbacks/${name}_down.sql`), 'utf8')
/** Each column's old name and the one 0156 gave it, on the two tables below. */
const NEW_COLUMN_NAME = {
  job_lane: 'work_kind',
  job_state: 'task_state',
  lane_key: 'task_kind',
  jobs_queued: 'tasks_queued',
  jobs_running: 'tasks_running',
  scheduler_job_count: 'scheduler_routine_count',
}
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
    await db.exec(rollback('0156_product_definition_columns'))
    expect({ schema: await schema(), rows: await rows() }).toEqual(before)
  })
})

describe('migration 0157', () => {
  // Read raw and run directly: the harness, like wrangler, runs a migration once.
  const catchUp = () => db.exec(readFileSync(CATCH_UP[0], 'utf8'))
  const table = async (name: string) =>
    (await db.prepare(`SELECT * FROM ${name} ORDER BY rowid`).all<Record<string, unknown>>())
      .results
  const everything = () => Promise.all([...TABLES, 'invoices'].map(table))

  beforeEach(async () => {
    db = createTestD1()
    await runMigrations(db, { files: [...BEFORE, ...THIS] })
    await seedSeat()
    // What the Worker before 0156 leaves: cards with nothing under the new names,
    // and a seat's row whose counts moved on.
    await oldCardInsert('none', null, '')
    await oldCardInsert('unknown', 'a.b', null)
    await oldStatusUpsert('moved-on', 2, 0)
    await oldStatusUpsert('went-quiet', null, null)
    await oldStatusUpsert('agrees', 1, 1)
    for (const [slug, running, queued] of [
      ['moved-on', 9, 9],
      ['went-quiet', 4, 0],
      ['agrees', 1, 1],
    ]) {
      await db
        .prepare(
          `UPDATE fleet_status SET tasks_running = ?, tasks_queued = ?, scheduler_routine_count = 7,
                  updated_at = '2020-01-01' WHERE customer_slug = ?`
        )
        .bind(running, queued, slug)
        .run()
    }
    for (const type of ['implementation', 'onboarding', 'retainer']) {
      await db
        .prepare(
          `INSERT INTO invoices (id, org_id, entity_id, type, amount, updated_at)
           VALUES (?, ?, 'ent', ?, 10, '2020-01-01')`
        )
        .bind(type, ORG_ID, type)
        .run()
    }
  })

  it('makes a stale number, a NULL and an empty text right, and a second run changes nothing', async () => {
    expect(await differing('operator_request_cards')).toHaveLength(2)
    expect(await differing('fleet_status')).toHaveLength(2)
    await catchUp()
    for (const name of TABLES) expect(await differing(name)).toEqual([])
    const queued = (await table('operator_request_cards')).map((r) => r.tasks_queued)
    expect(queued).toEqual(['', null])
    const running = (await table('fleet_status')).map((r) => r.tasks_running)
    expect(running).toEqual([2, null, 1])
    const once = await everything()
    await catchUp()
    expect(await everything()).toEqual(once)
  })

  it('moves only the new columns and the invoice word, never a timestamp', async () => {
    const moved = new Set<string>(Object.values(NEW_COLUMN_NAME))
    const rest = async () =>
      (await everything()).map((rows) =>
        rows.map((r) => Object.entries(r).filter(([c]) => !moved.has(c) && c !== 'type'))
      )
    const before = await rest()
    await catchUp()
    expect(await rest()).toEqual(before)
  })

  it('turns the one invoice word, and the rollback turns it back', async () => {
    const types = async () => (await table('invoices')).map((r) => r.type)
    await catchUp()
    expect(await types()).toEqual(['onboarding', 'onboarding', 'retainer'])
    await db.exec(rollback('0157_product_definition_catchup'))
    expect(await types()).toEqual(['implementation', 'implementation', 'retainer'])
  })
})

describe('the writers fill the new columns', () => {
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
    task: null,
    unproven: null,
    handed: null,
    textWithheld: false,
    ...over,
  })

  it('every kind of card, with and without a task, an unproven kind and queued work', async () => {
    const tasks: RequestCard['task'][] = [null]
    for (const workKind of WORK_KINDS) {
      for (const state of TASK_STATES) {
        tasks.push({ workKind, state, reason: null, id: null, taskKind: null })
        tasks.push({ workKind, state, reason: null, id: null, taskKind: 'skill.kind' })
      }
    }
    const unprovenKinds: RequestCard['unproven'][] = [
      null,
      {
        taskKind: 'x'.repeat(105),
        workKind: WORK_KINDS[0],
        heldTask: null,
        why: 'never_proven',
      },
    ]
    const submits = WORK_KINDS.map((kind) => `${kind}_task_submit`)
    const expected: Record<string, unknown>[] = []
    const record = async (over: Partial<RequestCard>, stored: Record<string, unknown>) => {
      const cardKey = `k${String(expected.length).padStart(5, '0')}`
      await recordCard(db, SLUG, card({ ...over, cardKey }))
      expected.push({ card_key: cardKey, ...stored })
    }
    for (const kind of CARD_KINDS)
      for (const task of tasks)
        for (const unproven of unprovenKinds)
          for (const tools of [[], submits])
            await record(
              { kind, task, unproven, tools },
              {
                work_kind: task?.workKind ?? unproven?.workKind ?? null,
                task_state: task?.state ?? null,
                task_kind: unproven?.taskKind ?? task?.taskKind ?? null,
                tasks_queued: tools.length ? [...WORK_KINDS].sort().join(',') : '',
              }
            )
    for (const workKind of [null, ...WORK_KINDS]) {
      const handed = { reason: 'any', workKind, added: false, claimed: true } as never
      const rest = { task_state: null, task_kind: null, tasks_queued: '' }
      await record({ kind: 'handed', handed }, { work_kind: workKind, ...rest })
    }

    const { results } = await db
      .prepare(
        `SELECT card_key, work_kind, task_state, task_kind, tasks_queued
           FROM operator_request_cards ORDER BY card_key`
      )
      .all()
    expect(results).toEqual(expected)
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
    const beat = async (counts: Record<string, unknown>) => {
      const request = new Request('http://test.local/api/internal/heartbeat', {
        method: 'POST',
        headers: { Authorization: `Bearer ${KEY}`, 'X-Tenant-Slug': SLUG },
        body: JSON.stringify({ heartbeat_ts: new Date().toISOString(), ...counts }),
      })
      const res = await heartbeat({ request, params: {}, locals: {} } as never)
      expect(res.status).toBe(200)
      return db
        .prepare('SELECT tasks_running, tasks_queued, scheduler_routine_count FROM fleet_status')
        .first()
    }
    for (const counts of beats) stored.push(await beat(counts))
    const empty = { tasks_running: null, tasks_queued: null, scheduler_routine_count: null }
    expect(stored[0]).toEqual({ tasks_running: 3, tasks_queued: 2, scheduler_routine_count: 9 })
    expect(stored[1]).toEqual({ tasks_running: 0, tasks_queued: 0, scheduler_routine_count: 0 })
    expect(stored[7]).toEqual(empty)
    expect(stored.at(-1)).toEqual(empty)

    // The same beats in the new names store the same. FALSIFIER: take a name out of RENAMED_FIELDS.
    const now = {
      jobs_running: 'tasks_running',
      jobs_queued: 'tasks_queued',
      scheduler_job_count: 'scheduler_routine_count',
    }
    for (const [i, counts] of beats.entries()) {
      const said = Object.fromEntries(
        Object.entries(counts).map(([k, v]) => [now[k as keyof typeof now], v])
      )
      expect(await beat(said), `beat ${i}`).toEqual(stored[i])
    }
  })
})
