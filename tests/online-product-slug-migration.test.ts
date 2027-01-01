/**
 * Migration 0160, and 0162 which repeats it: an Operator bought online is stored as `operator-online`.
 *
 * The faults this guards: a table left on the old value, a client's other
 * Operator renamed with it, and a rollback that does not give every row back.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import path from 'node:path'
import {
  createTestD1,
  discoverNumericMigrations,
  runMigrations,
} from '@venturecrane/crane-test-harness'
import type { D1Database } from '@cloudflare/workers-types'

import { ORG_ID } from '../src/lib/constants'

const ALL = discoverNumericMigrations(path.resolve(__dirname, '../migrations'))
const numberOf = (file: string) => Number(path.basename(file).slice(0, 4))
const THIS = ALL.filter((f) => numberOf(f) === 160)
const AGAIN = ALL.filter((f) => numberOf(f) === 162)
const DOWN = path.resolve(__dirname, '../migrations/rollbacks/0160_online_product_slug_down.sql')
const TABLES = ['subscriptions', 'product_roles', 'stripe_checkout_orders'] as const

let db: D1Database

const run = (sql: string, ...args: unknown[]) =>
  db
    .prepare(sql)
    .bind(...args)
    .all<Record<string, unknown>>()
    .then((r) => r.results)

/** Every table with a product_slug column, read from the schema itself. */
const tablesWithSlug = async () =>
  (
    await run(
      `SELECT m.name AS name FROM sqlite_master m JOIN pragma_table_info(m.name) c
        WHERE m.type = 'table' AND c.name = 'product_slug' ORDER BY m.name`
    )
  ).map((r) => r['name'])

const slugs = async () =>
  Object.fromEntries(
    await Promise.all(
      TABLES.map(async (t) => [
        t,
        (await run(`SELECT product_slug AS s FROM ${t} ORDER BY rowid`)).map((r) => r['s']),
      ])
    )
  )

beforeEach(async () => {
  db = createTestD1()
  await runMigrations(db, { files: ALL.filter((f) => numberOf(f) < 160) })
  await run("INSERT OR IGNORE INTO organizations (id, name, slug) VALUES (?, 'O', 'o')", ORG_ID)
  await run(
    "INSERT INTO entities (id, org_id, name, slug) VALUES ('ent', ?, 'Firm', 'firm')",
    ORG_ID
  )
  await run(
    "INSERT INTO users (id, org_id, email, name, role) VALUES ('u', ?, 'u@example.com', 'U', 'client')",
    ORG_ID
  )
  // One client with both: the online purchase, and an Operator SMD set up.
  for (const [id, slug, seat] of [
    ['a', 'hosted-agent', null],
    ['b', 'operator', 'seat'],
  ]) {
    await run(
      `INSERT INTO subscriptions (id, org_id, entity_id, product_slug, status, instance_slug)
       VALUES (?, ?, 'ent', ?, 'active', ?)`,
      id,
      ORG_ID,
      slug,
      seat
    )
    await run(
      `INSERT INTO product_roles (id, org_id, user_id, entity_id, product_slug, role)
       VALUES (?, ?, 'u', 'ent', ?, 'principal')`,
      id,
      ORG_ID,
      slug
    )
  }
  await run(
    `INSERT INTO stripe_checkout_orders (session_id, product_slug, plan)
     VALUES ('a', 'hosted-agent', 'standard')`
  )
})

const BEFORE = {
  subscriptions: ['hosted-agent', 'operator'],
  product_roles: ['hosted-agent', 'operator'],
  stripe_checkout_orders: ['hosted-agent'],
}
const AFTER = {
  subscriptions: ['operator-online', 'operator'],
  product_roles: ['operator-online', 'operator'],
  stripe_checkout_orders: ['operator-online'],
}

describe('migration 0160', () => {
  it('0162 gives the new value to a purchase stored under the old one after 0160 ran', async () => {
    await runMigrations(db, { files: THIS })
    for (const t of TABLES) {
      await run(`UPDATE ${t} SET product_slug = 'hosted-agent' WHERE product_slug <> 'operator'`)
    }
    expect(await slugs()).toEqual(BEFORE)
    expect(AGAIN).toHaveLength(1)
    await runMigrations(db, { files: AGAIN })
    expect(await slugs()).toEqual(AFTER)
  })

  it('covers every table that stores a product slug', async () => {
    expect(await tablesWithSlug()).toEqual([...TABLES].sort())
  })

  it('renames the online purchase and leaves the other Operator alone', async () => {
    expect(await slugs()).toEqual(BEFORE)
    await runMigrations(db, { files: THIS })
    expect(await slugs()).toEqual(AFTER)
  })

  it('is undone by its rollback', async () => {
    await runMigrations(db, { files: THIS })
    await runMigrations(db, { files: [DOWN] })
    expect(await slugs()).toEqual(BEFORE)
  })
})
