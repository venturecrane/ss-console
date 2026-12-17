/**
 * The seat inventory (scripts/lib/seat-inventory.ts) and everything derived
 * from it.
 *
 * Before this, the set of Operator seats was enumerated by hand in several
 * places with different rules: the Fly app registry, the release rings, the
 * obligation register's rollup, the since-removed overlay-ref-drift (which
 * excluded only `_template`, so it counted the other two scaffolds as seats), and the CI
 * projection scripts (one of which had no tombstone case). This file holds the
 * three guarantees that make "one inventory" true rather than aspirational:
 *
 *  1. DRIFT. Every generated file is byte-identical to what the inventory
 *     renders. Adding a seat dir, or editing a seat.yaml, without
 *     `npm run gen:seat-registries` fails here.
 *  2. ONE RULE. The TypeScript, Python and bash homes of the seat-dir rule agree
 *     on a fixture tree holding every kind of non-seat, a tombstone included.
 *  3. AUTHORED, NOT GUESSED. A seat cannot load without a seat.yaml that names
 *     its purpose (ADR 0107), its Fly app (or says why it has none) and its
 *     ring; two seats cannot claim one app; a release twin names one client seat,
 *     authors a ring after that client's, and a client has at most one twin.
 */

import { describe, expect, it, beforeAll, afterAll } from 'vitest'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync, cpSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import {
  loadSeatInventory,
  seatSlugs,
  skipReason,
  SeatInventoryError,
  type Seat,
} from '../scripts/lib/seat-inventory'
import { renderRingsYaml, renderSeatRegistries } from '../scripts/lib/seat-registries'

const ROOT = resolve('.')
const CUSTOMERS = resolve('operator/customers')

const SEAT_YAML = (
  app: string | null,
  ring: number,
  authored: string,
  extra = '',
  purpose = 'internal'
) =>
  `purpose: ${purpose}\n` +
  (app === null ? 'fly_app: null\nunprovisioned_reason: not stood up yet\n' : `fly_app: ${app}\n`) +
  `ring: ${ring}\nauthored: '${authored}'\n${extra}`

const TWIN_YAML = (app: string, client: string, extra = '', ring = 2) =>
  `purpose: release-twin\ntwin_of: ${client}\nfly_app: ${app}\nring: ${ring}\nauthored: '2026-01-01'\n${extra}`

/** A renderer-input seat (the loader's output shape). */
const seatOf = (over: Partial<Seat> & { slug: string }): Seat => ({
  purpose: 'internal',
  twinOf: null,
  flyApp: `hermes-${over.slug}`,
  unprovisionedReason: null,
  ring: 1,
  authored: '2026-01-01',
  client: over.slug,
  ...over,
})

function seatDir(root: string, name: string, seatYaml: string | null, customerYaml = true) {
  mkdirSync(join(root, name), { recursive: true })
  if (customerYaml) writeFileSync(join(root, name, 'customer.yaml'), 'seat: {}\n')
  if (seatYaml !== null) writeFileSync(join(root, name, 'seat.yaml'), seatYaml)
}

describe('generated registries are current (drift)', () => {
  it('every generated file matches what the inventory renders', async () => {
    const files = await renderSeatRegistries(ROOT, loadSeatInventory(CUSTOMERS))
    const stale = files
      .filter((f) => readFileSync(resolve(ROOT, f.path), 'utf8') !== f.text)
      .map((f) => f.path)
    expect(
      stale,
      `stale generated file(s): ${stale.join(', ')}. A seat dir or seat.yaml changed without ` +
        'regeneration. Run `npm run gen:seat-registries` and commit the result.'
    ).toEqual([])
  })

  it('the live inventory declares each seat purpose, and the one twin names its client', () => {
    expect(
      Object.fromEntries(
        loadSeatInventory(CUSTOMERS).map((s) => [s.slug, [s.purpose, s.twinOf, s.ring]])
      )
    ).toEqual({
      // The exact twin of ashton-price (twin.yaml), its release twin since 2026-11-10;
      // since 2026-12-15 it takes each release after the client (ADR 0107 amendment).
      'ap-staging': ['release-twin', 'ashton-price', 2],
      'ashton-price': ['client', null, 1],
      'ashton-price-marketing': ['client', null, 1],
      brokery: ['client', null, 2],
      'captain-mark': ['client', null, 2],
      'pilot-smokeball': ['demo', null, 2],
      'smd-guide': ['internal', null, 2],
      'smd-office': ['internal', null, 2],
    })
  })

  it('the live inventory is the eight seats, each with its authored app or null', () => {
    // A tripwire for the PR that introduced the inventory: the generated
    // registry was proven value-identical to the hand-kept one it replaced.
    // Adding or retiring a seat updates this list in the same change.
    expect(Object.fromEntries(loadSeatInventory(CUSTOMERS).map((s) => [s.slug, s.flyApp]))).toEqual(
      {
        'ap-staging': 'hermes-ap-staging',
        'ashton-price': 'hermes-ashton-price',
        // Authored, not yet provisioned (the firm creates its mailbox first).
        'ashton-price-marketing': null,
        brokery: 'hermes-brokery',
        'captain-mark': 'hermes-captain-mark',
        'pilot-smokeball': 'hermes-pilot-smokeball',
        'smd-guide': 'hermes-smd-guide',
        'smd-office': 'hermes-smd-office',
      }
    )
  })
})

describe('one seat-dir rule across TypeScript, Python and bash', () => {
  let root: string

  beforeAll(() => {
    root = mkdtempSync(join(tmpdir(), 'seat-inventory-'))
    seatDir(root, 'acme', SEAT_YAML('hermes-acme', 1, '2026-01-02'))
    seatDir(root, 'beta-firm', SEAT_YAML('hermes-beta-firm', 1, '2026-01-01'))
    // Not seats, every kind, each WITH a customer.yaml so only the rule excludes it.
    seatDir(root, '_template', null)
    seatDir(root, '_other-scaffold', null)
    seatDir(root, '_another-scaffold', null)
    seatDir(root, '.hidden', null)
    // A decommissioned tombstone keeps its customer.yaml AND its seat.yaml
    // (decommission.py renames the whole dir); it must still not be a seat.
    seatDir(root, 'gone.decommissioned.2026-10-01', SEAT_YAML('hermes-gone', 2, '2026-01-03'))
    seatDir(root, 'no-yaml', null, false)
    seatDir(root, 'Bad_Slug', null)
  })

  afterAll(() => rmSync(root, { recursive: true, force: true }))

  it('TypeScript: tombstones and scaffolds are not seats', () => {
    expect(seatSlugs(root)).toEqual(['acme', 'beta-firm'])
    expect(loadSeatInventory(root).map((s) => s.slug)).toEqual(['acme', 'beta-firm'])
    expect(skipReason('gone.decommissioned.2026-10-01')).toBe('tombstone')
    expect(skipReason('_another-scaffold')).toBe('scaffold')
  })

  it('Python (operator/bin/lib/seat_dirs.py) agrees', () => {
    const py = execFileSync('python3', ['-I', 'operator/bin/lib/seat_dirs.py', root], {
      encoding: 'utf8',
    })
    expect(JSON.parse(py)).toEqual(seatSlugs(root))
  })

  it('Python fleet rings (live_seats) agrees', () => {
    // Same stand-in as tests/handbook-integrity.test.ts: CI python has no pyyaml.
    const py = execFileSync(
      'python3',
      [
        '-I',
        '-c',
        'import sys, json, types; sys.modules.setdefault("yaml", types.ModuleType("yaml")); ' +
          'sys.path.insert(0, "operator"); from pathlib import Path; ' +
          'from bin.lib.fleet.rings import live_seats; ' +
          `print(json.dumps(live_seats(Path(${JSON.stringify(root)}))))`,
      ],
      { encoding: 'utf8' }
    )
    expect(JSON.parse(py)).toEqual(seatSlugs(root))
  })

  it('bash (scripts/lib/seat-dir.sh) classifies every name the same way', () => {
    const names = [
      'acme',
      'beta-firm',
      '_template',
      '_other-scaffold',
      '_another-scaffold',
      '.hidden',
      'gone.decommissioned.2026-10-01',
      'no-yaml',
    ]
    const script =
      'source scripts/lib/seat-dir.sh; for n in "$@"; do ' +
      'if r=$(seat_dir_skip_reason "$n"); then echo "$n $r"; else echo "$n -"; fi; done'
    const out = execFileSync('bash', ['-c', script, 'seat-dir', ...names], { encoding: 'utf8' })
    const bash = Object.fromEntries(
      out
        .trim()
        .split('\n')
        .map((l) => l.split(' '))
    )
    expect(bash).toEqual(Object.fromEntries(names.map((n) => [n, skipReason(n) ?? '-'])))
  })
})

describe('a seat is authored, not guessed', () => {
  const roots: string[] = []
  const fresh = () => {
    const r = mkdtempSync(join(tmpdir(), 'seat-inventory-'))
    roots.push(r)
    return r
  }
  afterAll(() => roots.forEach((r) => rmSync(r, { recursive: true, force: true })))

  it('refuses a seat with no seat.yaml, naming the file', () => {
    const r = fresh()
    seatDir(r, 'acme', null)
    expect(() => loadSeatInventory(r)).toThrow(/operator\/customers\/acme\/seat\.yaml: missing/)
  })

  it('refuses a seat.yaml with no fly_app, and says not to assume hermes-<slug>', () => {
    const r = fresh()
    seatDir(r, 'acme', "purpose: client\nring: 1\nauthored: '2026-01-01'\n")
    expect(() => loadSeatInventory(r)).toThrow(/Do not assume hermes-acme/)
  })

  it('refuses fly_app: null without a reason, and accepts it with one', () => {
    const r = fresh()
    seatDir(r, 'acme', "purpose: client\nfly_app: null\nring: 1\nauthored: '2026-01-01'\n")
    expect(() => loadSeatInventory(r)).toThrow(SeatInventoryError)
    writeFileSync(join(r, 'acme', 'seat.yaml'), SEAT_YAML(null, 1, '2026-01-01'))
    expect(loadSeatInventory(r)[0]).toMatchObject({
      flyApp: null,
      unprovisionedReason: 'not stood up yet',
    })
  })

  it('a paused seat carries its one-line reason; Python reads the same pauses', () => {
    // seat.yaml `paused:` turns the monitors off for a seat stopped on purpose.
    // The Python monitors read it as text (seat_dirs.paused_slugs), so the two
    // readers must agree on every authored form, and on a seat that is NOT
    // paused (the falsifier: a running seat stays read).
    const r = fresh()
    seatDir(
      r,
      'single',
      SEAT_YAML('hermes-single', 1, '2026-01-01', "paused: 'Stopped; it''s off.'\n")
    )
    seatDir(
      r,
      'double',
      SEAT_YAML('hermes-double', 1, '2026-01-01', 'paused: "Stopped to cut cost."\n')
    )
    seatDir(
      r,
      'bare',
      SEAT_YAML('hermes-bare', 1, '2026-01-01', 'paused: Stopped by hand  # why\n')
    )
    seatDir(r, 'running', SEAT_YAML('hermes-running', 1, '2026-01-01'))
    const ts = Object.fromEntries(
      loadSeatInventory(r)
        .filter((s) => s.paused)
        .map((s) => [s.slug, s.paused])
    )
    expect(ts).toEqual({
      single: "Stopped; it's off.",
      double: 'Stopped to cut cost.',
      bare: 'Stopped by hand',
    })
    const py = execFileSync(
      'python3',
      [
        '-I',
        '-c',
        'import sys, json; sys.path.insert(0, "operator"); ' +
          'from bin.lib.seat_dirs import paused_slugs; ' +
          `print(json.dumps(paused_slugs(${JSON.stringify(r)})))`,
      ],
      { encoding: 'utf8' }
    )
    expect(JSON.parse(py)).toEqual(ts)
  })

  it('refuses a paused that is empty, more than one line, or on a seat with no Fly app', () => {
    const r = fresh()
    seatDir(r, 'acme', SEAT_YAML('hermes-acme', 1, '2026-01-01', "paused: ''\n"))
    expect(() => loadSeatInventory(r)).toThrow(/paused, when authored, is one line/)
    writeFileSync(
      join(r, 'acme', 'seat.yaml'),
      SEAT_YAML('hermes-acme', 1, '2026-01-01', 'paused: |\n  line one\n  line two\n')
    )
    expect(() => loadSeatInventory(r)).toThrow(/paused, when authored, is one line/)
    writeFileSync(join(r, 'acme', 'seat.yaml'), SEAT_YAML(null, 1, '2026-01-01', 'paused: off\n'))
    expect(() => loadSeatInventory(r)).toThrow(/paused is only for a seat with a Fly app/)
  })

  it('refuses two seats claiming one Fly app (cross-tenant, ADR 0036)', () => {
    const r = fresh()
    seatDir(r, 'acme', SEAT_YAML('hermes-shared', 1, '2026-01-01'))
    seatDir(r, 'beta', SEAT_YAML('hermes-shared', 1, '2026-01-02'))
    expect(() => loadSeatInventory(r)).toThrow(/already acme's app/)
  })

  it('refuses unknown keys and an unquoted or malformed date', () => {
    const r = fresh()
    seatDir(r, 'acme', SEAT_YAML('hermes-acme', 1, '2026-01-01', 'lifecycle: live\n'))
    expect(() => loadSeatInventory(r)).toThrow(/unknown key\(s\): lifecycle/)
    writeFileSync(
      join(r, 'acme', 'seat.yaml'),
      'purpose: client\nfly_app: hermes-acme\nring: 1\nauthored: soon\n'
    )
    expect(() => loadSeatInventory(r)).toThrow(/authored is required/)
  })

  it('refuses a seat.yaml with no purpose, or one that is not a purpose (ADR 0107)', () => {
    const r = fresh()
    seatDir(r, 'acme', "fly_app: hermes-acme\nring: 1\nauthored: '2026-01-01'\n")
    expect(() => loadSeatInventory(r)).toThrow(/purpose is required/)
    writeFileSync(
      join(r, 'acme', 'seat.yaml'),
      SEAT_YAML('hermes-acme', 1, '2026-01-01', '', 'staging')
    )
    expect(() => loadSeatInventory(r)).toThrow(/client \| release-twin \| demo \| internal/)
  })

  it('a release twin names one client seat; twin_of belongs to no other purpose', () => {
    const r = fresh()
    seatDir(r, 'firm', SEAT_YAML('hermes-firm', 1, '2026-01-01', '', 'client'))
    seatDir(
      r,
      'firm-twin',
      "purpose: release-twin\nfly_app: hermes-firm-twin\nring: 2\nauthored: '2026-01-01'\n"
    )
    expect(() => loadSeatInventory(r)).toThrow(/needs twin_of/)
    writeFileSync(join(r, 'firm-twin', 'seat.yaml'), TWIN_YAML('hermes-firm-twin', 'nobody'))
    expect(() => loadSeatInventory(r)).toThrow(/twin_of nobody is not a seat/)
    seatDir(r, 'ours', SEAT_YAML('hermes-ours', 2, '2026-01-01'))
    writeFileSync(join(r, 'firm-twin', 'seat.yaml'), TWIN_YAML('hermes-firm-twin', 'ours'))
    expect(() => loadSeatInventory(r)).toThrow(
      /has purpose internal; a twin rehearses a client seat/
    )
    writeFileSync(join(r, 'firm-twin', 'seat.yaml'), TWIN_YAML('hermes-firm-twin', 'firm'))
    const twin = loadSeatInventory(r).find((s) => s.slug === 'firm-twin')
    expect(twin).toMatchObject({ purpose: 'release-twin', twinOf: 'firm', ring: 2 })
    writeFileSync(
      join(r, 'ours', 'seat.yaml'),
      SEAT_YAML('hermes-ours', 2, '2026-01-01', 'twin_of: firm\n')
    )
    expect(() => loadSeatInventory(r)).toThrow(/twin_of is only for purpose: release-twin/)
  })

  it('a client has at most one release twin', () => {
    const r = fresh()
    seatDir(r, 'firm', SEAT_YAML('hermes-firm', 1, '2026-01-01', '', 'client'))
    seatDir(r, 'twin-a', TWIN_YAML('hermes-twin-a', 'firm'))
    seatDir(r, 'twin-b', TWIN_YAML('hermes-twin-b', 'firm'))
    expect(() => loadSeatInventory(r)).toThrow(/already has a release twin \(twin-a\)/)
  })

  it('every seat authors a ring of 1 or more, and a twin a ring after its client (ADR 0107, 2026-12-15)', () => {
    const r = fresh()
    seatDir(r, 'firm', SEAT_YAML('hermes-firm', 1, '2026-01-01', '', 'client'))
    seatDir(r, 'firm-twin', TWIN_YAML('hermes-firm-twin', 'firm', '', 1))
    // FALSIFIER: drop the ring check in checkTwins and a twin in its client's ring
    // (or before it) is accepted, and a release can again reach the twin first.
    expect(() => loadSeatInventory(r)).toThrow(/ring 1 is not after firm's ring 1/)
    writeFileSync(join(r, 'firm-twin', 'seat.yaml'), TWIN_YAML('hermes-firm-twin', 'firm', '', 0))
    expect(() => loadSeatInventory(r)).toThrow(/ring is required: an integer of 1 or more/)
    writeFileSync(join(r, 'firm-twin', 'seat.yaml'), TWIN_YAML('hermes-firm-twin', 'firm'))
    expect(loadSeatInventory(r).find((s) => s.slug === 'firm-twin')?.ring).toBe(2)
    writeFileSync(
      join(r, 'firm', 'seat.yaml'),
      SEAT_YAML('hermes-firm', 0, '2026-01-01', '', 'client')
    )
    expect(() => loadSeatInventory(r)).toThrow(/ring is required: an integer of 1 or more/)
  })

  it('defaults client to the seat itself', () => {
    const r = fresh()
    seatDir(r, 'acme', SEAT_YAML('hermes-acme', 1, '2026-01-01'))
    seatDir(r, 'acme-two', SEAT_YAML('hermes-acme-two', 1, '2026-01-02', 'client: acme\n'))
    expect(loadSeatInventory(r).map((s) => [s.slug, s.client])).toEqual([
      ['acme', 'acme'],
      ['acme-two', 'acme'],
    ])
  })
})

describe('renderers', () => {
  it('orders a ring by authored date, then slug, and caps only the last ring', () => {
    const seat = (slug: string, ring: number, authored: string) => seatOf({ slug, ring, authored })
    const yaml = renderRingsYaml([
      seat('zeta', 2, '2026-01-01'),
      seat('alpha', 2, '2026-03-01'),
      seat('mid', 2, '2026-01-01'),
      seat('first', 1, '2026-05-01'),
    ])
    expect(yaml.slice(yaml.indexOf('\nrings:') + 1)).toBe(
      'rings:\n  - ring: 1\n    seats: [first]\n    bake_minutes: 10\n    max_parallel: 20\n  - ring: 2\n    seats: [mid, zeta, alpha]\n    max_parallel: 1\n'
    )
  })

  it('puts a seat with no Fly app in no ring (fleet release has nothing to deploy to)', () => {
    const seat = (slug: string, flyApp: string | null) =>
      seatOf({ slug, flyApp, unprovisionedReason: flyApp === null ? 'not stood up yet' : null })
    const yaml = renderRingsYaml([seat('live', 'hermes-live'), seat('pending', null)])
    // FALSIFIER: drop the flyApp filter in renderRingsYaml and `pending` joins ring 1.
    expect(yaml.slice(yaml.indexOf('\nrings:') + 1)).toBe(
      'rings:\n  - ring: 1\n    seats: [live]\n    max_parallel: 1\n'
    )
  })

  it('bakes a ring for the longest bake_minutes any of its seats authors (ADR 0096)', () => {
    const seat = (slug: string, ring: number, bakeMinutes: number | null) =>
      seatOf({ slug, ring, bakeMinutes })
    const yaml = renderRingsYaml([
      seat('a', 1, 10),
      seat('b', 1, 45),
      seat('c', 1, null),
      seat('d', 2, null),
      seat('e', 3, 99),
    ])
    // FALSIFIER: take the first or the smallest value and ring 1 bakes 10.
    // Every ring before the last, the first included, is a client ring: it rolls a
    // canary, then up to CLIENT_RING_PARALLEL seats at once. FALSIFIER: render
    // max_parallel only after the first ring and the first client ring rolls serially.
    expect(yaml).toContain(
      '  - ring: 1\n    seats: [a, b, c]\n    bake_minutes: 45\n    max_parallel: 20\n'
    )
    expect(yaml).toContain(
      '  - ring: 2\n    seats: [d]\n    bake_minutes: 10\n    max_parallel: 20\n'
    )
    // The last ring has no next ring to gate.
    expect(yaml).toContain('  - ring: 3\n    seats: [e]\n    max_parallel: 1\n')
  })

  it('writes no twins block: no client waits on its twin (ADR 0107, 2026-12-15)', () => {
    const yaml = renderRingsYaml([
      seatOf({ slug: 'firm', purpose: 'client', ring: 1 }),
      seatOf({ slug: 'firm-twin', purpose: 'release-twin', twinOf: 'firm', ring: 2 }),
      seatOf({ slug: 'ours', ring: 2 }),
    ])
    expect(yaml).not.toMatch(/^twins:/m)
    expect(yaml.slice(yaml.indexOf('\nrings:') + 1)).toBe(
      'rings:\n  - ring: 1\n    seats: [firm]\n    bake_minutes: 10\n    max_parallel: 20\n  - ring: 2\n    seats: [firm-twin, ours]\n    max_parallel: 1\n'
    )
  })

  it('refuses a bake_minutes that is not a whole minute count', () => {
    const r = mkdtempSync(join(tmpdir(), 'seat-inventory-bake-'))
    try {
      seatDir(r, 'acme', SEAT_YAML('hermes-acme', 1, '2026-01-01', 'bake_minutes: -5\n'))
      expect(() => loadSeatInventory(r)).toThrow(/bake_minutes/)
      writeFileSync(
        join(r, 'acme', 'seat.yaml'),
        SEAT_YAML('hermes-acme', 1, '2026-01-01', 'bake_minutes: 45\n')
      )
      expect(loadSeatInventory(r)[0].bakeMinutes).toBe(45)
    } finally {
      rmSync(r, { recursive: true, force: true })
    }
  })

  it('a new seat dir without regeneration makes the committed files stale', async () => {
    // The drift guarantee, proven on a copy so the repo tree is untouched:
    // render from the real inventory plus one new seat, and the result differs
    // from what is committed in exactly the registry and the rings.
    const root = mkdtempSync(join(tmpdir(), 'seat-inventory-'))
    try {
      cpSync(CUSTOMERS, root, { recursive: true })
      seatDir(root, 'new-seat', SEAT_YAML('hermes-new-seat', 2, '2026-12-01'))
      const files = await renderSeatRegistries(ROOT, loadSeatInventory(root))
      const stale = files
        .filter((f) => readFileSync(resolve(ROOT, f.path), 'utf8') !== f.text)
        .map((f) => f.path)
      expect(stale).toEqual([
        'src/lib/operator/fly-app-registry.generated.ts',
        'operator/fleet/rings.yaml',
        'src/lib/operator/seat-purposes.generated.ts',
        'scripts/lib/seat-purposes.generated.mjs',
        'operator/fleet/seats.yaml',
      ])
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })
})
