/**
 * The permission compiler (#2003): what may be picked for a kind of action, and
 * the one change a pick becomes. Run against the live ashton-price grid and
 * customer.yaml, because its whole job is to be right about a seat's authored
 * limits; synthetic levels cover states no seat is in today.
 */

import { describe, it, expect } from 'vitest'
import { existsSync, readFileSync, readdirSync } from 'fs'
import { join, resolve } from 'path'
import { parse as parseYaml } from 'yaml'
import { validate } from '../src/lib/operator/customer-yaml'
import type { Persona } from '../src/lib/operator/customer-yaml/types'
import {
  validateRoutineGrid,
  type RoutineGrid,
  type RoutineGridRow,
} from '../src/lib/operator/routine-grid'
import {
  compileLevelChange,
  levelsOf,
  permissionKinds,
  requestFromRoutineForm,
  resolveRoutineLevel,
  sendActionClassOf,
  type LiveExposure,
} from '../src/lib/operator/entitlement-compiler'

const CUSTOMERS = resolve('operator/customers')
const read = (slug: string, file: string): unknown =>
  parseYaml(readFileSync(join(CUSTOMERS, slug, file), 'utf-8'))

function gridOf(slug: string): RoutineGrid | null {
  if (!existsSync(join(CUSTOMERS, slug, 'routine-grid.yaml'))) return null
  const result = validateRoutineGrid(read(slug, 'routine-grid.yaml'))
  if (!result.ok) throw new Error(`${slug} grid invalid: ${JSON.stringify(result.errors)}`)
  return result.value
}

function personasOf(slug: string): Persona[] {
  const result = validate(read(slug, 'customer.yaml'))
  if (!result.ok) throw new Error(`${slug} invalid: ${JSON.stringify(result.errors)}`)
  return result.value.personas
}

const grid = gridOf('ashton-price')!
const operator = personasOf('ashton-price').find((p) => p.slug === grid.persona)!
const live = (overrides: Record<string, string> = {}): LiveExposure => levelsOf(operator, overrides)
const rowNamed = (name: string): RoutineGridRow => grid.rows.find((r) => r.routine === name)!
const kindNamed = (kind: string, levels = live()) =>
  permissionKinds(grid, levels, 'law-firm').find((k) => k.actionClass === kind)!
const compile = (actionClass: string, level: string, levels = live()) =>
  compileLevelChange(grid, levels, { actionClass, level, vertical: 'law-firm' })
const codeOf = (result: ReturnType<typeof compile>) =>
  result.kind === 'rejected' ? result.rejection.code : result.kind

describe('the level a routine runs at', () => {
  it('a routine with no kind to send under stands at its agreed level wherever it may write', () => {
    // `draft_for_review` on internal_write EXECUTES the write (the overlay's
    // _enforce_resolved), so it caps nothing; refused and unset are no level.
    const fixed = grid.rows.filter((r) => sendActionClassOf(r) === null)
    expect(fixed.some((r) => r.start_tier !== 'surfaces_it')).toBe(true)
    const writing = (write?: 'autonomous' | 'draft_for_review' | 'refused'): LiveExposure => ({
      ...live(),
      exposure: write ? { internal_write: write } : {},
    })
    for (const row of fixed) {
      const held = resolveRoutineLevel(row, writing('draft_for_review')).level
      expect(held, row.routine).not.toBeNull()
      expect(resolveRoutineLevel(row, writing('autonomous')).level).toBe(held)
      expect(resolveRoutineLevel(row, writing('refused')).level).toBeNull()
      expect(resolveRoutineLevel(row, writing()).level).toBeNull()
    }
    expect(resolveRoutineLevel(rowNamed('Medical chronology'), live()).level).toBe('autonomous')
  })

  it('comes from the live level of its kind, and an unset kind is not a level', () => {
    const row = rowNamed('Client verification')
    expect(resolveRoutineLevel(row, live()).level).toBe('draft_for_review')
    for (const saved of ['refused', 'autonomous']) {
      expect(resolveRoutineLevel(row, live({ external_send_client: saved })).level).toBe(saved)
    }
    expect(resolveRoutineLevel(row, { ...live(), exposure: {} }).level).toBeNull()
  })

  it('a saved level above the seat bound shows as the bound the seat enforces', () => {
    expect(live({ external_send: 'autonomous' }).exposure.external_send).toBe('draft_for_review')
    // A kind with no authored level and no limit is bounded at refused.
    const bare = levelsOf(
      { slug: 'operator', entitlements: { exposure: {} } },
      { external_send_client: 'autonomous' }
    )
    expect(bare.exposure.external_send_client).toBe('refused')
  })
})

describe('what an administrator may pick', () => {
  it('five routines sit under the one kind that moves them, and every routine is counted once', () => {
    expect(kindNamed('external_send').routines).toEqual([
      'Separate statement',
      'Meet-and-confer letter',
      'Motion package',
      "Minor's compromise packet",
      'Trial binder',
    ])
    const moved = permissionKinds(grid, live(), 'law-firm').flatMap((k) => k.routines)
    const fixed = grid.rows.filter((r) => sendActionClassOf(r) === null).map((r) => r.routine)
    expect([...moved, ...fixed].sort()).toEqual(grid.rows.map((r) => r.routine).sort())
  })

  it('stops at the authored limit', () => {
    expect(kindNamed('external_send').options).toEqual(['refused', 'draft_for_review'])
    expect(kindNamed('external_send_client').options).toEqual([
      'refused',
      'draft_for_review',
      'autonomous',
    ])
  })

  it('stops at the tightest agreement among the routines it moves', () => {
    const shared: RoutineGrid = {
      ...grid,
      rows: [
        ...grid.rows,
        {
          ...rowNamed('Client verification'),
          routine: 'Capped sibling',
          ceiling_tier: 'prepares_it',
        },
      ],
    }
    const kind = permissionKinds(shared, live(), null).find(
      (k) => k.actionClass === 'external_send_client'
    )!
    expect(kind.routines).toHaveLength(2)
    expect(kind.limit).toBe('draft_for_review')
  })

  it('never offers Asks first, and refuses it even where the limit would allow it', () => {
    for (const kind of permissionKinds(grid, live(), 'law-firm')) {
      expect(kind.options).not.toContain('confirm')
    }
    expect(codeOf(compile('external_send_client', 'confirm'))).toBe('asks_first_unavailable')
  })

  it('offers exactly what the compiler accepts, for every kind at every level in force', () => {
    const levels = ['refused', 'draft_for_review', 'confirm', 'autonomous'] as const
    for (const { actionClass } of permissionKinds(grid, live(), 'law-firm')) {
      for (const current of levels) {
        const at = { ...live(), exposure: { ...live().exposure, [actionClass]: current } }
        const { options } = kindNamed(actionClass, at)
        for (const pick of levels) {
          const accepted = compile(actionClass, pick, at).kind !== 'rejected'
          expect(accepted, `${actionClass} ${current} to ${pick}`).toBe(
            pick === current || options.includes(pick)
          )
        }
      }
    }
  })
})

describe('compiling a pick', () => {
  it('a raise and a lowering are each one change to one kind', () => {
    expect(compile('external_send_client', 'autonomous')).toEqual({
      kind: 'change',
      change: {
        personaSlug: 'operator',
        actionClass: 'external_send_client',
        from: 'draft_for_review',
        to: 'autonomous',
        direction: 'raise',
      },
    })
    expect(compile('external_send', 'refused')).toMatchObject({
      change: { from: 'draft_for_review', to: 'refused' },
    })
  })

  it('unset and refused are the same answer, so neither is a change from the other', () => {
    const unset = { ...live(), exposure: {} }
    expect(compile('external_send_client', 'refused', unset).kind).toBe('noop')
    expect(compile('external_send_client', 'draft_for_review', unset)).toMatchObject({
      change: { from: null, to: 'draft_for_review' },
    })
  })

  it('refuses everything else', () => {
    expect(codeOf(compile('external_send', 'autonomous'))).toBe('above_limit')
    expect(codeOf(compile('external_send_client', 'full'))).toBe('invalid_level')
    expect(codeOf(compile('internal_write', 'refused'))).toBe('not_changeable')
    expect(codeOf(compile('commitment', 'autonomous'))).toBe('not_changeable')
    expect(codeOf(compile('external_send_cleint', 'refused'))).toBe('unknown_exposure_key')
    expect(
      codeOf(compile('external_send_client', 'refused', { ...live(), personaSlug: 'other' }))
    ).toBe('persona_missing')
  })
})

/**
 * The rules before 2026-12-29, when a change named a routine: its send key, the
 * value its new word stood for, and its own agreed ceiling as the only bound.
 * One pick now does more: from `confirm`, "Prepares it" used to be read as no
 * change, because the old words had none for Asks first. It is a real lowering.
 */
const OLD_TIERS = ['flag-only', 'prepare-and-route', 'auto-handle']
const NOW_STORED = ['surfaces_it', 'prepares_it', 'handles_it']
const OLD_VALUE = ['refused', 'draft_for_review', 'autonomous']
function oldWay(row: RoutineGridRow, tier: string) {
  const kind = sendActionClassOf(row)
  const target = OLD_TIERS.indexOf(tier)
  if (kind === null || target > NOW_STORED.indexOf(row.ceiling_tier)) return null
  return { actionClass: kind, to: OLD_VALUE[target] }
}

describe('naming the kind permits exactly what naming the routine did', () => {
  const slugs = readdirSync(CUSTOMERS).filter((s) =>
    existsSync(join(CUSTOMERS, s, 'customer.yaml'))
  )

  it('covers more than one seat', () => expect(slugs.length).toBeGreaterThan(1))

  it.each(slugs)('%s: every pick stores the same value for the same kind', (slug) => {
    const own = gridOf(slug)
    for (const persona of personasOf(slug)) {
      // A seat with no grid has nothing to change; the firm's grid is laid over
      // its levels so its limits are still exercised.
      const seatGrid = own?.persona === persona.slug ? own : { ...grid, persona: persona.slug }
      const levels = levelsOf(persona)
      let compared = 0
      for (const row of seatGrid.rows) {
        for (const tier of OLD_TIERS) {
          const old = oldWay(row, tier)
          const request = requestFromRoutineForm(seatGrid, row.routine, tier)
          const result =
            request && compileLevelChange(seatGrid, levels, { ...request, vertical: null })
          const where = `${slug}/${persona.slug}/${row.routine} to ${tier}`
          if (old === null) {
            // Refused before, refused now.
            expect(result === null || result.kind === 'rejected', where).toBe(true)
            continue
          }
          compared++
          expect(request, where).toEqual({ actionClass: old.actionClass, level: old.to })
          const current = levels.exposure[old.actionClass] ?? 'refused'
          if (result!.kind === 'change') {
            expect(result!.change, where).toMatchObject(old)
          } else if (result!.kind === 'noop') {
            expect(old.to, where).toBe(current)
          } else {
            // The one new refusal: a value the Machine itself would have refused.
            expect(result!.rejection.code, where).toBe('above_limit')
            expect(own, `${where}: a seat with its own grid loses no pick`).toBeNull()
          }
        }
      }
      expect(compared).toBeGreaterThan(0)
    }
  })
})
