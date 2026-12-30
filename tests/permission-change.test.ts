/**
 * Permission-change orchestration + governance ledger (#2003 Q7, the runtime
 * model, Captain ruling 2026-07-28).
 *
 * The invariants that matter:
 *  - a rejected or no-op request reaches NO Machine and writes NO row
 *  - the row is written before the Machine is asked, and a row that cannot be
 *    written means the Machine is not asked
 *  - the row ends `applied` only when the Machine confirmed every change,
 *    `abandoned` when it refused, and stays `submitted` when nobody can know,
 *    which is its own outcome so SMD is told
 *  - only an `applied` change is ever listed
 *  - the gate body carries the one kind of action and the level asked for
 *  - both directions compile and apply: raise within ceiling, lower back
 */

import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest'
import {
  createTestD1,
  discoverNumericMigrations,
  runMigrations,
} from '@venturecrane/crane-test-harness'
import { readFileSync } from 'fs'
import path, { resolve } from 'path'
import { parse as parseYaml } from 'yaml'
import type { D1Database } from '@cloudflare/workers-types'
import * as sentry from '../src/lib/observability/sentry'
import { validate } from '../src/lib/operator/customer-yaml'
import { validateRoutineGrid, type RoutineGrid } from '../src/lib/operator/routine-grid'
import { levelsOf, type LiveExposure } from '../src/lib/operator/entitlement-compiler'
import {
  applyLevelChange,
  listPermissionChanges,
  readLiveLevels,
} from '../src/lib/portal/operator/permission-change'

const migrationsDir = path.resolve(__dirname, '../migrations')
const AP = resolve('operator/customers/ashton-price')

function grid(): RoutineGrid {
  const r = validateRoutineGrid(parseYaml(readFileSync(resolve(AP, 'routine-grid.yaml'), 'utf-8')))
  if (!r.ok) throw new Error('grid invalid')
  return r.value
}
function persona() {
  const r = validate(
    parseYaml(readFileSync(resolve(AP, 'customer.yaml'), 'utf-8')) as Record<string, unknown>
  )
  if (!r.ok) throw new Error('yaml invalid')
  return r.value.personas.find((x) => x.slug === 'operator')!
}
const live = (): LiveExposure => levelsOf(persona())

/** A kind of action this seat may raise, at `draft_for_review` on file. */
const KIND = 'external_send_client'

// The pause-transport env shape: gate secret + host template. The fly-app
// registry must know the slug, so tests run against ashton-price (registered).
const ENV = {
  OPERATOR_MCP_WEBHOOK_SECRET: 'test-master-secret',
  OPERATOR_RUNTIME_READ_URL: 'https://{app}.fly.test',
}
const ACTOR = { userId: 'u1', email: 'admin@firm.example', role: 'principal' }

function inputFor(actionClass: string, level: string) {
  return {
    entityId: 'e1',
    customerSlug: 'ashton-price',
    actionClass,
    level,
    reason: 'firm is comfortable after clean cycles',
    vertical: 'law-firm',
    actor: ACTOR,
    source: 'portal' as const,
  }
}

function deps() {
  return { grid: grid(), live: live() }
}

/**
 * A Machine that acknowledges exactly the batch it was sent — the behaviour of
 * the real gate on success (`shared.exposure_override.set_overrides` returns
 * `applied` built from the normalized changes it just wrote).
 *
 * The default echo used to be a fixed `[{action_class:'x', ceiling:'y'}]`,
 * which acknowledged NOTHING the console sent and was accepted as `applied`
 * anyway. That made this suite unable to observe the layer it claimed to check
 * (ss#2314): the "gate first, one applied row second" assertions passed
 * whether or not the seat took the change. Echoing the request is what lets
 * the new acknowledgement check be exercised by the happy path at all.
 */
function mockGate(status = 200, body?: unknown) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    const u = String(url)
    if (u.endsWith('/entitlement/set')) {
      const sent = JSON.parse(String(init?.body ?? '{}')) as {
        persona?: string
        changes?: { action_class: string; ceiling: string }[]
      }
      return new Response(
        JSON.stringify(
          body ?? { applied: sent.changes ?? [], persona: sent.persona ?? 'operator' }
        ),
        { status }
      )
    }
    throw new Error(`unexpected fetch: ${u}`)
  })
}

let db: D1Database

/** Every row as stored, listed or not. */
async function ledger(): Promise<{ status: string; to_tier: string }[]> {
  const { results } = await db
    .prepare('SELECT status, to_tier FROM operator_permission_changes ORDER BY rowid')
    .all<{ status: string; to_tier: string }>()
  return results
}

/** The real database, refusing every statement that starts with `verb`. */
const refusing = (verb: string): D1Database =>
  new Proxy(db, {
    get(target, key) {
      if (key !== 'prepare') return Reflect.get(target, key) as unknown
      return (sql: string) => {
        if (sql.startsWith(verb)) throw new Error('database unavailable')
        return target.prepare(sql)
      }
    },
  })

beforeEach(async () => {
  db = createTestD1()
  await runMigrations(db, { files: discoverNumericMigrations(migrationsDir) })
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('applyLevelChange', () => {
  it('applies a within-ceiling raise: the row first, then the gate, then applied', async () => {
    const fetchSpy = mockGate()
    const answer = fetchSpy.getMockImplementation()!
    const seenByGate: unknown[] = []
    fetchSpy.mockImplementation(async (url, init) => {
      seenByGate.push(...(await ledger()))
      return answer(url, init)
    })
    const outcome = await applyLevelChange(db, ENV, deps(), inputFor(KIND, 'autonomous'))
    expect(outcome.kind).toBe('applied')
    expect(seenByGate).toEqual([{ status: 'submitted', to_tier: 'autonomous' }])

    // The gate saw the one kind and the level.
    const call = fetchSpy.mock.calls[0]
    expect(String(call[0])).toContain('/entitlement/set')
    const sent = JSON.parse(String(call[1]?.body)) as {
      persona: string
      changes: { action_class: string; ceiling: string }[]
      actor_id: string
      reason: string
    }
    expect(sent.persona).toBe('operator')
    expect(sent.changes).toEqual([{ action_class: KIND, ceiling: 'autonomous' }])
    expect(sent.actor_id).toBe(ACTOR.email)

    const rows = await listPermissionChanges(db, 'ashton-price')
    expect(rows).toHaveLength(1)
    expect(rows[0].status).toBe('applied')
    expect(rows[0].to_tier).toBe('autonomous')
    expect(rows[0].pr_url).toBeNull()
  })

  it('applies the lowering direction (raise then back down)', async () => {
    mockGate()
    const outcome = await applyLevelChange(db, ENV, deps(), inputFor(KIND, 'refused'))
    expect(outcome.kind).toBe('applied')
    const rows = await listPermissionChanges(db, 'ashton-price')
    expect(rows[0].to_tier).toBe('refused')
    expect(rows[0].status).toBe('applied')
  })

  it('a rejected request (above the limit) reaches no Machine, writes no row', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    const outcome = await applyLevelChange(db, ENV, deps(), inputFor('external_send', 'autonomous'))
    expect(outcome.kind).toBe('rejected')
    expect(fetchSpy).not.toHaveBeenCalled()
    expect(await listPermissionChanges(db, 'ashton-price')).toHaveLength(0)
  })

  it('a noop request reaches no Machine, writes no row', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    const outcome = await applyLevelChange(db, ENV, deps(), inputFor(KIND, 'draft_for_review'))
    expect(outcome.kind).toBe('noop')
    expect(fetchSpy).not.toHaveBeenCalled()
    expect(await listPermissionChanges(db, 'ashton-price')).toHaveLength(0)
  })

  it('a pick that matches the file is still sent when the seat did not say its level', async () => {
    mockGate()
    const unread = { grid: grid(), live: { ...live(), confirmed: false } }
    const outcome = await applyLevelChange(db, ENV, unread, inputFor(KIND, 'draft_for_review'))
    expect(outcome.kind).toBe('applied')
    const [row] = await listPermissionChanges(db, 'ashton-price')
    expect(row).toMatchObject({ from_tier: 'not_known', to_tier: 'draft_for_review' })
  })

  it.each([400, 401, 409])('a refusal (%i) ends abandoned and is never listed', async (status) => {
    mockGate(status, { error: 'rejected', detail: 'exceeds the authored ceiling' })
    const outcome = await applyLevelChange(db, ENV, deps(), inputFor(KIND, 'autonomous'))
    expect(outcome.kind).toBe('failed')
    expect(await ledger()).toEqual([{ status: 'abandoned', to_tier: 'autonomous' }])
    expect(await listPermissionChanges(db, 'ashton-price')).toHaveLength(0)
  })

  it('an unconfigured transport asks no Machine and ends abandoned', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    const outcome = await applyLevelChange(db, {}, deps(), inputFor(KIND, 'autonomous'))
    expect(outcome).toMatchObject({
      kind: 'failed',
      error: expect.stringContaining('not configured'),
    })
    expect(fetchSpy).not.toHaveBeenCalled()
    expect((await ledger()).map((r) => r.status)).toEqual(['abandoned'])
  })

  it.each<[string, () => unknown]>([
    ['a lost connection', () => vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('lost'))],
    ['a server error', () => mockGate(500, { error: 'set failed' })],
    ['a proxy timeout', () => mockGate(504, {})],
    ['an answer confirming nothing', () => mockGate(200, { applied: [] })],
    [
      'an answer that is not JSON',
      () => vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('<html>')),
    ],
  ])('%s leaves the change submitted, unlisted and reported', async (_name, gate) => {
    gate()
    const outcome = await applyLevelChange(db, ENV, deps(), inputFor(KIND, 'autonomous'))
    expect(outcome).toMatchObject({ kind: 'unknown', changeId: expect.any(String) })
    expect((await ledger()).map((r) => r.status)).toEqual(['submitted'])
    expect(await listPermissionChanges(db, 'ashton-price')).toHaveLength(0)
  })

  it('a row that cannot be written means the Machine is never asked', async () => {
    const fetchSpy = mockGate()
    await expect(
      applyLevelChange(refusing('INSERT'), ENV, deps(), inputFor(KIND, 'autonomous'))
    ).rejects.toThrow('database unavailable')
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('a change that took effect but could not be marked keeps its row and is reported', async () => {
    mockGate()
    const outcome = await applyLevelChange(
      refusing('UPDATE'),
      ENV,
      deps(),
      inputFor(KIND, 'autonomous')
    )
    expect(outcome.kind).toBe('unknown')
    expect(await ledger()).toEqual([{ status: 'submitted', to_tier: 'autonomous' }])
  })
})

describe('settling a change nobody could confirm, once the live levels are known', () => {
  const RAISED = { [KIND]: 'autonomous' }

  /** What a page load, or the start of a change, does with a Machine holding `overrides`. */
  async function learnLevels(
    overrides: Record<string, string>,
    { on = db, slug = 'ashton-price', status = 200 } = {}
  ) {
    const entries = Object.entries(overrides).map(([action_class, ceiling]) => ({
      persona: 'operator',
      action_class,
      ceiling,
    }))
    const spy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(new Response(JSON.stringify({ entries }), { status }))
    const levels = await readLiveLevels(
      on,
      { ...ENV, OPERATOR_RUNTIME_READ_SECRET: 'test-read-secret' },
      slug,
      {
        routine_grid: grid(),
        personas: [persona()],
      }
    )
    spy.mockRestore()
    if (!levels) throw new Error('no levels')
    return levels
  }

  /** Ask for a level, lose the answer, and date the row before what follows. */
  async function loseTheAnswer(createdAt = '2026-01-01 00:00:00') {
    const spy = vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('lost'))
    const outcome = await applyLevelChange(db, ENV, deps(), inputFor(KIND, 'autonomous'))
    spy.mockRestore()
    if (outcome.kind !== 'unknown') throw new Error(`expected unknown, got ${outcome.kind}`)
    await db
      .prepare('UPDATE operator_permission_changes SET created_at = ? WHERE id = ?')
      .bind(createdAt, outcome.changeId)
      .run()
    return outcome.changeId
  }

  /** A request from the client: learn the levels, then make the change. */
  async function request(tier: string, overrides: Record<string, string>) {
    const levels = await learnLevels(overrides)
    const gate = mockGate()
    const outcome = await applyLevelChange(db, ENV, levels, inputFor(KIND, tier))
    gate.mockRestore()
    return outcome.kind
  }
  const listed = async () =>
    (await listPermissionChanges(db, 'ashton-price')).map((r) => r.to_tier).reverse()

  it('loading a page lists the change once, and so does a retry after it', async () => {
    await loseTheAnswer()
    await learnLevels(RAISED)
    expect(await listed()).toEqual(['autonomous'])
    expect(await request('autonomous', RAISED)).toBe('noop')
    expect(await listed()).toEqual(['autonomous'])
  })

  it('a later change to another level lists both, in order', async () => {
    await loseTheAnswer()
    expect(await request('refused', RAISED)).toBe('applied')
    expect(await listed()).toEqual(['autonomous', 'refused'])
  })

  it('a change the Operator did not take stays out, even once a retry takes', async () => {
    await loseTheAnswer()
    expect(await request('autonomous', {})).toBe('applied')
    // The level is now there, but the retry is what put it there.
    await learnLevels(RAISED)
    expect((await ledger()).map((r) => r.status)).toEqual(['submitted', 'applied'])
  })

  it('of two unconfirmed asks for the same level, only the newer one is listed', async () => {
    await loseTheAnswer()
    await loseTheAnswer('2026-01-02 00:00:00')
    await learnLevels(RAISED)
    expect((await ledger()).map((r) => r.status)).toEqual(['submitted', 'applied'])
  })

  it('settles nothing when the Operator did not give its levels', async () => {
    // The level asked for is the one on file, which is all a failed read leaves.
    const id = await loseTheAnswer()
    await db
      .prepare(
        "UPDATE operator_permission_changes SET to_tier = 'draft_for_review', delta_json = json_set(delta_json, '$[0].to', 'draft_for_review') WHERE id = ?"
      )
      .bind(id)
      .run()
    expect((await learnLevels({}, { status: 503 })).status).toBe('unavailable')
    expect(await listed()).toEqual([])
    await learnLevels({})
    expect(await listed()).toEqual(['draft_for_review'])
  })

  it('settles only the kind that is at the level asked for, on that seat alone', async () => {
    await loseTheAnswer()
    const elsewhere = await loseTheAnswer()
    const otherSeat = await loseTheAnswer()
    const move = (column: string, value: string, id: string) =>
      db
        .prepare(`UPDATE operator_permission_changes SET ${column} = ? WHERE id = ?`)
        .bind(value, id)
        .run()
    await move(
      'delta_json',
      JSON.stringify([{ actionClass: 'external_send_vendor', to: 'autonomous' }]),
      elsewhere
    )
    await move('customer_slug', 'smd-staging', otherSeat)
    await learnLevels(RAISED)
    expect((await ledger()).map((r) => r.status)).toEqual(['applied', 'submitted', 'submitted'])
  })

  /** A row as written before 2026-12-29: a routine's name and its three words. */
  const oldRow = (to: string | null, tier: string, status = 'submitted') =>
    db
      .prepare(
        'INSERT INTO operator_permission_changes (id, entity_id, customer_slug, routine, from_tier, ' +
          'to_tier, delta_json, actor_user_id, actor_email, actor_role, source, reason, status) ' +
          "VALUES (?, 'e1', 'ashton-price', 'Client verification', 'prepare-and-route', ?, ?, 'u1', ?, 'principal', 'portal', 'r', ?)"
      )
      .bind(
        crypto.randomUUID(),
        tier,
        JSON.stringify([{ personaSlug: 'operator', actionClass: KIND, to }]),
        ACTOR.email,
        status
      )
      .run()

  it('an open change from before still settles, a removal included', async () => {
    await oldRow('autonomous', 'auto-handle')
    await oldRow(null, 'flag-only')
    await learnLevels(RAISED)
    expect((await ledger()).map((r) => r.status)).toEqual(['applied', 'submitted'])
    await learnLevels({ [KIND]: 'refused' })
    expect((await ledger()).map((r) => r.status)).toEqual(['applied', 'applied'])
  })

  it('an open change from before is left alone once a newer one explains the level', async () => {
    await oldRow('autonomous', 'auto-handle')
    expect(await request('autonomous', {})).toBe('applied')
    await learnLevels(RAISED)
    expect((await ledger()).map((r) => r.status)).toEqual(['submitted', 'applied'])
  })

  it('costs one read when nothing is waiting', async () => {
    const prepare = vi.spyOn(db, 'prepare')
    await learnLevels(RAISED)
    expect(prepare).toHaveBeenCalledTimes(1)
  })

  it.each(['SELECT', 'UPDATE'])('a %s that fails is reported, never thrown', async (verb) => {
    await loseTheAnswer()
    const report = vi.spyOn(sentry, 'captureError').mockReturnValue()
    expect((await learnLevels(RAISED, { on: refusing(verb) })).status).toBe('ok')
    expect(report).toHaveBeenCalledTimes(1)
  })
})
