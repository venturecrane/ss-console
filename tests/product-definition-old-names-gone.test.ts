/**
 * Migration 0159: the old column and table names leave the console's database.
 *
 * The faults this guards: the last catch-up wiping good values (the new columns
 * are the truth now, where 0157 and 0158 copied the other way), an old name left
 * behind, and a rollback that does not give an older Worker what it writes to.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import {
  createTestD1,
  discoverNumericMigrations,
  runMigrations,
} from '@venturecrane/crane-test-harness'

import { ORG_ID } from '../src/lib/constants'

const ALL = discoverNumericMigrations(path.resolve(__dirname, '../migrations'))
const numberOf = (file: string) => Number(path.basename(file).slice(0, 4))
const upTo = (n: number) => ALL.filter((f) => numberOf(f) <= n)
const THIS = ALL.filter((f) => numberOf(f) === 159)
const DOWN = path.resolve(
  __dirname,
  '../migrations/rollbacks/0159_product_definition_drop_old_names_down.sql'
)

const CARDS = [
  'work_kind AS job_lane, task_state AS job_state, task_kind AS lane_key, tasks_queued AS jobs_queued',
  'job_lane, job_state, lane_key, jobs_queued',
]
const SEATS = [
  'tasks_running AS jobs_running, tasks_queued AS jobs_queued, scheduler_routine_count AS scheduler_job_count',
  'jobs_running, jobs_queued, scheduler_job_count',
]

let db: D1Database

const run = (sql: string, ...values: unknown[]) =>
  db
    .prepare(sql)
    .bind(...values)
    .all<Record<string, unknown>>()
    .then((r) => r.results)

type Card = [
  key: string,
  now: (string | null)[] | null, // work_kind, task_state, task_kind, tasks_queued
  old: (string | null)[] | null, // job_lane, job_state, lane_key, jobs_queued
]
const NONE = [null, null, null, null]
const DONE = ['demand', 'held', 'a.b', '']
const EMPTY_QUEUE = [null, null, null, '']
const UNKNOWN_QUEUE = ['note', 'delivered', null, null]
const CARD_ROWS: Card[] = [
  ['both', DONE, DONE],
  ['new-only', DONE, null],
  ['new-only-empty-queue', EMPTY_QUEUE, null],
  ['put-back-worker', null, DONE],
  ['put-back-worker-empty-queue', null, EMPTY_QUEUE],
  ['queue-never-known', UNKNOWN_QUEUE, UNKNOWN_QUEUE],
]

const seatNow = () =>
  run(
    'SELECT customer_slug, tasks_running, tasks_queued, scheduler_routine_count FROM fleet_status ORDER BY customer_slug'
  )
const cardsNow = () =>
  run(
    'SELECT card_key, work_kind, task_state, task_kind, tasks_queued FROM operator_request_cards ORDER BY rowid'
  )
const invoiceTypes = () => run('SELECT type FROM invoices ORDER BY id')

/** Every table, index, view and trigger, with a table's columns in name order. */
async function schema() {
  const objects = await run(
    `SELECT type, name, tbl_name, CASE type WHEN 'table' THEN NULL ELSE sql END AS sql
       FROM sqlite_master WHERE name NOT LIKE '%migration%' ORDER BY type, name`
  )
  const columns = await run(
    `SELECT m.name AS "table", c.name, c.type, c."notnull", c.dflt_value, c.pk
       FROM sqlite_master m JOIN pragma_table_info(m.name) c
      WHERE m.type = 'table' AND m.name NOT LIKE '%migration%' ORDER BY m.name, c.name`
  )
  return { objects, columns }
}

beforeEach(async () => {
  db = createTestD1()
  await runMigrations(db, { files: upTo(158) })
  await run("INSERT OR IGNORE INTO organizations (id, name, slug) VALUES (?, 'O', 'o')", ORG_ID)
  await run(
    "INSERT INTO entities (id, org_id, name, slug) VALUES ('ent', ?, 'Firm', 'firm')",
    ORG_ID
  )
  await run(
    `INSERT INTO subscriptions (id, org_id, entity_id, product_slug, status, instance_slug)
     VALUES ('sub', ?, 'ent', 'operator', 'active', 'seat')`,
    ORG_ID
  )
  for (const [key, now, old] of CARD_ROWS) {
    await run(
      `INSERT INTO operator_request_cards
         (customer_slug, card_key, kind, received_at, event_at, minutes,
          work_kind, task_state, task_kind, tasks_queued, job_lane, job_state, lane_key, jobs_queued)
       VALUES ('seat', ?, 'job_done', 't', 't', 1, ?, ?, ?, ?, ?, ?, ?, ?)`,
      key,
      ...(now ?? NONE),
      ...(old ?? NONE)
    )
  }
  for (const [slug, ...counts] of [
    ['agrees', 1, 0, 7, 1, 0, 7],
    // The old numbers are from before the Worker stopped writing them.
    ['moved-on', 0, 2, 7, 3, 0, 6],
    ['went-quiet', null, null, null, 3, 1, 6],
  ]) {
    await run(
      `INSERT INTO fleet_status
         (entity_id, customer_slug, tasks_running, tasks_queued, scheduler_routine_count,
          jobs_running, jobs_queued, scheduler_job_count)
       VALUES ('ent', ?, ?, ?, ?, ?, ?, ?)`,
      slug,
      ...counts
    )
  }
  for (const type of ['implementation', 'onboarding', 'retainer']) {
    await run(
      "INSERT INTO invoices (id, org_id, entity_id, type, amount) VALUES (?, ?, 'ent', ?, 10)",
      type,
      ORG_ID,
      type
    )
  }
  await run(
    `INSERT INTO operator_permission_changes
       (id, entity_id, customer_slug, routine, from_tier, to_tier, delta_json, actor_user_id,
        actor_email, actor_role, source, reason, status)
     VALUES ('c', 'ent', 'seat', 'r', 'a', 'b', '[]', 'u', 'e', 'admin', 'admin', 'w', 'applied')`
  )
  await run(
    `INSERT INTO operator_onboarding_intake
       (id, org_id, entity_id, subscription_id, operator_name, communication_channel_details)
     VALUES ('i', ?, 'ent', 'sub', 'Sam', 'Call it')`,
    ORG_ID
  )
})

describe('migration 0159', () => {
  it('keeps every value under a new name, and takes an old one only where the new is empty', async () => {
    const seats = await seatNow()
    await runMigrations(db, { files: THIS })
    expect(await cardsNow()).toEqual(
      CARD_ROWS.map(([card_key, now, old]) => {
        const [work_kind, task_state, task_kind, tasks_queued] = now ?? old ?? NONE
        return { card_key, work_kind, task_state, task_kind, tasks_queued }
      })
    )
    expect(await seatNow()).toEqual(seats)
    expect((await invoiceTypes()).map((r) => r.type)).toEqual([
      'onboarding',
      'onboarding',
      'retainer',
    ])
    expect(await run('SELECT id FROM operator_permission_changes')).toEqual([{ id: 'c' }])
    expect(await run('SELECT operator_name FROM operator_onboarding_intake')).toEqual([
      { operator_name: 'Sam' },
    ])
  })

  it('leaves no old name anywhere in the schema', async () => {
    const OLD =
      /\b(job_lane|job_state|lane_key|jobs_queued|jobs_running|scheduler_job_count|voice_library_json|agent_name|channel_details)\b|entitlement_changes|hosted_agent_intake|promotion_card|operator_runtime_summary/
    const left = async () =>
      (
        await run(
          `SELECT name, sql FROM sqlite_master
           UNION ALL
           SELECT m.name || '.' || c.name, NULL
             FROM sqlite_master m JOIN pragma_table_info(m.name) c WHERE m.type = 'table'`
        )
      ).filter((r) => OLD.test(`${String(r.name).replace('.', ' ')} ${String(r.sql)}`))
    // The check can fail: before the migration it finds them.
    expect((await left()).length).toBeGreaterThan(8)
    await runMigrations(db, { files: THIS })
    expect(await left()).toEqual([])
  })

  it('rolls back to the old shape, each old column holding its new one, and runs again', async () => {
    const before = await schema()
    await runMigrations(db, { files: THIS })
    const after = [await cardsNow(), await seatNow()]
    const gone = await schema()
    await runMigrations(db, { files: [DOWN] })
    expect(await schema()).toEqual(before)

    for (const [table, [now, old]] of [
      ['operator_request_cards', CARDS],
      ['fleet_status', SEATS],
    ] as const) {
      const rows = (columns: string) => run(`SELECT ${columns} FROM ${table} ORDER BY rowid`)
      expect(await rows(old), table).toEqual(await rows(now))
    }
    expect(await run('SELECT id FROM operator_entitlement_changes')).toEqual([{ id: 'c' }])
    expect(await run('SELECT agent_name, channel_details FROM hosted_agent_intake')).toEqual([
      { agent_name: 'Sam', channel_details: 'Call it' },
    ])
    await expect(run("UPDATE operator_request_cards SET job_state = 'done'")).rejects.toThrow(
      /CHECK/
    )
    await expect(run("UPDATE operator_request_cards SET lane_key = ''")).rejects.toThrow(/CHECK/)

    await run("UPDATE operator_entitlement_changes SET status = 'abandoned'")
    expect(await run('SELECT status FROM operator_permission_changes')).toEqual([
      { status: 'abandoned' },
    ])
    // Read and run directly: the harness, like wrangler, applies a file once.
    await db.exec(readFileSync(THIS[0], 'utf8'))
    expect([await cardsNow(), await seatNow()]).toEqual(after)
    expect(await schema()).toEqual(gone)
  })
})
