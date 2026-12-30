/**
 * The four words of the permission scale have one home, and an older spelling is
 * read as its word wherever one may still be stored: a routine list's file, one
 * projected earlier, or an old line on the Activity page. No program writes one.
 */
import { describe, expect, it } from 'vitest'
import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { parse } from 'yaml'
import { validate } from '../src/lib/operator/customer-yaml'
import { ACCEPTED_EXPOSURE_CEILINGS, type Persona } from '../src/lib/operator/customer-yaml/types'
import { PERMISSION_SCALE, permissionWord, wordNamedBy } from '../src/lib/operator/permission-scale'
import { validateRoutineGrid, type RoutineGrid } from '../src/lib/operator/routine-grid'
import {
  agreedLimitOf,
  compileLevelChange,
  levelsOf,
  permissionKinds,
  resolveRoutineLevel,
} from '../src/lib/operator/entitlement-compiler'
import { restrictiveness } from '../src/lib/operator/vertical-floors'
import { resolveRoutineGrid } from '../src/lib/portal/customer-config'
import { levelPhrase } from '../src/lib/portal/operator/tier-language'
import { seatSlugs } from '../scripts/lib/seat-inventory'
import { CONTRACT, CUSTOMERS, seatConfig } from './helpers/new-settings-names'

type RawGrid = { persona: string; rows: Record<string, unknown>[] }
const TIERS = ['start_tier', 'ceiling_tier'] as const

const gridFile = (dir: string): RawGrid =>
  parse(readFileSync(join(dir, 'routine-grid.yaml'), 'utf8')) as RawGrid
const LISTS = readdirSync(CUSTOMERS)
  .map((slug) => join(CUSTOMERS, slug))
  .concat(resolve('tests/fixtures/ap-shaped-seat'))
  .filter((dir) => existsSync(join(dir, 'routine-grid.yaml')))

function read(raw: unknown): RoutineGrid {
  const result = validateRoutineGrid(raw)
  if (!result.ok) throw new Error(JSON.stringify(result.errors))
  return result.value
}

/** What a stored level means, looked up in the contract and not with the code under test. */
function meant(stored: unknown) {
  const level = CONTRACT.scale.find((l) => [l.word, ...l.older].includes(String(stored)))
  if (!level) throw new Error(`${String(stored)} is no spelling of a level`)
  return level
}

/** The list with each level in its older spelling where `older` says so and in its word elsewhere. */
function spelled(raw: RawGrid, older: (at: number) => boolean): RawGrid {
  const copy = structuredClone(raw)
  copy.rows
    .flatMap((row) => TIERS.map((key) => ({ row, key })))
    .forEach(({ row, key }, at) => {
      const level = meant(row[key])
      row[key] = older(at) ? (level.older[0] ?? level.word) : level.word
    })
  return copy
}
const inWords = (raw: RawGrid) => spelled(raw, () => false)
const inOlderWords = (raw: RawGrid) => spelled(raw, () => true)

/** Everything the portal says and offers from a list, over one Operator's levels. */
function answers(grid: RoutineGrid, persona: Persona, vertical: string | null) {
  const mine = { ...grid, persona: persona.slug }
  const states: Record<string, string>[] = [
    {},
    { external_send_client: 'confirm' },
    { external_send: 'refused' },
  ]
  return states.map((saved) => {
    const live = levelsOf(persona, saved)
    const kinds = permissionKinds(mine, live, vertical)
    return {
      kinds,
      routines: mine.rows.map((r) => [r.routine, agreedLimitOf(r), resolveRoutineLevel(r, live)]),
      picks: kinds.flatMap(({ actionClass }) =>
        PERMISSION_SCALE.map(({ value }) =>
          compileLevelChange(mine, live, { actionClass, level: value, vertical })
        )
      ),
    }
  })
}

describe('one home for the scale', () => {
  it('is the contract, word for word and in its order', () => {
    expect(PERMISSION_SCALE).toEqual(CONTRACT.scale)
  })

  it('agrees with the client settings names and the levels a settings file may hold', () => {
    const levels = CONTRACT.values.filter((v) => v.each_value)
    expect(levels.length).toBeGreaterThan(0)
    const valueOf = Object.fromEntries(PERMISSION_SCALE.map((l) => [l.word, l.value]))
    for (const { map } of levels) expect(valueOf).toMatchObject(map)
    expect(PERMISSION_SCALE.map((l) => l.value).sort()).toEqual(
      [...ACCEPTED_EXPOSURE_CEILINGS].sort()
    )
  })

  it('no spelling means two levels, and less autonomy ranks as more restrictive', () => {
    const spellings = PERMISSION_SCALE.flatMap((l) => [l.word, l.value, ...l.older])
    expect(new Set(spellings).size).toBe(spellings.length)
    const ranks = PERMISSION_SCALE.map((l) => restrictiveness(l.value))
    expect(ranks).toEqual([...ranks].sort((a, b) => b - a))
  })

  it('every spelling of a level shows as the same words, and anything else as recorded', () => {
    for (const l of PERMISSION_SCALE) {
      const shown = [l.word, l.value, ...l.older].map(levelPhrase)
      expect(new Set(shown).size).toBe(1)
      expect(wordNamedBy(shown[0]), shown[0]).toBe(l.word)
    }
    expect(levelPhrase('constructor')).toBe('constructor')
  })
})

describe('every routine list in the repo', () => {
  it('stores only the four words', () => {
    const words: readonly string[] = PERMISSION_SCALE.map((l) => l.word)
    for (const dir of LISTS) {
      for (const row of gridFile(dir).rows) {
        for (const key of TIERS) expect(words, `${dir} ${String(row.routine)}`).toContain(row[key])
      }
    }
  })

  it('reads as the words it means, whichever way it is spelled, and is stored back in them', () => {
    expect(LISTS.length).toBeGreaterThan(1)
    for (const dir of LISTS) {
      const raw = gridFile(dir)
      const words = inWords(raw)
      expect(inOlderWords(raw)).not.toEqual(words)
      const mixes = [2, 3, 5].map((n) => spelled(raw, (at) => at % n === 0))
      for (const list of [raw, words, inOlderWords(raw), ...mixes]) {
        const stored = JSON.stringify(resolveRoutineGrid(JSON.stringify(list)))
        expect(stored).toBe(JSON.stringify(read(words)))
        const tiers = (JSON.parse(stored) as RawGrid).rows.map((r) => TIERS.map((key) => r[key]))
        expect(tiers, dir).toEqual(raw.rows.map((r) => TIERS.map((key) => meant(r[key]).word)))
      }
    }
  })
})

describe('no level, limit or choice depends on the spelling', () => {
  it.each(seatSlugs(CUSTOMERS))('%s', (slug) => {
    const yaml = validate(seatConfig(slug))
    if (!yaml.ok) throw new Error(JSON.stringify(yaml.errors))
    for (const persona of yaml.value.personas) {
      for (const dir of LISTS) {
        const raw = gridFile(dir)
        const now = answers(read(inWords(raw)), persona, yaml.value.vertical)
        const before = answers(read(inOlderWords(raw)), persona, yaml.value.vertical)
        expect(before).toEqual(now)
        expect(answers(read(raw), persona, yaml.value.vertical)).toEqual(now)
      }
    }
  })
})

describe('what the change was not built from', () => {
  const list = (row: Record<string, unknown>): RawGrid => {
    const raw = gridFile(resolve('tests/fixtures/ap-shaped-seat'))
    const base = raw.rows.find((r) => r.start_tier !== r.ceiling_tier)!
    const { start_tier_note: _note, ...plain } = base
    return { ...raw, rows: [{ ...plain, ...row }] }
  }

  it('an agreement written in the four words needs no note, and Asks first is a level it may set', () => {
    const [row] = read(
      list({ start_tier: 'asks_first', ceiling_tier: 'handles_it', start_verbatim: 'Asks first' })
    ).rows
    expect(row.start_tier).toBe('asks_first')
    const capped = read(
      list({
        start_tier: 'prepare-and-route',
        ceiling_tier: 'asks_first',
        start_verbatim: 'Prepares it',
      })
    ).rows[0]
    expect(agreedLimitOf(capped)).toBe('confirm')
  })

  it('a start above the limit is refused across spellings, and a program value is not a word', () => {
    const codes = (row: Record<string, unknown>) => {
      const result = validateRoutineGrid(list({ start_verbatim: 'Handles it', ...row }))
      return result.ok ? [] : result.errors.map((e) => e.code)
    }
    expect(codes({ start_tier: 'auto-handle', ceiling_tier: 'asks_first' })).toEqual([
      'StartAboveCeiling',
    ])
    expect(codes({ start_tier: 'draft_for_review', ceiling_tier: 'handles_it' })).toEqual([
      'EnumViolation',
    ])
    expect(permissionWord('autonomous')).toBeNull()
  })
})
