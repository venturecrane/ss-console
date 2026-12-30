/**
 * A customer.yaml may use the new settings names or the old ones, and nothing
 * downstream can tell which (src/lib/operator/customer-yaml/settings-names.ts).
 *
 * The table is held to the contract; every real seat file is unchanged by the
 * translation; the same file rewritten in the new names, wholly or in any random
 * mix, validates to the same value and projects to the same SQL; a file carrying
 * both words for one setting is refused.
 */
import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { stringify } from 'yaml'

import {
  SETTINGS_NAMES,
  canonicalSettings,
  inOldWords,
  settingsNameConflicts,
  usesNewSettingsNames,
  validate,
  type CustomerYaml,
} from '../src/lib/operator/customer-yaml'
import {
  buildProjectionSql,
  projectCustomerYamlToConfigRow,
} from '../src/lib/portal/customer-config-projection'
import { diffPaths, readTwinDeclaration, twinDrift } from '../scripts/lib/twin-drift'
import {
  CONTRACT,
  CUSTOMERS,
  inNewNames,
  seatConfig,
  seatsWithConfig,
} from './helpers/new-settings-names'

const SEATS = seatsWithConfig()
const LIVE = SEATS.filter((s) => !s.startsWith('_') && !s.includes('.decommissioned.'))

function valid(doc: unknown): CustomerYaml {
  const r = validate(doc)
  if (!r.ok) throw new Error(JSON.stringify(r.errors.slice(0, 5), null, 1))
  return r.value
}

const sql = (yaml: CustomerYaml): string =>
  buildProjectionSql(
    projectCustomerYamlToConfigRow(yaml, {
      entityId: 'e',
      orgId: 'o',
      gitSha: 'a'.repeat(40),
      syncedAt: '2026-01-01T00:00:00.000Z',
      scheduleChangedAt: null,
    }),
    'test'
  )

/** The seat's file as every program reads it: in the old names, whichever it is written in. */
const asRead = (slug: string): unknown => canonicalSettings(seatConfig(slug))

/** A seeded coin, so a failing mix can be run again. */
function coin(seed: number): () => boolean {
  let s = seed
  return () => {
    s = (Math.imul(s, 1664525) + 1013904223) >>> 0
    return (s >>> 16) % 2 === 0
  }
}

/** A small file with every setting in the table. */
const EVERY = {
  personas: [
    {
      slug: 'operator',
      entitlements: {
        exposure: { external_send: 'draft_for_review', internal_write: 'autonomous' },
        exposure_ceiling: { external_send: 'confirm' },
      },
      skills: [{ name: 'a-skill', settings: { per_job_cap_usd: 25, monthly_budget_usd: 50 } }],
    },
  ],
  people: [{ name: 'P', channel: 'email' }],
  memory: { user_profile_enabled: false },
  machine: { lane_memory_mb: 1024 },
  users: [{ email: 'p@example.com', role: 'principal' }],
}

describe('the table', () => {
  it('is the contract, word for word and in its order', () => {
    const { scale: _scale, ...names } = CONTRACT
    expect(SETTINGS_NAMES).toEqual(names)
  })
})

describe('every real file', () => {
  it('there are live seats to judge', () => {
    expect(LIVE.length).toBeGreaterThan(1)
  })

  it.each(SEATS)('%s is read in one form, and a file in the old names is untouched', (slug) => {
    const doc = seatConfig(slug)
    const read = canonicalSettings(doc)
    expect(usesNewSettingsNames(read)).toBe(false)
    expect(canonicalSettings(read)).toBe(read)
    expect(settingsNameConflicts(doc)).toEqual([])
  })

  // Seats that take the new word with their next image. One that has moved must come off this list.
  const STILL_TO_MOVE = ['ashton-price-marketing', 'pilot-smokeball']

  it.each(LIVE)(
    '%s sets no level its kind of action no longer has, unless it is still to move',
    (slug) => {
      const named = inOldWords(seatConfig(slug))
      // The same object: neither spelling of an older level was there to be read as another.
      expect(canonicalSettings(named) === named).toBe(!STILL_TO_MOVE.includes(slug))
    }
  )

  it.each(LIVE)('%s still holding the older saving level reads as one that saves', (slug) => {
    const at = (level: string): unknown => {
      const doc = structuredClone(asRead(slug)) as {
        personas: { entitlements: Record<string, Record<string, string> | undefined> }[]
      }
      for (const { entitlements: granted } of doc.personas) {
        for (const key of ['exposure', 'exposure_ceiling']) {
          granted[key] = { ...granted[key], internal_write: level }
        }
      }
      return doc
    }
    const now = sql(valid(at('autonomous')))
    const older = at('draft_for_review')
    expect(usesNewSettingsNames(older)).toBe(false)
    expect(sql(valid(older))).toBe(now)
    expect(sql(valid(inNewNames(older)))).toBe(now)
  })
})

describe('the same file in the new names', () => {
  it('every setting in the table is renamed by the rewrite and translated back', () => {
    const text = JSON.stringify(inNewNames(EVERY))
    for (const { new: word } of CONTRACT.keys) expect(text).toContain(`"${word}"`)
    expect(canonicalSettings(JSON.parse(text))).toEqual(EVERY)
  })

  it.each(LIVE)('%s validates to the same value and projects to the same SQL', (slug) => {
    const doc = asRead(slug)
    const renamed = inNewNames(doc)
    expect(usesNewSettingsNames(renamed)).toBe(true)
    const before = valid(doc)
    const after = valid(renamed)
    // JSON too: the projected columns are text, so key order counts.
    expect(JSON.stringify(after)).toBe(JSON.stringify(before))
    expect(after).toEqual(before)
    expect(sql(after)).toBe(sql(before))
  })

  it.each(LIVE)('%s renamed in only some places, forty random mixes, reads the same', (slug) => {
    const doc = asRead(slug)
    const want = JSON.stringify(canonicalSettings(doc))
    let mixed = 0
    for (let seed = 1; seed <= 40; seed++) {
      const some = inNewNames(doc, coin(seed))
      const frozen = JSON.stringify(some)
      if (usesNewSettingsNames(some)) mixed++
      expect(JSON.stringify(canonicalSettings(some)), `seed ${seed}`).toBe(want)
      expect(JSON.stringify(some), 'the input is never changed').toBe(frozen)
      expect(settingsNameConflicts(some)).toEqual([])
    }
    expect(mixed).toBeGreaterThan(20)
  })
})

describe('both words for one setting', () => {
  // Generated from the table: at each place, the new word beside the old one.
  const places = CONTRACT.keys.map((k) => ({ ...k, label: `${k.at}: ${k.new} beside ${k.old}` }))

  it.each(places)('$label is refused, naming both paths', ({ at, new: word, old }) => {
    const doc = structuredClone(EVERY) as unknown
    const steps = at.split('.').map((s) => s.replace('[]', ''))
    let node = doc as Record<string, unknown>
    for (const s of steps) {
      const child = node[s]
      node = (Array.isArray(child) ? child[0] : child) as Record<string, unknown>
    }
    node[word] = node[old]
    const found = settingsNameConflicts(doc)
    expect(found).toHaveLength(1)
    expect(found[0].newPath.endsWith(`.${word}`)).toBe(true)
    expect(found[0].oldPath.endsWith(`.${old}`)).toBe(true)
    // The old word is what a reader sees.
    expect(canonicalSettings(doc)).toEqual(EVERY)

    const r = validate(doc)
    expect(r.ok).toBe(false)
    const twice = r.ok ? [] : r.errors.filter((e) => e.code === 'SettingNamedTwice')
    expect(twice).toHaveLength(1)
    expect(twice[0].message).toContain(found[0].newPath)
    expect(twice[0].message).toContain(found[0].oldPath)
  })

  it('names the paths as the author wrote them, under a renamed parent', () => {
    const doc = {
      personas: [
        {},
        { permissions: { set: { read: 'handles_it' }, exposure: { read: 'confirm' } } },
      ],
    }
    expect(settingsNameConflicts(doc)).toEqual([
      { newPath: 'personas[1].permissions.set', oldPath: 'personas[1].permissions.exposure' },
    ])
  })
})

describe('an error names the path the author wrote', () => {
  it('for a bad value under renamed keys', () => {
    const doc = structuredClone(asRead(LIVE[0])) as {
      personas: { entitlements: { exposure: Record<string, unknown> } }[]
    }
    doc.personas[0].entitlements.exposure.internal_write = 'sometimes'
    const oldErrors = validate(doc)
    const newErrors = validate(inNewNames(doc))
    if (oldErrors.ok || newErrors.ok) throw new Error('a bad level validated')
    const paths = newErrors.errors.map((e) => e.path)
    expect(oldErrors.errors.map((e) => e.path)).toContain(
      'personas[0].entitlements.exposure.internal_write'
    )
    expect(paths).toContain('personas[0].permissions.set.internal_write')
    expect(paths.join(' ')).not.toContain('entitlements')
  })
})

describe('shapes the paths do not expect', () => {
  /** Every node of `doc` replaced in turn by each value no path expects. */
  function* broken(doc: unknown): Generator<unknown> {
    const odd: unknown[] = [null, 0, 'text', [], {}, [[null]], { toString: 1 }]
    for (const v of odd) yield v
    if (typeof doc !== 'object' || doc === null) return
    for (const key of Object.keys(doc)) {
      for (const child of broken((doc as Record<string, unknown>)[key])) {
        const copy = structuredClone(doc) as Record<string, unknown>
        copy[key] = child
        yield copy
      }
    }
  }

  it('never throw, are never changed, and translate the same twice', () => {
    let n = 0
    for (const base of [EVERY, inNewNames(EVERY)]) {
      for (const doc of broken(base)) {
        n++
        const before = JSON.stringify(doc)
        const once = canonicalSettings(doc)
        expect(JSON.stringify(doc)).toBe(before)
        expect(canonicalSettings(once)).toBe(once)
        settingsNameConflicts(doc)
        expect(validate(doc).ok).toBe(false)
      }
    }
    expect(n).toBeGreaterThan(200)
  })

  it('an unknown value, an inherited name and the same words elsewhere are left alone', () => {
    const doc = {
      personas: [{ slug: 'p', entitlements: { exposure: { read: 'constructor', b: 7 } } }],
      users: [{ role: 'toString' }],
      form_letters: { agencies: [{ communication_channel: 'fax', set: 1, limit: 2 }] },
      limit: 3,
    }
    expect(canonicalSettings(doc)).toBe(doc)
  })
})

describe('the seat reads the same words (the Python twin)', () => {
  it('translates every live file, renamed in random places, to the same document', () => {
    const docs = LIVE.flatMap((s, i) =>
      [1, 2, 3].map((k) => inNewNames(seatConfig(s), coin(i * 7 + k)))
    )
    for (const level of ['draft_for_review', 'prepares_it']) {
      const levels = { internal_write: level, external_send: level }
      docs.push({ personas: [{ entitlements: { exposure: levels, exposure_ceiling: levels } }] })
    }
    const r = spawnSync(
      'python3',
      [
        '-c',
        'import json,sys\nfrom shared import seat_config as c\n' +
          'print(json.dumps([[c.canonical(d), c.uses_new_names(d)] for d in json.load(sys.stdin)]))',
      ],
      {
        cwd: resolve('operator/hermes-smd-overlay'),
        input: JSON.stringify(docs),
        encoding: 'utf8',
        maxBuffer: 1 << 28,
      }
    )
    expect(r.stderr).toBe('')
    expect(JSON.parse(r.stdout)).toEqual(
      docs.map((d) => [canonicalSettings(d), usesNewSettingsNames(d)])
    )
  })
})

describe('a twin and its client may move to the new names at different times', () => {
  const twins = LIVE.flatMap((s) => readTwinDeclaration(CUSTOMERS, s) ?? [])

  function drift(rename: (slug: string) => boolean, change?: (doc: unknown) => unknown) {
    const decl = twins[0]
    const root = mkdtempSync(join(tmpdir(), 'names-'))
    try {
      for (const slug of [decl.twin, decl.twinOf]) {
        mkdirSync(join(root, slug))
        const doc = rename(slug) ? inNewNames(seatConfig(slug)) : seatConfig(slug)
        const out = slug === decl.twin && change ? change(doc) : doc
        writeFileSync(join(root, slug, 'customer.yaml'), stringify(out))
      }
      return twinDrift(root, decl)
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  }

  it('there is a twin to judge', () => expect(twins.length).toBeGreaterThan(0))

  it('no drift when only one of the two is renamed', () => {
    const now = drift(() => false)
    expect(now).toEqual({ undeclared: [], stale: [] })
    expect(drift((s) => s === twins[0].twin)).toEqual(now)
    expect(drift((s) => s === twins[0].twinOf)).toEqual(now)
  })

  it('a renamed setting whose value differs is still drift', () => {
    const report = drift(
      () => true,
      (doc) => {
        const d = structuredClone(doc) as { personas: { permissions: { set: object } }[] }
        d.personas[0].permissions.set = { ...d.personas[0].permissions.set, a_class: 'asks_first' }
        return d
      }
    )
    expect(report.undeclared).toHaveLength(1)
    expect(report.undeclared[0]).toMatch(/\.entitlements\.exposure\.a_class$/)
  })

  it('a declared path may use either word, and a stale one is named as written', () => {
    const root = mkdtempSync(join(tmpdir(), 'names-'))
    try {
      const files = {
        twin: { machine: { work_memory_mb: 1 } },
        client: { machine: { lane_memory_mb: 2 } },
      }
      for (const [slug, doc] of Object.entries(files)) {
        mkdirSync(join(root, slug))
        writeFileSync(join(root, slug, 'customer.yaml'), stringify(doc))
      }
      const paths = ['machine.work_memory_mb', 'personas[slug=x].permissions.limit']
      const decl = {
        twin: 'twin',
        twinOf: 'client',
        differences: paths.map((path) => ({ path, why: 'test' })),
      }
      expect(twinDrift(root, decl)).toEqual({ undeclared: [], stale: [paths[1]] })
      expect(diffPaths(files.twin, files.client)).not.toEqual([])
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })
})
