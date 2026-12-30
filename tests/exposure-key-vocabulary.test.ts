/**
 * Exposure-key vocabulary: the routine grid ⇄ seat override-store join (ss#2314).
 *
 * `routine-grid.yaml`'s `enforcement.exposure_keys` are the strings that INDEX
 * the seat's `exposure_override` table (keyed `(customer, persona,
 * action_class)`). They were validated only as "must be a string", so a typo
 * or a drifted name produced two silent failures:
 *
 *   read  — the level lookup missed the key and returned `flag-only`, which is
 *           ALSO the legitimate fail-closed answer for an unauthored key. The
 *           portal rendered a safety posture the Machine was not enforcing.
 *   write — the same string was posted as the override key, and the console
 *           never compared the Machine's `applied` echo to what it sent, so a
 *           change the seat ignored was recorded `status='applied'`.
 *
 * Every test here was run against unfixed code first and observed to fail;
 * the failure output is in the PR body. The fail-CLOSED posture is pinned
 * alongside each loudness assertion — a miss must be noisy AND refused, never
 * noisy and permitted (anti-pattern `imposed-defaults-on-client-posture`).
 */

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import {
  createTestD1,
  discoverNumericMigrations,
  runMigrations,
} from '@venturecrane/crane-test-harness'
import { readFileSync } from 'fs'
import path, { resolve } from 'path'
import { parse as parseYaml } from 'yaml'
import type { D1Database } from '@cloudflare/workers-types'
import { validate } from '../src/lib/operator/customer-yaml'
import {
  validateRoutineGrid,
  type RoutineGrid,
  type RoutineGridRow,
} from '../src/lib/operator/routine-grid'
import {
  compileLevelChange,
  levelsOf,
  resolveRoutineLevel,
  type LiveExposure,
} from '../src/lib/operator/entitlement-compiler'
import {
  applyLevelChange,
  listPermissionChanges,
} from '../src/lib/portal/operator/permission-change'

const migrationsDir = path.resolve(__dirname, '../migrations')
const AP = resolve('operator/customers/ashton-price')

/** A key no action-class vocabulary contains — one transposition from a real one. */
const TYPO_KEY = 'external_send_cleint'

function gridYaml(): Record<string, unknown> {
  return parseYaml(readFileSync(resolve(AP, 'routine-grid.yaml'), 'utf-8')) as Record<
    string,
    unknown
  >
}

function grid(): RoutineGrid {
  const r = validateRoutineGrid(gridYaml())
  if (!r.ok) throw new Error(`grid invalid: ${JSON.stringify(r.errors)}`)
  return r.value
}

function live(): LiveExposure {
  const r = validate(
    parseYaml(readFileSync(resolve(AP, 'customer.yaml'), 'utf-8')) as Record<string, unknown>
  )
  if (!r.ok) throw new Error('customer.yaml invalid')
  const p = r.value.personas.find((x) => x.slug === 'operator')
  if (!p) throw new Error('operator persona missing')
  return levelsOf(p)
}

/** The live grid row for `Client verification`, with its send key transposed. */
function typoRow(): RoutineGridRow {
  const row = grid().rows.find((r) => r.routine === 'Client verification')
  if (!row) throw new Error('Client verification row missing from the live grid')
  return {
    ...row,
    enforcement: { ...row.enforcement, exposure_keys: { [TYPO_KEY]: 'draft_for_review' } },
  }
}

/** The same row, key intact, but with that key legitimately unauthored on the seat. */
function unauthoredRow(): RoutineGridRow {
  const row = grid().rows.find((r) => r.routine === 'Client verification')
  if (!row) throw new Error('Client verification row missing from the live grid')
  return row
}

// -------------------------------------------------------------------------
// (a) read side — a key that matches nothing is distinguishable from a key
//     that is legitimately unauthored. Neither is a level; only one is a bug.
// -------------------------------------------------------------------------

describe('(a) a grid key absent from the honored vocabulary is loud, not silently flag-only', () => {
  it('reports the unknown key instead of degrading to an indistinguishable flag-only', () => {
    const stripped: LiveExposure = {
      personaSlug: 'operator',
      exposure: { internal_write: 'autonomous' },
      bounds: {},
      confirmed: true,
    }

    const bad = resolveRoutineLevel(typoRow(), stripped)
    const legit = resolveRoutineLevel(unauthoredRow(), stripped)

    // Both are fail-closed — the posture never relaxes because the key is wrong.
    expect(bad.level).toBeNull()
    expect(legit.level).toBeNull()

    // But they are no longer the same state: one is a config defect.
    expect(bad.unknownActionClass).toBe(TYPO_KEY)
    expect(legit.unknownActionClass).toBeNull()
    expect(bad).not.toEqual(legit)
  })
})

// -------------------------------------------------------------------------
// (b) write side — an override the seat cannot honor is refused up front, and
//     an unacknowledged change is never recorded as applied.
// -------------------------------------------------------------------------

describe('(b) an override under an unknown key is refused, never silently ignored', () => {
  it('compileLevelChange rejects a kind outside the vocabulary', () => {
    const g = grid()
    const patched: RoutineGrid = {
      ...g,
      rows: g.rows.map((r) => (r.routine === 'Client verification' ? typoRow() : r)),
    }
    const result = compileLevelChange(patched, live(), {
      actionClass: TYPO_KEY,
      level: 'draft_for_review',
      vertical: 'law-firm',
    })

    if (result.kind !== 'rejected') throw new Error(`expected a refusal, got ${result.kind}`)
    expect(result.rejection.code).toBe('unknown_exposure_key')
    expect(result.rejection.message).toContain(TYPO_KEY)
  })

  it('a gate 200 whose applied echo does not match the request is never listed as made', async () => {
    const db: D1Database = createTestD1()
    await runMigrations(db, { files: discoverNumericMigrations(migrationsDir) })

    const g = grid()

    // The Machine answers 200 but acknowledges an action class that is not the
    // one we sent — exactly what a key the seat dropped on the floor looks like.
    vi.spyOn(globalThis, 'fetch').mockImplementation(
      async () =>
        new Response(
          JSON.stringify({ applied: [], persona: 'operator', updated_at: '2026-08-12T00:00:00Z' }),
          { status: 200 }
        )
    )

    const outcome = await applyLevelChange(
      db,
      {
        OPERATOR_MCP_WEBHOOK_SECRET: 'test-master-secret',
        OPERATOR_RUNTIME_READ_URL: 'https://{app}.fly.test',
      },
      { grid: g, live: live() },
      {
        entityId: 'e1',
        customerSlug: 'ashton-price',
        actionClass: 'external_send_client',
        level: 'autonomous',
        reason: 'clean cycles',
        vertical: 'law-firm',
        actor: { userId: 'u1', email: 'admin@firm.example', role: 'principal' },
        source: 'portal',
      }
    )

    expect(outcome.kind).toBe('unknown')
    expect(await listPermissionChanges(db, 'ashton-price')).toHaveLength(0)
  })
})

// -------------------------------------------------------------------------
// (c) authoring time — the typo never ships.
// -------------------------------------------------------------------------

describe('(c) a typo in exposure_keys fails config validation', () => {
  it('rejects an action class outside the honored vocabulary', () => {
    const raw = gridYaml()
    const rows = raw.rows as Record<string, unknown>[]
    const target = rows.find(
      (r) => (r.enforcement as Record<string, unknown>)?.exposure_keys !== undefined
    )
    if (!target) throw new Error('no row with exposure_keys in the live grid')
    ;(target.enforcement as Record<string, unknown>).exposure_keys = {
      [TYPO_KEY]: 'draft_for_review',
    }

    const result = validateRoutineGrid(raw)
    expect(result.ok).toBe(false)
    if (result.ok) throw new Error('unreachable')
    expect(result.errors.map((e) => e.code)).toContain('InvalidActionClass')
    expect(result.errors.map((e) => e.path).join(' ')).toContain(TYPO_KEY)
  })

  it('rejects a ceiling value outside the ceiling vocabulary', () => {
    const raw = gridYaml()
    const rows = raw.rows as Record<string, unknown>[]
    const target = rows.find(
      (r) => (r.enforcement as Record<string, unknown>)?.exposure_keys !== undefined
    )
    if (!target) throw new Error('no row with exposure_keys in the live grid')
    ;(target.enforcement as Record<string, unknown>).exposure_keys = {
      external_send_client: 'mostly_autonomous',
    }

    const result = validateRoutineGrid(raw)
    expect(result.ok).toBe(false)
    if (result.ok) throw new Error('unreachable')
    expect(result.errors.map((e) => e.code)).toContain('InvalidActionCeiling')
  })

  /** A real routine list with one routine's saving at `level`, checked. */
  const savingAt = (level: string) => {
    const raw = gridYaml()
    const rows = raw.rows as { enforcement?: { exposure_keys?: Record<string, string> } }[]
    const at = rows.findIndex((r) => r.enforcement?.exposure_keys?.internal_write)
    rows[at].enforcement!.exposure_keys!.internal_write = level
    return { at, result: validateRoutineGrid(raw) }
  }

  it('reads the older saving level as the one that took its place', () => {
    const { at, result } = savingAt('draft_for_review')
    if (!result.ok) throw new Error(JSON.stringify(result.errors))
    expect(result.value.rows[at].enforcement.exposure_keys.internal_write).toBe('autonomous')
  })

  it('rejects confirm for saving', () => {
    const { result } = savingAt('confirm')
    if (result.ok) throw new Error('accepted')
    expect(result.errors.map((e) => e.message)).toEqual([
      expect.stringContaining('write handles_it (autonomous), or refused'),
    ])
  })

  it('the live shipped grids still validate (the guard constrains, it does not break them)', () => {
    expect(validateRoutineGrid(gridYaml()).ok).toBe(true)
    const pilot = parseYaml(
      readFileSync(resolve('tests/fixtures/ap-shaped-seat/routine-grid.yaml'), 'utf-8')
    )
    expect(validateRoutineGrid(pilot).ok).toBe(true)
  })
})

beforeEach(() => {
  vi.restoreAllMocks()
})

afterEach(() => {
  vi.restoreAllMocks()
})
