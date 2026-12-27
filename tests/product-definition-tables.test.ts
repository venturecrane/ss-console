/**
 * Migration 0158: the permission changes and the onboarding answers under their
 * new table names, with the old names left as views.
 *
 * The fault this guards: a Worker from before the rename, running while the
 * migration applies or put back later, losing a write or reading a different
 * answer. So its own statements, copied word for word, run on the schema before
 * and after, and everything they return and store must be the same.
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
import {
  createHostedAgentIntake,
  getIntakeByEntity,
  listHostedAgentQueue,
  submitHostedAgentIntake,
} from '../src/lib/db/hosted-agent-intake'

const ALL = discoverNumericMigrations(path.resolve(__dirname, '../migrations'))
const numberOf = (file: string) => Number(path.basename(file).slice(0, 4))
const BEFORE = ALL.filter((f) => numberOf(f) < 158)
const THIS = ALL.filter((f) => numberOf(f) === 158)
const sql = (file: string) => readFileSync(path.resolve(__dirname, '../migrations', file), 'utf8')
const migrate = (db: D1Database) => db.exec(sql('0158_product_definition_tables.sql'))
const rollBack = (db: D1Database) =>
  db.exec(sql('rollbacks/0158_product_definition_tables_down.sql'))

const PERMISSIONS = { old: 'operator_entitlement_changes', now: 'operator_permission_changes' }
const INTAKE = { old: 'hosted_agent_intake', now: 'operator_onboarding_intake' }

const OLD_INTAKE_COLUMNS =
  'id, org_id, entity_id, subscription_id, status, agent_name, use_cases, telegram_handle, ' +
  'timezone, allowed_senders_json, spend_limit_confirmed, anthropic_key_status, customer_slug, ' +
  'channel_details, submitted_at, created_at, updated_at'

/** Every statement the Worker before 0158 runs on the two tables, with values to bind. */
const OLD_WORKER: [string, unknown[]][] = [
  [
    'INSERT INTO operator_entitlement_changes ' +
      '(id, entity_id, customer_slug, routine, from_tier, to_tier, delta_json, actor_user_id, ' +
      'actor_email, actor_role, source, reason, status, pr_url, pr_number) ' +
      'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
    // prettier-ignore
    ['c-old', 'ent', 'seat', 'r', 'a', 'b', '[]', 'u', 'x@firm.example', 'principal', 'portal', 'why', 'applied', null, null],
  ],
  [
    'SELECT id, routine, from_tier, to_tier, actor_email, actor_role, source, reason, ' +
      'status, pr_url, created_at FROM operator_entitlement_changes ' +
      'WHERE customer_slug = ? ORDER BY created_at DESC LIMIT ?',
    ['seat', 50],
  ],
  ['SELECT id FROM hosted_agent_intake WHERE subscription_id = ?', ['sub-2']],
  [
    `INSERT INTO hosted_agent_intake (id, org_id, entity_id, subscription_id) VALUES (?, ?, ?, ?)`,
    ['i-old', ORG_ID, 'ent', 'sub-2'],
  ],
  [`SELECT ${OLD_INTAKE_COLUMNS} FROM hosted_agent_intake WHERE id = ?`, ['i-old']],
  [
    `UPDATE hosted_agent_intake
          SET agent_name = ?, use_cases = ?, telegram_handle = ?, timezone = ?,
              allowed_senders_json = ?, spend_limit_confirmed = ?,
              status = 'intake_submitted', submitted_at = datetime('now'),
              updated_at = datetime('now')
        WHERE id = ? AND status IN ('awaiting_intake', 'intake_submitted')`,
    ['Robin', 'mail', null, 'UTC', '["a@firm.example"]', 1, 'i-old'],
  ],
  [
    `UPDATE hosted_agent_intake SET customer_slug = ?, updated_at = datetime('now') WHERE id = ?`,
    ['seat', 'i-old'],
  ],
  [
    `UPDATE hosted_agent_intake SET anthropic_key_status = ?, updated_at = datetime('now') WHERE id = ?`,
    ['received', 'i-old'],
  ],
  [
    `UPDATE hosted_agent_intake SET channel_details = ?, updated_at = datetime('now') WHERE id = ?`,
    ['Write to it', 'i-old'],
  ],
  [
    `UPDATE hosted_agent_intake SET status = ?, updated_at = datetime('now') WHERE id = ?`,
    ['live', 'i-old'],
  ],
  [
    `SELECT ${OLD_INTAKE_COLUMNS} FROM hosted_agent_intake WHERE entity_id = ? ORDER BY created_at DESC LIMIT 1`,
    ['ent'],
  ],
  [
    `SELECT i.id, i.agent_name, i.created_at, e.name AS entity_name, s.status AS subscription_status
         FROM hosted_agent_intake i
         JOIN entities e ON e.id = i.entity_id
         JOIN subscriptions s ON s.id = i.subscription_id
        ORDER BY i.id`,
    [],
  ],
]

async function seeded(): Promise<D1Database> {
  const db = createTestD1()
  await runMigrations(db, { files: BEFORE })
  await db
    .prepare("INSERT OR IGNORE INTO organizations (id, name, slug) VALUES (?, 'O', 'o')")
    .bind(ORG_ID)
    .run()
  await db
    .prepare("INSERT INTO entities (id, org_id, name, slug) VALUES ('ent', ?, 'Firm', 'firm')")
    .bind(ORG_ID)
    .run()
  for (const n of [1, 2, 3]) {
    await db
      .prepare(
        `INSERT INTO subscriptions (id, org_id, entity_id, product_slug, status, instance_slug)
         VALUES (?, ?, 'ent', 'operator', 'active', ?)`
      )
      .bind(`sub-${n}`, ORG_ID, `seat-${n}`)
      .run()
  }
  await db
    .prepare(
      `INSERT INTO hosted_agent_intake (id, org_id, entity_id, subscription_id, agent_name, channel_details, created_at)
       VALUES ('i-0', ?, 'ent', 'sub-1', 'Sam', 'Call it', '2020-01-01 00:00:00')`
    )
    .bind(ORG_ID)
    .run()
  await db
    .prepare(
      `INSERT INTO operator_entitlement_changes
         (id, entity_id, customer_slug, routine, from_tier, to_tier, delta_json, actor_user_id,
          actor_email, actor_role, source, reason, status, pr_number, created_at)
       VALUES ('c-0', 'ent', 'seat', 'r', 'a', 'b', '[]', 'u', 'e', 'admin', 'admin', 'w', 'abandoned', 7,
               '2020-01-01 00:00:00')`
    )
    .run()
  return db
}

const rowsOf = async (db: D1Database, table: string) =>
  (await db.prepare(`SELECT * FROM ${table} ORDER BY id`).all<Record<string, unknown>>()).results

/** Clock values differ between two runs; whether one was filled must not. */
const timeless = (value: unknown): unknown =>
  JSON.parse(JSON.stringify(value).replace(/"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d"/g, '"<time>"'))

async function runOldWorker(db: D1Database): Promise<unknown> {
  const answers: unknown[] = []
  for (const [statement, values] of OLD_WORKER) {
    const { results } = await db
      .prepare(statement)
      .bind(...values)
      .all()
    answers.push(results)
  }
  const stored = [await rowsOf(db, PERMISSIONS.old), await rowsOf(db, INTAKE.old)]
  return timeless({ answers, stored })
}

/** Tables, indexes, views and triggers, without the harness's own bookkeeping. */
async function schemaOf(db: D1Database) {
  const { results } = await db
    .prepare(
      `SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE '%migration%' ORDER BY type, name`
    )
    .all<{ type: string; name: string; sql: string | null }>()
  const plain = (text: string | null) =>
    text
      ?.replace(/--[^\n]*/g, '')
      .replace(/IF NOT EXISTS /g, '')
      .replace(/["\s]/g, '') ?? null
  return results.map((r) => ({ ...r, sql: plain(r.sql) }))
}

let db: D1Database
beforeEach(async () => {
  db = await seeded()
})

describe('migration 0158', () => {
  it('a Worker from before it reads and stores exactly what it did', async () => {
    const expected = await runOldWorker(await seeded())
    await migrate(db)
    expect(await runOldWorker(db)).toEqual(expected)
  })

  it('keeps every row, and what the old name takes lands in the one table', async () => {
    const before = [await rowsOf(db, PERMISSIONS.old), await rowsOf(db, INTAKE.old)]
    await migrate(db)
    expect([await rowsOf(db, PERMISSIONS.old), await rowsOf(db, INTAKE.old)]).toEqual(before)
    await runOldWorker(db)
    expect(await rowsOf(db, PERMISSIONS.now)).toEqual(await rowsOf(db, PERMISSIONS.old))
    const intake = (await rowsOf(db, INTAKE.now)).map((r) => [
      r.id,
      r.operator_name,
      r.communication_channel_details,
    ])
    expect(intake).toEqual([
      ['i-0', 'Sam', 'Call it'],
      ['i-old', 'Robin', 'Write to it'],
    ])
  })

  it('still refuses through the old name what the table refuses', async () => {
    await migrate(db)
    await db
      .prepare(OLD_WORKER[3][0])
      .bind(...OLD_WORKER[3][1])
      .run()
    await expect(
      db.prepare(OLD_WORKER[3][0]).bind('i-again', ORG_ID, 'ent', 'sub-2').run()
    ).rejects.toThrow(/UNIQUE/)
    await expect(
      db.prepare("UPDATE hosted_agent_intake SET status = 'done' WHERE id = 'i-0'").run()
    ).rejects.toThrow(/CHECK/)
    await expect(
      db.prepare("UPDATE operator_entitlement_changes SET status = 'done'").run()
    ).rejects.toThrow(/CHECK/)
  })

  it('a delete by seat through the old name removes that seat alone', async () => {
    await migrate(db)
    await runOldWorker(db)
    await db.prepare("DELETE FROM operator_entitlement_changes WHERE customer_slug = 'x'").run()
    expect(await rowsOf(db, PERMISSIONS.now)).toHaveLength(2)
    await db.prepare("DELETE FROM operator_entitlement_changes WHERE customer_slug = 'seat'").run()
    await db.prepare("DELETE FROM hosted_agent_intake WHERE customer_slug = 'seat'").run()
    expect(await rowsOf(db, PERMISSIONS.now)).toEqual([])
    expect((await rowsOf(db, INTAKE.now)).map((r) => r.id)).toEqual(['i-0'])
  })

  it('leaves the old names only as the two views, and drops the runtime summary', async () => {
    await migrate(db)
    const left = (await schemaOf(db)).filter(
      (o) =>
        o.type !== 'trigger' &&
        /entitlement_changes|hosted_agent_intake|runtime_summary/.test(o.name)
    )
    expect(left.map((o) => [o.type, o.name])).toEqual([
      ['view', INTAKE.old],
      ['view', PERMISSIONS.old],
    ])
  })

  it('repeats the catch-up for what a put-back Worker wrote', async () => {
    const pairs = async () =>
      (
        await db
          .prepare(
            'SELECT work_kind, task_state, task_kind, tasks_queued FROM operator_request_cards'
          )
          .all()
      ).results
    await db
      .prepare(
        `INSERT INTO operator_request_cards
           (customer_slug, card_key, kind, received_at, event_at, minutes, tools_count,
            replies, refused, failed, job_lane, job_state, lane_key, jobs_queued, task_kind)
         VALUES ('seat', 'k', 'job_done', 't', 't', 1, 0, 0, 0, 0, 'demand', 'failed', 'a.b', '', 'stale')`
      )
      .run()
    await migrate(db)
    expect(await pairs()).toEqual([
      { work_kind: 'demand', task_state: 'failed', task_kind: 'a.b', tasks_queued: '' },
    ])
  })

  it('rolls back to the old tables with every row, and can run again', async () => {
    const before = await schemaOf(db)
    await migrate(db)
    await runOldWorker(db)
    const rows = [await rowsOf(db, PERMISSIONS.old), await rowsOf(db, INTAKE.old)]
    await rollBack(db)
    const views = new RegExp(`^(${PERMISSIONS.now}|${INTAKE.now})`)
    const after = await schemaOf(db)
    expect(after.filter((o) => !views.test(o.name))).toEqual(before)
    expect([await rowsOf(db, PERMISSIONS.old), await rowsOf(db, INTAKE.old)]).toEqual(rows)

    // The later Worker, not yet put back, keeps working through the new names.
    const id = await createHostedAgentIntake(db, {
      orgId: ORG_ID,
      entityId: 'ent',
      subscriptionId: 'sub-3',
    })
    await submitHostedAgentIntake(db, id, {
      agentName: 'Kit',
      useCases: 'u',
      telegramHandle: null,
      timezone: null,
      allowedSenders: [],
      spendLimitConfirmed: false,
    })
    const stored = (await rowsOf(db, INTAKE.old)).find((r) => r.id === id)
    expect(stored).toMatchObject({ agent_name: 'Kit', status: 'intake_submitted' })
    expect(stored?.created_at).toBeTruthy()

    await migrate(db)
    expect((await rowsOf(db, INTAKE.now)).length).toBe(3)
  })

  it('the Worker that ships with it reads the renamed columns', async () => {
    await runMigrations(db, { files: THIS })
    expect(await getIntakeByEntity(db, 'ent')).toMatchObject({
      operator_name: 'Sam',
      communication_channel_details: 'Call it',
    })
    expect((await listHostedAgentQueue(db)).map((r) => r.operator_name)).toEqual(['Sam'])
  })
})
