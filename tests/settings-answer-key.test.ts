/**
 * The portal's part of the settings answer key: for every settings file, kind
 * of action and saved client change, the level the portal shows and the levels
 * it offers. operator/bin/tests/answer_key_settings.py says what the key is for
 * and holds the seat's part; both read one file, answer_key_settings.json.
 *
 * A row reads: `level` shown ("unset": nobody has set one, which means no), the
 * `picks` offered to a seat whose agreement allows everything ("-": the portal
 * offers no control for that kind), and the `own` picks under the seat's own
 * routine grid, where it has one.
 *
 * THE SEAM. A later piece repoints the body of one of these and nothing else:
 * `shapes` (one file in every shape a reader must take), `portal` (the
 * portal's own read, from the file's text to the page's level and picks) and
 * `SAY` (today's stored word for each level).
 *
 * Recapture, for a reviewed change to what a client sees, never for a rename:
 *   SMD_ANSWER_KEY_WRITE=1 npx vitest run tests/settings-answer-key.test.ts
 */
import { createHash } from 'node:crypto'
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { parse, stringify } from 'yaml'

import { canonicalSettings, validate } from '../src/lib/operator/customer-yaml'
import { levelsOf, permissionKinds } from '../src/lib/operator/entitlement-compiler'
import {
  validateRoutineGrid,
  type RoutineGrid,
  type RoutineGridRow,
} from '../src/lib/operator/routine-grid'
import { projectCustomerYamlToConfigRow } from '../src/lib/portal/customer-config-projection'
import { inNewNames } from './helpers/new-settings-names'

const KEY = resolve('operator/bin/tests/answer_key_settings.json')
const CUSTOMERS = resolve('operator/customers')
const PRESETS = '_template/presets'
/** The definition's word for each level -> the word the programs hold today. */
const SAY = {
  handles_it: 'autonomous',
  asks_first: 'confirm',
  prepares_it: 'draft_for_review',
  refused: 'refused',
} as const
const CHANGES = ['none', ...Object.keys(SAY)]
const said = (held: string | undefined): string =>
  Object.entries(SAY).find(([, value]) => value === held)?.[0] ?? 'unset'

type Rows = Record<string, Record<string, string>>
interface Key {
  fill: Record<string, string>
  seat: Record<string, Rows>
  portal: Record<string, Rows>
}
const load = (): Key => JSON.parse(readFileSync(KEY, 'utf8')) as Key

const folders = [
  ...readdirSync(CUSTOMERS),
  ...readdirSync(join(CUSTOMERS, PRESETS)).map((preset) => `${PRESETS}/${preset}`),
].filter((folder) => existsSync(join(CUSTOMERS, folder, 'customer.yaml')))

/** The file's name in the key, as answer_key_settings.py's `name`. */
function nameOf(folder: string): string {
  if (folder.startsWith(PRESETS)) return `preset ${folder.slice(PRESETS.length + 1)}`
  return `seat ${createHash('sha256').update(folder).digest('hex').slice(0, 8)}`
}

/** The file's text in every shape a reader must take, a preset's blanks filled. */
function shapes(folder: string): Record<string, string> {
  let written = readFileSync(join(CUSTOMERS, folder, 'customer.yaml'), 'utf8')
  const fill = Object.entries(load().fill).sort(([a], [b]) => b.length - a.length)
  for (const [blank, value] of fill) written = written.replaceAll(blank, value)
  const old = canonicalSettings(parse(written))
  return {
    'as written': written,
    'old words': stringify(old),
    'new words': stringify(inNewNames(old)),
  }
}

/** One routine for each kind of action, each agreed at the most there is. */
function everyKind(kinds: string[]): RoutineGrid {
  const rows = kinds.map((kind): RoutineGridRow => ({
    routine: kind,
    letter_section: '1',
    skills: ['a-skill'],
    start_tier: 'handles_it',
    ceiling_tier: 'handles_it',
    start_verbatim: 'x',
    ceiling_verbatim: 'x',
    enforcement: {
      initiation: 'x',
      exposure_keys: { [kind]: SAY.handles_it },
      content_floor: false,
      banned_tools: [],
      notes: 'x',
    },
  }))
  return { adr: 'x', seat: 'x', persona: 'x', source_letter: 'x', rows }
}

function ownGrid(folder: string): RoutineGrid | null {
  const path = join(CUSTOMERS, folder, 'routine-grid.yaml')
  if (!existsSync(path)) return null
  const read = validateRoutineGrid(parse(readFileSync(path, 'utf8')))
  if (!read.ok) throw new Error(JSON.stringify(read.errors))
  return read.value
}

/** By kind of action, the portal's row for one settings file with `change` saved for every kind. */
function portal(
  text: string,
  change: string,
  kinds: string[],
  own: RoutineGrid | null
): Record<string, string> {
  const read = validate(parse(text))
  if (!read.ok) throw new Error(JSON.stringify(read.errors, null, 1))
  const row = projectCustomerYamlToConfigRow(read.value, {
    entityId: 'e',
    orgId: 'o',
    gitSha: 'a'.repeat(40),
    syncedAt: '2031-03-04T00:00:00.000Z',
    scheduleChangedAt: null,
  })
  const personas = JSON.parse(row.personas_json) as Parameters<typeof levelsOf>[0][]
  expect(personas).toHaveLength(1)
  const level = change in SAY ? SAY[change as keyof typeof SAY] : null
  const saved = level ? Object.fromEntries(kinds.map((k) => [k, level])) : {}
  const live = levelsOf(personas[0], saved)
  const picks = (grid: RoutineGrid, kind: string): string => {
    const control = permissionKinds(grid, live, row.vertical).find((k) => k.actionClass === kind)
    return control ? control.options.map(said).join(',') : '-'
  }
  const all = everyKind(kinds)
  return Object.fromEntries(
    kinds.map((kind) => {
      const shown = `level=${said(live.exposure[kind])} picks=${picks(all, kind)}`
      return [kind, own ? `${shown} own=${picks(own, kind)}` : shown]
    })
  )
}

describe('the settings answer key, portal', () => {
  it('holds every settings file and no other', () => {
    expect(Object.keys(load().portal).sort()).toEqual(folders.map(nameOf).sort())
  })

  it.each(folders.map((folder) => [nameOf(folder), folder]))('%s', (name, folder) => {
    const kinds = Object.keys(load().seat[name])
    expect(kinds).toHaveLength(9)
    const own = ownGrid(folder)
    const found: Record<string, Rows> = {}
    for (const [shape, text] of Object.entries(shapes(folder))) {
      const rows: Rows = Object.fromEntries(kinds.map((kind) => [kind, {}]))
      for (const change of CHANGES) {
        for (const [kind, row] of Object.entries(portal(text, change, kinds, own))) {
          rows[kind][change] = row
        }
      }
      found[shape] = rows
    }
    if (process.env.SMD_ANSWER_KEY_WRITE === '1') {
      const key = load()
      const portalRows = { ...key.portal, [name]: found['as written'] }
      key.portal = Object.fromEntries(
        Object.entries(portalRows).sort(([a], [b]) => (a < b ? -1 : 1))
      )
      writeFileSync(KEY, `${JSON.stringify(key, null, 2)}\n`)
    }
    const held = load().portal[name]
    for (const [shape, rows] of Object.entries(found)) {
      expect(rows, `${folder}, ${shape}`).toEqual(held)
    }
  })
})
