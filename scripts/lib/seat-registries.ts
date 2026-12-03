/**
 * Renderers for the files derived from the seat inventory
 * (scripts/lib/seat-inventory.ts). Pure: inventory in, file text out. The
 * generator (scripts/gen-seat-registries.ts) writes them; the drift test
 * (tests/seat-inventory.test.ts) renders them and compares to what is committed.
 * Output goes through the repo's prettier config, so a generated file is
 * format:check-clean by construction.
 */

import { format, resolveConfig } from 'prettier'
import { resolve } from 'node:path'
import { twinsByClient, type Seat } from './seat-inventory'

export interface GeneratedFile {
  /** Repo-relative path. */
  path: string
  text: string
}

const REGEN = 'Regenerate with `npm run gen:seat-registries`'

const RINGS_HEADER = `# GENERATED from operator/customers/<slug>/seat.yaml (\`ring:\`, \`purpose:\`, \`twin_of:\`) by
# scripts/gen-seat-registries.ts. Do not edit: change the seat's seat.yaml and
# run \`npm run gen:seat-registries\`. tests/seat-inventory.test.ts fails while
# this file is stale.
#
# Release rings: which seats take a release first. MEMBERSHIP ONLY.
#
# \`operator/bin/fleet release\` walks these in order. A ring finishes before the
# next starts; any seat that FAILS (smoke red, so it is rolled back) halts the
# whole rollout, so a defect stops at the smallest ring that shows it. A seat
# that ends in a TOOLING ERROR (nothing decided) stalls only itself and is
# retried; it never holds the rings after it back. Ring 0 is the release twins
# (seat.yaml \`purpose: release-twin\`, ring derived, ADR 0107). The client's seat
# follows at once, with no bake (2026-10-30: with one client, a fix must not
# wait an hour behind SMD's own seats); SMD's other seats come after. The last
# ring always deploys one seat at a time; a ring between rolls a canary first
# (its first seat, alone), then every other seat at once (max_parallel,
# CLIENT_RING_PARALLEL in scripts/lib/seat-registries.ts), since twenty seats
# one at a time is a two-hour release.
#
# twins (ADR 0107): client seat -> its release twin. A client seat with a twin
# takes a release only after its twin's OWN rollout of that release is done
# (operator/bin/lib/fleet/tick.py twin_deferrals, waves.py for a laptop run);
# a seat done on a newer release does not count, and a twin in no ring keeps
# its client from every release. This is the gate the 2026-10-30 releases
# 9bd7caa3 and f835d1d9 lacked: both reached ashton-price with no smd-staging
# rollout row.
#
# Holds are NOT authored here. \`fleet hold <slug> --reason "..." --until "..."\` writes D1
# fleet_holds and takes effect at once, without a PR (a held seat is skipped
# and recorded as skipped_held).
#
# Every seat authors its ring, so none is in a ring by omission. As a backstop,
# operator/bin/lib/fleet/rings.py still puts a seat named in no ring in the LAST
# ring: a new seat is never in an early ring by accident. A seat authored with
# \`fly_app: null\` (no app yet) is in NO ring, here or in rings.py: there is
# nothing to release to until it is provisioned.
#
# bake_minutes (ADR 0096): the next ring takes a release only after every seat
# of this ring has been done on it this long with no open selftest_failing or
# image_drift alarm. The longest seat.yaml \`bake_minutes\` in the ring, else the
# default. The last ring has no next ring, so it carries none.
# tests: operator/bin/tests/test_fleet_parts.py
`

/** The bake when no seat in a ring authors one; rings.py's DEFAULT_BAKE_MINUTES. */
export const DEFAULT_BAKE_MINUTES = 10

/**
 * How many seats of a CLIENT ring deploy at once. Ring 0 is the release twins and
 * the last ring is SMD's own seats, one at a time; every ring between them is a
 * client ring. A client ring rolls a canary first (its first seat, alone); once
 * that seat is done, every other seat rolls at once, up to this many
 * (operator/bin/lib/fleet/tick.py). Designed for 10 to 20 paying seats: serial,
 * twenty seats at four to ten minutes each is a two-hour release; canary then
 * the rest is about two seat restarts after the twin, whatever the count.
 * The twin's self-test has already passed the image, each seat still judges
 * itself and rolls itself back, and a failure halts the release, so a defect
 * that only a client seat shows reaches the canary alone.
 */
export const CLIENT_RING_PARALLEL = 20

/** Seats in ring order, ordered within a ring by the day each was authored, then slug. */
function ringsOf(seats: Seat[]): Array<{ ring: number; seats: string[]; bake: number }> {
  const numbers = [...new Set(seats.map((s) => s.ring))].sort((a, b) => a - b)
  return numbers.map((ring) => {
    const members = seats.filter((s) => s.ring === ring)
    const authored = members
      .map((s) => s.bakeMinutes)
      .filter((m): m is number => typeof m === 'number')
    return {
      ring,
      seats: members
        .sort((a, b) => a.authored.localeCompare(b.authored) || a.slug.localeCompare(b.slug))
        .map((s) => s.slug),
      bake: authored.length ? Math.max(...authored) : DEFAULT_BAKE_MINUTES,
    }
  })
}

export function renderRingsYaml(seats: Seat[]): string {
  // A seat authored with `fly_app: null` has no app to release to, so it is in
  // no ring (rings.py skips it too, so its backstop never adds it back).
  const rings = ringsOf(seats.filter((s) => s.flyApp !== null))
  const lines = ['rings:']
  rings.forEach((r, i) => {
    lines.push(`  - ring: ${r.ring}`, `    seats: [${r.seats.join(', ')}]`)
    // rings.py forces the last ring to one at a time regardless; stated here so
    // the file says what the tool does. Rings between the twins and the last one
    // are client rings and roll in waves (CLIENT_RING_PARALLEL).
    if (i === rings.length - 1) lines.push('    max_parallel: 1')
    else {
      lines.push(`    bake_minutes: ${r.bake}`)
      if (i > 0) lines.push(`    max_parallel: ${CLIENT_RING_PARALLEL}`)
    }
  })
  lines.push(...renderTwins(seats))
  return RINGS_HEADER + lines.join('\n') + '\n'
}

export function renderTwins(seats: Seat[]): string[] {
  const twins = [...twinsByClient(seats)].sort((a, b) => a[0].localeCompare(b[0]))
  if (!twins.length) return []
  return ['twins:', ...twins.map(([client, twin]) => `  ${client}: ${twin}`)]
}

const IDENT_RE = /^[A-Za-z_$][A-Za-z0-9_$]*$/
const key = (k: string) => (IDENT_RE.test(k) ? k : `'${k}'`)

export function renderFlyAppRegistry(seats: Seat[]): string {
  const apps = seats.filter((s) => s.flyApp !== null)
  const none = seats.filter((s) => s.flyApp === null)
  return `/**
 * GENERATED from operator/customers/<slug>/seat.yaml (\`fly_app:\`) by
 * scripts/gen-seat-registries.ts. Do not edit. ${REGEN};
 * tests/seat-inventory.test.ts fails while this file is stale.
 *
 * Data only. The fail-closed resolution and its rationale (ADR 0036, ss#2283)
 * live in fly-app-registry.ts, which is the only module that should import this.
 */

/** Seat slug -> its Fly app, as authored in each seat's seat.yaml. */
export const CUSTOMER_FLY_APPS: Readonly<Record<string, string>> = Object.freeze({
${apps.map((s) => `  ${key(s.slug)}: '${s.flyApp}',`).join('\n')}
})

/** Seats authored with \`fly_app: null\`, each with its unprovisioned_reason. */
export const UNPROVISIONED_CUSTOMERS: Readonly<Record<string, string>> = Object.freeze({
${none.map((s) => `  ${key(s.slug)}: ${JSON.stringify(s.unprovisionedReason)},`).join('\n')}
})
`
}

export function renderSeatClients(seats: Seat[]): string {
  const rolled = seats.filter((s) => s.client !== s.slug)
  return `// GENERATED from operator/customers/<slug>/seat.yaml (\`client:\`) by
// scripts/gen-seat-registries.ts. Do not edit. ${REGEN};
// tests/seat-inventory.test.ts fails while this file is stale.
// Read through scripts/lib/seat-clients.mjs, never directly.

/** [seat, client] for every seat that is NOT its own client. */
export const INVENTORY_SEAT_CLIENTS = Object.freeze([
${rolled.map((s) => `  ['${s.slug}', '${s.client}'],`).join('\n')}
])
`
}

const PURPOSE_HEADER = (
  comment: string
) => `${comment} GENERATED from operator/customers/<slug>/seat.yaml (\`purpose:\`, \`twin_of:\`) by
${comment} scripts/gen-seat-registries.ts. Do not edit. ${REGEN};
${comment} tests/seat-inventory.test.ts fails while this file is stale.`

/** Every seat's purpose entry: what it is for, its twin's client, and whether it has a Fly app. */
function purposeRows(seats: Seat[]): Array<[string, Seat]> {
  return [...seats].sort((a, b) => a.slug.localeCompare(b.slug)).map((s) => [s.slug, s])
}

export function renderSeatPurposesTs(seats: Seat[]): string {
  return `/**
${PURPOSE_HEADER(' *')}
 *
 * Data only: what every seat is for (ADR 0107). Read through this module, never
 * by slug: a client seat is \`purpose === 'client'\`, a release twin names its
 * client in \`twinOf\`, \`provisioned\` is false for a seat with no Fly app, and
 * \`paused\` says why a seat is deliberately stopped (null while it runs).
 */

export type SeatPurpose = 'client' | 'release-twin' | 'demo' | 'internal'

export interface SeatPurposeEntry {
  purpose: SeatPurpose
  twinOf: string | null
  provisioned: boolean
  /** Why the seat is deliberately stopped; monitors skip it by name. Null while it runs. */
  paused: string | null
}

/** Seat slug -> what it is for. */
export const SEAT_PURPOSES: Readonly<Record<string, SeatPurposeEntry>> = Object.freeze({
${purposeRows(seats)
  .map(
    ([slug, s]) =>
      `  ${key(slug)}: { purpose: '${s.purpose}', twinOf: ${s.twinOf ? `'${s.twinOf}'` : 'null'}, provisioned: ${s.flyApp !== null}, paused: ${JSON.stringify(s.paused ?? null)} },`
  )
  .join('\n')}
})
`
}

export function renderSeatPurposesMjs(seats: Seat[]): string {
  return `${PURPOSE_HEADER('//')}
// Data only, for the hooks and scripts that cannot import TypeScript
// (.claude/hooks/plan-premise-gate.mjs). TypeScript reads
// src/lib/operator/seat-purposes.generated.ts; Python reads operator/fleet/seats.yaml.

/** [seat, purpose, twinOf or null] for every seat (ADR 0107). */
export const INVENTORY_SEAT_PURPOSES = Object.freeze([
${purposeRows(seats)
  .map(([slug, s]) => `  ['${slug}', '${s.purpose}', ${s.twinOf ? `'${s.twinOf}'` : 'null'}],`)
  .join('\n')}
])
`
}

export function renderSeatsYaml(seats: Seat[]): string {
  const lines = [
    PURPOSE_HEADER('#'),
    '#',
    '# What every seat is for (ADR 0107), for the Python tooling: the boot harness',
    '# (its fixture source), reprovision-staging.sh (which seat it may provision',
    '# and whose secrets it isolates), and work-health (per-purpose overrides). Read',
    '# through operator/bin/lib/seat_purpose.py. `paused` names a seat stopped on',
    '# purpose; the monitors read it through operator/bin/lib/seat_dirs.py.',
    'seats:',
  ]
  for (const [slug, s] of purposeRows(seats)) {
    lines.push(`  ${slug}:`, `    purpose: ${s.purpose}`)
    if (s.twinOf) lines.push(`    twin_of: ${s.twinOf}`)
    lines.push(`    provisioned: ${s.flyApp !== null}`)
    if (s.paused) lines.push(`    paused: ${JSON.stringify(s.paused)}`)
  }
  return lines.join('\n') + '\n'
}

export const GENERATED_PATHS = {
  flyApps: 'src/lib/operator/fly-app-registry.generated.ts',
  rings: 'operator/fleet/rings.yaml',
  seatPurposes: 'src/lib/operator/seat-purposes.generated.ts',
  seatPurposesMjs: 'scripts/lib/seat-purposes.generated.mjs',
  seats: 'operator/fleet/seats.yaml',
  seatClients: 'scripts/lib/seat-clients.generated.mjs',
} as const

async function pretty(repoRoot: string, path: string, text: string): Promise<string> {
  const abs = resolve(repoRoot, path)
  const options = (await resolveConfig(abs)) ?? {}
  return format(text, { ...options, filepath: abs })
}

/** Every derived file, formatted, in a stable order. */
export async function renderSeatRegistries(
  repoRoot: string,
  seats: Seat[]
): Promise<GeneratedFile[]> {
  const raw: GeneratedFile[] = [
    { path: GENERATED_PATHS.flyApps, text: renderFlyAppRegistry(seats) },
    { path: GENERATED_PATHS.rings, text: renderRingsYaml(seats) },
    { path: GENERATED_PATHS.seatPurposes, text: renderSeatPurposesTs(seats) },
    { path: GENERATED_PATHS.seatPurposesMjs, text: renderSeatPurposesMjs(seats) },
    { path: GENERATED_PATHS.seats, text: renderSeatsYaml(seats) },
    { path: GENERATED_PATHS.seatClients, text: renderSeatClients(seats) },
  ]
  return Promise.all(
    raw.map(async (f) => ({ path: f.path, text: await pretty(repoRoot, f.path, f.text) }))
  )
}
