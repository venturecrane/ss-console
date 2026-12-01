/**
 * lanes.ts -- the lane table: for each seat and job lane, how real requests
 * ended over a window. Run it through `.claude/bin/lanes`.
 *
 *   .claude/bin/lanes [--since 30d|48h] [--all] [--json]
 *
 * WHY. No place listed the lanes with their demand and outcome side by side,
 * so "how often does a request reach the client the first time" was answered
 * by a one-off analysis script each time it was asked (2026-12-01). This reads
 * the same rows that analysis read, the same way, from the same ledger.
 *
 * SOURCES, all read-only, numbers and keys only (ADR 0052 s5):
 *   - lanes: operator/contracts/job-lanes.yaml (`scheduled`, `request_card`,
 *     `skill`)
 *   - seats: operator/customers/<slug>/seat.yaml `purpose:` through the seat
 *     inventory; a seat's enabled lanes from the `- name: <skill>` lines of its
 *     customer.yaml
 *   - outcomes: D1 operator_request_cards (migration 0122 onward). Every card
 *     of one request shares the first 64 characters of its card_key (the
 *     request hash, shared/request_cards.py card_key). A job ending's key ends
 *     `:job_done:<state>-<attempt>` (job_done_key); a key from before that
 *     form has no attempt and is read as attempt 1.
 *   - failure codes: D1 operator_shortfalls, a `<lane>_job...` tool's code.
 *
 * WHAT A ROW COUNTS (per request that queued or ended a job in the lane):
 *   first     exactly one ending, delivered, at attempt 1
 *   after     delivered, after an earlier ending or at a later attempt
 *   failed    the last ending failed
 *   open      the last ending is held, or no ending has been carded yet
 *
 * Exit codes: 0 read (including an empty window), 1 bad arguments, a config
 * that does not parse, or a database that did not answer. An unreachable
 * database prints `lanes: unreachable: ...` and never an empty table.
 *
 * Env: SS_REQUESTS_D1_CMD, SS_REQUESTS_DB as for .claude/bin/requests.
 */

import { readFileSync, existsSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { parse as parseYaml } from 'yaml'
import { z } from 'zod'
import { loadSeatInventory } from './lib/seat-inventory.ts'
import { parseSince } from './request-cards.ts'
import { wranglerD1 } from './lib/wrangler-d1.ts'

const ROOT = resolve(import.meta.dirname, '..')
const D1_TIMEOUT_MS = 30_000
const ROW_LIMIT = 20_000
const DAY_MS = 86_400_000

// ---------------------------------------------------------------------------
// Inputs, parsed
// ---------------------------------------------------------------------------

const LaneDecl = z.object({
  skill: z.string(),
  scheduled: z.boolean().optional(),
  request_card: z.boolean().optional(),
})
const LanesFile = z.object({ lanes: z.record(z.string(), LaneDecl) })

export interface Lane {
  key: string
  skill: string
  scheduled: boolean
  requestCard: boolean
}

export function parseLanes(text: string): Lane[] {
  const file = LanesFile.parse(parseYaml(text))
  return Object.entries(file.lanes).map(([key, d]) => ({
    key,
    skill: d.skill,
    scheduled: d.scheduled === true,
    requestCard: d.request_card === true,
  }))
}

const nullableText = z.string().nullable().optional()
const CardSchema = z.object({
  customer_slug: z.string(),
  card_key: z.string(),
  kind: z.string(),
  received_at: z.string(),
  event_at: z.string(),
  job_lane: nullableText,
  job_state: nullableText,
  lane_key: nullableText,
  jobs_queued: nullableText,
  could_not: nullableText,
})
export type Card = z.infer<typeof CardSchema>

const ShortfallSchema = z.object({
  customer_slug: z.string(),
  tool: z.string(),
  code: z.string(),
  n: z.coerce.number(),
})
export type Shortfall = z.infer<typeof ShortfallSchema>

export interface SeatInfo {
  slug: string
  purpose: string
  enabledLanes: string[]
}

/** The lanes a seat's customer.yaml enables: a `- name: <skill>` line naming a lane's skill. */
export function enabledLanesOf(customerYaml: string, lanes: readonly Lane[]): string[] {
  const named = new Set(
    [...customerYaml.matchAll(/^\s*-\s*name:\s*([a-z0-9-]+)/gm)].map((m) => m[1])
  )
  return lanes.filter((l) => named.has(l.skill)).map((l) => l.key)
}

// ---------------------------------------------------------------------------
// Requests and their outcomes
// ---------------------------------------------------------------------------

export type Outcome = 'first' | 'after' | 'failed' | 'open'

export interface Request {
  slug: string
  id: string
  replied: boolean
  couldNot: boolean
  /** jobs_queued was '' on the reply and no job ended: answered in the turn. */
  answeredNoJob: boolean
  outcomes: Map<string, Outcome>
  /** lane_unproven lane_key values this request raised. */
  unproven: string[]
}

/** The attempt a job_done key carries; a key from before job_done_key reads as 1. */
export function attemptOf(cardKey: string): number {
  const m = /:job_done:[a-z]+-(\d+)$/.exec(cardKey)
  return m ? Number(m[1]) : 1
}

/**
 * One request's outcome in one lane, from its job endings in that lane.
 * LIMIT: two jobs of one lane from one request share a request hash, so two
 * endings with the same state and attempt are ONE card and count as one job.
 */
export function outcomeOf(endings: readonly Card[]): Outcome {
  if (endings.length === 0) return 'open'
  const last = [...endings].sort((a, b) => a.event_at.localeCompare(b.event_at)).at(-1)
  if (!last || last.job_state === 'held') return 'open'
  if (last.job_state === 'failed') return 'failed'
  if (last.job_state !== 'delivered') return 'open'
  return endings.length === 1 && attemptOf(last.card_key) === 1 ? 'first' : 'after'
}

const REQUEST_KINDS = new Set(['replied', 'no_reply', 'lane_unproven'])

function toRequest(slug: string, id: string, cards: Card[]): Request | null {
  if (!cards.some((c) => REQUEST_KINDS.has(c.kind))) return null
  const replies = cards
    .filter((c) => c.kind === 'replied')
    .sort((a, b) => a.event_at.localeCompare(b.event_at))
  const ends = cards.filter((c) => c.kind === 'job_done')
  const lanes = new Set<string>()
  const queued = replies[0]?.jobs_queued
  for (const l of (queued ?? '').split(',')) if (l.trim()) lanes.add(l.trim())
  for (const e of ends) if (e.job_lane) lanes.add(e.job_lane)
  const outcomes = new Map<string, Outcome>()
  for (const lane of lanes) outcomes.set(lane, outcomeOf(ends.filter((e) => e.job_lane === lane)))
  return {
    slug,
    id,
    replied: replies.length > 0,
    couldNot: replies.some((r) => !!r.could_not),
    answeredNoJob: replies.length > 0 && queued === '' && lanes.size === 0,
    outcomes,
    unproven: cards
      .filter((c) => c.kind === 'lane_unproven' && c.lane_key)
      .map((c) => c.lane_key ?? ''),
  }
}

/** Group cards into requests: every card of one request shares the key's first 64 chars. */
export function toRequests(cards: readonly Card[]): Request[] {
  const groups = new Map<string, Card[]>()
  for (const c of cards) {
    const k = `${c.customer_slug}\u0000${c.card_key.slice(0, 64)}`
    groups.set(k, [...(groups.get(k) ?? []), c])
  }
  const out: Request[] = []
  for (const [k, group] of groups) {
    const [slug, id] = k.split('\u0000')
    const req = toRequest(slug, id, group)
    if (req) out.push(req)
  }
  return out
}

// ---------------------------------------------------------------------------
// The table
// ---------------------------------------------------------------------------

export interface LaneRow {
  lane: string
  scheduled: boolean
  /** false: the lane posts no card, so its runs cannot be counted here. */
  visible: boolean
  jobs: number
  first: number
  after: number
  failed: number
  open: number
  unproven: number
  unprovenGotJob: number
  topFailure: { code: string; n: number } | null
}

export interface SeatReport {
  slug: string
  purpose: string
  requests: number
  answeredNoJob: number
  couldNot: number
  /** New-kind asks whose kind maps to no lane. */
  unprovenNoLane: number
  lanes: LaneRow[]
}

/** lane_key is `<skill>[.<kind>]`; the lane is the one whose skill it names. */
export function laneOfKey(laneKey: string, lanes: readonly Lane[]): string | null {
  const skill = laneKey.split('.')[0]
  return lanes.find((l) => l.skill === skill)?.key ?? null
}

/** The lane a shortfall's tool belongs to: `<lane>_job`, `<lane>_job_status`, ... */
export function laneOfTool(tool: string, lanes: readonly Lane[]): string | null {
  return lanes.find((l) => tool === `${l.key}_job` || tool.startsWith(`${l.key}_job_`))?.key ?? null
}

function topFailure(shortfalls: readonly Shortfall[], slug: string, lane: string, lanes: Lane[]) {
  const counts = new Map<string, number>()
  for (const s of shortfalls) {
    if (s.customer_slug !== slug || laneOfTool(s.tool, lanes) !== lane) continue
    counts.set(s.code, (counts.get(s.code) ?? 0) + s.n)
  }
  const best = [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0]
  return best ? { code: best[0], n: best[1] } : null
}

function laneRow(
  lane: Lane,
  slug: string,
  reqs: Request[],
  shortfalls: Shortfall[],
  all: Lane[]
): LaneRow {
  const mine = reqs.flatMap((r) => {
    const o = r.outcomes.get(lane.key)
    return o ? [o] : []
  })
  const unproven = reqs.filter((r) => r.unproven.some((k) => laneOfKey(k, all) === lane.key))
  return {
    lane: lane.key,
    scheduled: lane.scheduled,
    visible: lane.requestCard,
    jobs: mine.length,
    first: mine.filter((o) => o === 'first').length,
    after: mine.filter((o) => o === 'after').length,
    failed: mine.filter((o) => o === 'failed').length,
    open: mine.filter((o) => o === 'open').length,
    unproven: unproven.length,
    unprovenGotJob: unproven.filter((r) => r.outcomes.has(lane.key)).length,
    topFailure: topFailure(shortfalls, slug, lane.key, all),
  }
}

export function seatReport(
  seat: SeatInfo,
  requests: readonly Request[],
  shortfalls: Shortfall[],
  lanes: Lane[]
): SeatReport {
  const reqs = requests.filter((r) => r.slug === seat.slug)
  const used = new Set(reqs.flatMap((r) => [...r.outcomes.keys()]))
  for (const r of reqs) for (const k of r.unproven) used.add(laneOfKey(k, lanes) ?? '')
  const shown = lanes.filter((l) => used.has(l.key) || seat.enabledLanes.includes(l.key))
  return {
    slug: seat.slug,
    purpose: seat.purpose,
    requests: reqs.length,
    answeredNoJob: reqs.filter((r) => r.answeredNoJob).length,
    couldNot: reqs.filter((r) => r.couldNot).length,
    unprovenNoLane: reqs.flatMap((r) => r.unproven).filter((k) => !laneOfKey(k, lanes)).length,
    lanes: shown.map((l) => laneRow(l, seat.slug, reqs, shortfalls, lanes)),
  }
}

export const HONESTY = [
  'Delivered first time is an upper bound: a hand fix during a run is not recorded.',
  'Who stepped in (finisher, workspace or a person) is not recorded outside chronology.',
  'Two jobs of one lane from one request share a card key and count as one job.',
]

const COLS = 'lane          jobs  first  after  failed  open  new kind     top failure'

function laneLine(r: LaneRow): string {
  const name = `${r.lane}${r.scheduled && r.visible ? '*' : ''}`.padEnd(12)
  if (!r.visible || (r.scheduled && r.jobs === 0 && r.unproven === 0)) {
    return `  ${name}  not visible: scheduled runs post no card`
  }
  const nk = r.unproven ? `${r.unproven} (${r.unprovenGotJob} job)` : '-'
  const top = r.topFailure ? `${r.topFailure.code} x${r.topFailure.n}`.slice(0, 26) : '-'
  return (
    `  ${name}${String(r.jobs).padStart(6)}${String(r.first).padStart(7)}` +
    `${String(r.after).padStart(7)}${String(r.failed).padStart(8)}${String(r.open).padStart(6)}` +
    `  ${nk.padEnd(11)}  ${top}`
  )
}

export function renderTable(reports: readonly SeatReport[], sinceLabel: string): string {
  const out = [`Lanes since ${sinceLabel}: requests per seat and job lane, and how each ended.`]
  for (const s of reports) {
    out.push(
      '',
      `${s.slug} (${s.purpose}): ${s.requests} requests, ${s.answeredNoJob} answered with no job, ` +
        `${s.couldNot} said it could not`
    )
    if (s.unprovenNoLane) out.push(`  new kinds of ask that name no lane: ${s.unprovenNoLane}`)
    if (s.lanes.length === 0) {
      out.push('  no job lanes enabled or used')
      continue
    }
    out.push(`  ${COLS}`, ...s.lanes.map(laneLine))
  }
  if (reports.length === 0) out.push('', 'No seats to show.')
  out.push(
    '',
    'first: one ending, delivered at attempt 1. after: delivered after a step-in or retry.',
    'open: held, or no ending carded yet. new kind: asks of an unproven kind (later got a job).',
    '* also runs on a schedule; scheduled runs post no card and are not counted.',
    ...HONESTY
  )
  return out.join('\n')
}

// ---------------------------------------------------------------------------
// Reading and the CLI
// ---------------------------------------------------------------------------

export interface LanesArgs {
  sinceMs: number
  all: boolean
  json: boolean
}

export function parseArgs(argv: string[]): LanesArgs | { error: string } {
  const args: LanesArgs = { sinceMs: 30 * DAY_MS, all: false, json: false }
  for (let i = 0; i < argv.length; i++) {
    const flag = argv[i]
    if (flag === '--json') args.json = true
    else if (flag === '--all') args.all = true
    else if (flag === '--since') {
      const ms = parseSince(argv[++i] ?? '')
      if (ms === null) return { error: '--since takes e.g. 30d or 48h' }
      args.sinceMs = ms
    } else return { error: `unknown argument: ${flag}` }
  }
  return args
}

export interface Rows {
  cards: Card[]
  shortfalls: Shortfall[]
}

export async function readRows(sinceIso: string): Promise<Rows> {
  const db = wranglerD1({
    database: process.env.SS_REQUESTS_DB || 'ss-console-db',
    commandOverride: process.env.SS_REQUESTS_D1_CMD || null,
    timeoutMs: D1_TIMEOUT_MS,
  })
  const cards = await db
    .prepare(
      `SELECT customer_slug, card_key, kind, received_at, event_at, job_lane, job_state,
              lane_key, jobs_queued, could_not
         FROM operator_request_cards WHERE received_at >= ? LIMIT ${ROW_LIMIT}`
    )
    .bind(sinceIso)
    .all()
  const shortfalls = await db
    .prepare(
      `SELECT customer_slug, tool, code, COUNT(*) AS n FROM operator_shortfalls
        WHERE ts >= ? GROUP BY customer_slug, tool, code`
    )
    .bind(sinceIso)
    .all()
  return {
    cards: z.array(CardSchema).parse(cards.results),
    shortfalls: z.array(ShortfallSchema).parse(shortfalls.results),
  }
}

export function loadSeats(root: string, lanes: Lane[], cardSlugs: string[]): SeatInfo[] {
  const customers = join(root, 'operator/customers')
  const seats: SeatInfo[] = loadSeatInventory(customers).map((s) => {
    const yamlPath = join(customers, s.slug, 'customer.yaml')
    const text = existsSync(yamlPath) ? readFileSync(yamlPath, 'utf8') : ''
    return { slug: s.slug, purpose: s.purpose, enabledLanes: enabledLanesOf(text, lanes) }
  })
  const known = new Set(seats.map((s) => s.slug))
  for (const slug of new Set(cardSlugs)) {
    if (!known.has(slug)) seats.push({ slug, purpose: 'retired', enabledLanes: [] })
  }
  return seats.sort((a, b) => a.slug.localeCompare(b.slug))
}

export function build(rows: Rows, seats: SeatInfo[], lanes: Lane[], all: boolean): SeatReport[] {
  const requests = toRequests(rows.cards)
  return seats
    .filter((s) => all || s.purpose === 'client')
    .map((s) => seatReport(s, requests, rows.shortfalls, lanes))
}

export interface Deps {
  root: string
  read: (sinceIso: string) => Promise<Rows>
}

export async function main(
  argv: string[],
  nowMs = Date.now(),
  deps: Deps = { root: ROOT, read: readRows }
): Promise<number> {
  const args = parseArgs(argv)
  if ('error' in args) {
    console.error(`lanes: ${args.error}`)
    console.error('usage: .claude/bin/lanes [--since 30d|48h] [--all] [--json]')
    return 1
  }
  const sinceIso = new Date(nowMs - args.sinceMs).toISOString()
  let rows: Rows
  try {
    rows = await deps.read(sinceIso)
  } catch (err) {
    const why = String(err instanceof Error ? err.message : err).split('\n')[0]
    console.error(`lanes: unreachable: ${why}`)
    return 1
  }
  let reports: SeatReport[]
  try {
    const lanes = parseLanes(
      readFileSync(join(deps.root, 'operator/contracts/job-lanes.yaml'), 'utf8')
    )
    const seats = loadSeats(
      deps.root,
      lanes,
      rows.cards.map((c) => c.customer_slug)
    )
    reports = build(rows, seats, lanes, args.all)
  } catch (err) {
    const why = String(err instanceof Error ? err.message : err).split('\n')[0]
    console.error(`lanes: cannot read the lane or seat config: ${why}`)
    return 1
  }
  if (args.json) {
    console.log(JSON.stringify({ since: sinceIso, seats: reports, notes: HONESTY }))
    return 0
  }
  console.log(renderTable(reports, `${sinceIso.slice(0, 16).replace('T', ' ')}Z`))
  return 0
}

const invokedDirectly = process.argv[1]?.endsWith('lanes.ts')
if (invokedDirectly) {
  process.exitCode = await main(process.argv.slice(2))
}
