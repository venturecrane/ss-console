/**
 * kinds.ts -- the kinds table: for each seat and kind of work, how real
 * requests ended over a window. Run it through `.claude/bin/kinds`.
 *
 *   .claude/bin/kinds [--since 30d|48h] [--all] [--json]
 *
 * WHY. No place listed the kinds of work with their demand and outcome side by
 * side, so "how often does a request reach the client the first time" was
 * answered by a one-off analysis script each time it was asked (2026-12-01). This reads
 * the same rows that analysis read, the same way, from the same ledger.
 *
 * SOURCES, all read-only, numbers and keys only (ADR 0052 s5):
 *   - kinds of work: operator/contracts/work-kinds.yaml (`scheduled`, `request_card`,
 *     `skill`)
 *   - seats: operator/customers/<slug>/seat.yaml `purpose:` through the seat
 *     inventory; a seat's enabled kinds of work from the `- name: <skill>`
 *     lines of its customer.yaml
 *   - outcomes: D1 operator_request_cards (migration 0122 onward). Every card
 *     of one request shares the first 64 characters of its card_key (the
 *     request hash, shared/request_cards.py card_key). A task ending's key ends
 *     `:job_done:<state>-<attempt>` (job_done_key); a key from before that
 *     form has no attempt and is read as attempt 1.
 *   - failure codes: D1 operator_shortfalls, a `<kind>_job...` tool's code.
 *
 * WHAT A ROW COUNTS (per request that queued or ended a task of the kind):
 *   first     exactly one ending, delivered, at attempt 1
 *   after     delivered, after an earlier ending or at a later attempt
 *   failed    the last ending failed
 *   open      the last ending is held, or no ending has been carded yet
 *
 * REQUEST KINDS (2026-12-01). A task ending may carry the request kind its seat
 * named (`document-drafter.discovery_response`), stored in task_kind. Under a
 * kind of work with at least one such ending, one indented line per request
 * kind counts the same outcomes, by the request kind on each request's LATEST
 * ending there, plus "kind not recorded" for the rest. `first` is still judged
 * per request and kind of work, never per task: a retry is often a new task,
 * and counting per task would turn "after" into "first". `proof` counts
 * requests that also raised a lane_unproven card for the same key. Until a seat
 * sends a request kind, the table is exactly what it was.
 *
 * Exit codes: 0 read (including an empty window), 1 bad arguments, a config
 * that does not parse, or a database that did not answer. An unreachable
 * database prints `kinds: unreachable: ...` and never an empty table.
 *
 * Env: SS_REQUESTS_D1_CMD, SS_REQUESTS_DB as for .claude/bin/requests.
 */

import { readFileSync, existsSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { parse as parseYaml } from 'yaml'
import { z } from 'zod'
import { loadSeatInventory } from './lib/seat-inventory.ts'
import { parseSince, TASK_ENDING_KINDS, UNPROVEN_KINDS } from './request-cards.ts'
import { wranglerD1 } from './lib/wrangler-d1.ts'

const ROOT = resolve(import.meta.dirname, '..')
const D1_TIMEOUT_MS = 30_000
const ROW_LIMIT = 20_000
const DAY_MS = 86_400_000

// ---------------------------------------------------------------------------
// Inputs, parsed
// ---------------------------------------------------------------------------

const WorkKindDecl = z.object({
  skill: z.string(),
  scheduled: z.boolean().optional(),
  request_card: z.boolean().optional(),
})
const WorkKindsFile = z.object({ work_kinds: z.record(z.string(), WorkKindDecl) })

export interface WorkKind {
  key: string
  skill: string
  scheduled: boolean
  requestCard: boolean
}

export function parseWorkKinds(text: string): WorkKind[] {
  const file = WorkKindsFile.parse(parseYaml(text))
  return Object.entries(file.work_kinds).map(([key, d]) => ({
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
  work_kind: nullableText,
  task_state: nullableText,
  task_kind: nullableText,
  tasks_queued: nullableText,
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
  enabledWorkKinds: string[]
}

/** The kinds of work a seat's customer.yaml enables: a `- name: <skill>` line naming a kind's skill. */
export function enabledWorkKindsOf(customerYaml: string, workKinds: readonly WorkKind[]): string[] {
  const named = new Set(
    [...customerYaml.matchAll(/^\s*-\s*name:\s*([a-z0-9-]+)/gm)].map((m) => m[1])
  )
  return workKinds.filter((w) => named.has(w.skill)).map((w) => w.key)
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
  /** tasks_queued was '' on the reply and no task ended: answered in the turn. */
  answeredNoTask: boolean
  outcomes: Map<string, Outcome>
  /** Per kind of work: the request kind on the latest ending, null when it carries none or there is none. */
  kinds: Map<string, string | null>
  /** Kinds of work where at least one ending of this request carries a request kind. */
  kindSeen: Set<string>
  /** lane_unproven task_kind values this request raised. */
  unproven: string[]
}

/** The attempt a job_done key carries; a key from before job_done_key reads as 1. */
export function attemptOf(cardKey: string): number {
  const m = /:(?:job|task)_done:[a-z]+-(\d+)$/.exec(cardKey)
  return m ? Number(m[1]) : 1
}

/**
 * One request's outcome in one kind of work, from its task endings there.
 * LIMIT: two tasks of one kind from one request share a request hash, so two
 * endings with the same state and attempt are ONE card and count as one task.
 */
export function outcomeOf(endings: readonly Card[]): Outcome {
  if (endings.length === 0) return 'open'
  const last = latestEnding(endings)
  if (!last || last.task_state === 'held') return 'open'
  if (last.task_state === 'failed') return 'failed'
  if (last.task_state !== 'delivered') return 'open'
  return endings.length === 1 && attemptOf(last.card_key) === 1 ? 'first' : 'after'
}

function latestEnding(endings: readonly Card[]): Card | undefined {
  return [...endings].sort((a, b) => a.event_at.localeCompare(b.event_at)).at(-1)
}

// A request handed to the firm's workspace (migration 0155) is a request too: its
// `handed` card names the request's kind of work, and its `handed_done` card is that
// kind's ending, as a job_done card is for a task the seat ran.
const REQUEST_KINDS = new Set([
  'replied',
  'no_reply',
  ...UNPROVEN_KINDS,
  'handed',
  'handed_waiting',
])
const ENDING_KINDS = new Set([...TASK_ENDING_KINDS, 'handed_done'])

/** The kinds of work a request touched: queued on its first reply, ended, or named when it was handed. */
function workKindsOf(queued: string | null | undefined, ends: Card[], cards: Card[]): Set<string> {
  const workKinds = new Set<string>()
  for (const w of (queued ?? '').split(',')) if (w.trim()) workKinds.add(w.trim())
  for (const e of ends) if (e.work_kind) workKinds.add(e.work_kind)
  for (const c of cards) if (c.kind === 'handed' && c.work_kind) workKinds.add(c.work_kind)
  return workKinds
}

function toRequest(slug: string, id: string, cards: Card[]): Request | null {
  if (!cards.some((c) => REQUEST_KINDS.has(c.kind))) return null
  const replies = cards
    .filter((c) => c.kind === 'replied')
    .sort((a, b) => a.event_at.localeCompare(b.event_at))
  const ends = cards.filter((c) => ENDING_KINDS.has(c.kind) && c.task_state)
  const queued = replies[0]?.tasks_queued
  const workKinds = workKindsOf(queued, ends, cards)
  const outcomes = new Map<string, Outcome>()
  const kinds = new Map<string, string | null>()
  const kindSeen = new Set<string>()
  for (const workKind of workKinds) {
    const mine = ends.filter((e) => e.work_kind === workKind)
    outcomes.set(workKind, outcomeOf(mine))
    kinds.set(workKind, latestEnding(mine)?.task_kind ?? null)
    if (mine.some((e) => e.task_kind)) kindSeen.add(workKind)
  }
  return {
    slug,
    id,
    replied: replies.length > 0,
    couldNot: replies.some((r) => !!r.could_not),
    answeredNoTask: replies.length > 0 && queued === '' && workKinds.size === 0,
    outcomes,
    kinds,
    kindSeen,
    unproven: cards
      .filter((c) => UNPROVEN_KINDS.includes(c.kind) && c.task_kind)
      .map((c) => c.task_kind ?? ''),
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

export interface Counts {
  tasks: number
  first: number
  after: number
  failed: number
  open: number
}

/** One request kind under a kind of work; `kind` null is "kind not recorded". */
export interface KindRow extends Counts {
  kind: string | null
  /** Requests on this line that also raised a lane_unproven card for the same key. */
  proof: number
}

export interface WorkKindRow {
  workKind: string
  scheduled: boolean
  /** false: the kind posts no card, so its runs cannot be counted here. */
  visible: boolean
  tasks: number
  first: number
  after: number
  failed: number
  open: number
  unproven: number
  unprovenGotTask: number
  topFailure: { code: string; n: number } | null
  /** Per request kind; empty until an ending of this kind of work carries one. */
  kinds: KindRow[]
}

export interface SeatReport {
  slug: string
  purpose: string
  requests: number
  answeredNoTask: number
  couldNot: number
  /** New-kind asks whose request kind maps to no kind of work. */
  unprovenNoWorkKind: number
  workKinds: WorkKindRow[]
}

/** task_kind is `<skill>[.<kind>]`; the kind of work is the one whose skill it names. */
export function workKindOfKey(taskKind: string, workKinds: readonly WorkKind[]): string | null {
  const skill = taskKind.split('.')[0]
  return workKinds.find((w) => w.skill === skill)?.key ?? null
}

/** The kind of work a shortfall's tool belongs to: `<kind>_job`, `<kind>_job_status`, `<kind>_task_status`, ... */
export function workKindOfTool(tool: string, workKinds: readonly WorkKind[]): string | null {
  const key = /^(.+?)_(?:job|task)(?:_|$)/.exec(tool)?.[1]
  return workKinds.find((w) => w.key === key)?.key ?? null
}

function topFailure(
  shortfalls: readonly Shortfall[],
  slug: string,
  workKind: string,
  workKinds: WorkKind[]
) {
  const counts = new Map<string, number>()
  for (const s of shortfalls) {
    if (s.customer_slug !== slug || workKindOfTool(s.tool, workKinds) !== workKind) continue
    counts.set(s.code, (counts.get(s.code) ?? 0) + s.n)
  }
  const best = [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0]
  return best ? { code: best[0], n: best[1] } : null
}

function counts(outcomes: readonly Outcome[]): Counts {
  const n = (o: Outcome) => outcomes.filter((x) => x === o).length
  return {
    tasks: outcomes.length,
    first: n('first'),
    after: n('after'),
    failed: n('failed'),
    open: n('open'),
  }
}

/** The request-kind lines of one kind of work, most tasks first, "kind not recorded" last. */
export function kindRows(workKind: string, reqs: readonly Request[]): KindRow[] {
  const mine = reqs.filter((r) => r.outcomes.has(workKind))
  if (!mine.some((r) => r.kindSeen.has(workKind))) return []
  const byKind = new Map<string | null, Request[]>()
  for (const r of mine) {
    const k = r.kinds.get(workKind) ?? null
    byKind.set(k, [...(byKind.get(k) ?? []), r])
  }
  const rows = [...byKind].map(([kind, rs]) => ({
    kind,
    ...counts(rs.map((r) => r.outcomes.get(workKind) ?? 'open')),
    proof: kind === null ? 0 : rs.filter((r) => r.unproven.includes(kind)).length,
  }))
  return rows.sort(
    (a, b) =>
      Number(a.kind === null) - Number(b.kind === null) ||
      b.tasks - a.tasks ||
      (a.kind ?? '').localeCompare(b.kind ?? '')
  )
}

function workKindRow(
  workKind: WorkKind,
  slug: string,
  reqs: Request[],
  shortfalls: Shortfall[],
  all: WorkKind[]
): WorkKindRow {
  const mine = reqs.flatMap((r) => {
    const o = r.outcomes.get(workKind.key)
    return o ? [o] : []
  })
  const unproven = reqs.filter((r) =>
    r.unproven.some((k) => workKindOfKey(k, all) === workKind.key)
  )
  return {
    workKind: workKind.key,
    scheduled: workKind.scheduled,
    visible: workKind.requestCard,
    ...counts(mine),
    unproven: unproven.length,
    unprovenGotTask: unproven.filter((r) => r.outcomes.has(workKind.key)).length,
    topFailure: topFailure(shortfalls, slug, workKind.key, all),
    kinds: kindRows(workKind.key, reqs),
  }
}

export function seatReport(
  seat: SeatInfo,
  requests: readonly Request[],
  shortfalls: Shortfall[],
  workKinds: WorkKind[]
): SeatReport {
  const reqs = requests.filter((r) => r.slug === seat.slug)
  const used = new Set(reqs.flatMap((r) => [...r.outcomes.keys()]))
  for (const r of reqs) for (const k of r.unproven) used.add(workKindOfKey(k, workKinds) ?? '')
  const shown = workKinds.filter((w) => used.has(w.key) || seat.enabledWorkKinds.includes(w.key))
  return {
    slug: seat.slug,
    purpose: seat.purpose,
    requests: reqs.length,
    answeredNoTask: reqs.filter((r) => r.answeredNoTask).length,
    couldNot: reqs.filter((r) => r.couldNot).length,
    unprovenNoWorkKind: reqs.flatMap((r) => r.unproven).filter((k) => !workKindOfKey(k, workKinds))
      .length,
    workKinds: shown.map((w) => workKindRow(w, seat.slug, reqs, shortfalls, workKinds)),
  }
}

export const HONESTY = [
  'Delivered first time is an upper bound: a hand fix during a run is not recorded.',
  'Who stepped in (the workspace, or a person by hand) is not recorded outside chronology.',
  'Two tasks of one kind from one request share a card key and count as one task.',
  "A request handed to the firm's workspace (chronology, demand, drafting) posts no task ending here:",
  'it shows as answered with no task. Its ending is on its handed row on the seat.',
]

const COLS = 'kind of work tasks  first  after  failed  open  new kind     top failure'

function countCols(c: Counts): string {
  return (
    `${String(c.tasks).padStart(6)}${String(c.first).padStart(7)}` +
    `${String(c.after).padStart(7)}${String(c.failed).padStart(8)}${String(c.open).padStart(6)}`
  )
}

/** Request-kind lines shown per kind of work; the rest are summed into one "N more kinds" line. */
export const KIND_LINES = 8
const KIND_NAME_MAX = 46

function kindLines(r: WorkKindRow): string[] {
  if (r.kinds.length === 0) return []
  const named = r.kinds.filter((k) => k.kind !== null)
  const shown = named.slice(0, KIND_LINES)
  const rest = named.slice(KIND_LINES)
  const none = r.kinds.find((k) => k.kind === null)
  const width = Math.min(KIND_NAME_MAX, Math.max(17, ...shown.map((k) => (k.kind ?? '').length)))
  const line = (name: string, c: Counts, tail: string) =>
    `    ${name.slice(0, width).padEnd(width)}${countCols(c)}${tail}`
  const out = shown.map((k) => line(k.kind ?? '', k, k.proof ? `  proof ${k.proof}` : ''))
  if (rest.length) {
    out.push(`    ${rest.length} more kinds (${rest.reduce((n, k) => n + k.tasks, 0)} tasks)`)
  }
  if (none) out.push(line('kind not recorded', none, ''))
  return out
}

function workKindLine(r: WorkKindRow): string {
  const name = `${r.workKind}${r.scheduled && r.visible ? '*' : ''}`.padEnd(12)
  if (!r.visible || (r.scheduled && r.tasks === 0 && r.unproven === 0)) {
    return `  ${name}  not visible: scheduled runs post no card`
  }
  const nk = r.unproven ? `${r.unproven} (${r.unprovenGotTask} task)` : '-'
  const top = r.topFailure ? `${r.topFailure.code} x${r.topFailure.n}`.slice(0, 26) : '-'
  return `  ${name}${countCols(r)}  ${nk.padEnd(11)}  ${top}`
}

export function renderTable(reports: readonly SeatReport[], sinceLabel: string): string {
  const out = [`Kinds of work since ${sinceLabel}: requests per seat, and how each ended.`]
  for (const s of reports) {
    out.push(
      '',
      `${s.slug} (${s.purpose}): ${s.requests} requests, ${s.answeredNoTask} answered with no task, ` +
        `${s.couldNot} said it could not`
    )
    if (s.unprovenNoWorkKind)
      out.push(`  new kinds of ask that name no kind of work: ${s.unprovenNoWorkKind}`)
    if (s.workKinds.length === 0) {
      out.push('  no kinds of work enabled or used')
      continue
    }
    out.push(`  ${COLS}`, ...s.workKinds.flatMap((w) => [workKindLine(w), ...kindLines(w)]))
  }
  if (reports.length === 0) out.push('', 'No seats to show.')
  out.push(
    '',
    'first: one ending, delivered at attempt 1. after: delivered after a step-in or retry.',
    'open: held, or no ending carded yet. new kind: asks of an unproven kind (later got a task).',
    '* also runs on a schedule; scheduled runs post no card and are not counted.'
  )
  if (reports.some((s) => s.workKinds.some((w) => w.kinds.length > 0))) {
    out.push(
      'Indented: the request kind on its latest ending; proof: also asked as a new kind.',
      'kind not recorded: its latest ending named no kind (an older seat), or none ended yet.'
    )
  }
  out.push(...HONESTY)
  return out.join('\n')
}

// ---------------------------------------------------------------------------
// Reading and the CLI
// ---------------------------------------------------------------------------

export interface KindsArgs {
  sinceMs: number
  all: boolean
  json: boolean
}

export function parseArgs(argv: string[]): KindsArgs | { error: string } {
  const args: KindsArgs = { sinceMs: 30 * DAY_MS, all: false, json: false }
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
      `SELECT customer_slug, card_key, kind, received_at, event_at, work_kind, task_state,
              task_kind, tasks_queued, could_not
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

export function loadSeats(root: string, workKinds: WorkKind[], cardSlugs: string[]): SeatInfo[] {
  const customers = join(root, 'operator/customers')
  const seats: SeatInfo[] = loadSeatInventory(customers).map((s) => {
    const yamlPath = join(customers, s.slug, 'customer.yaml')
    const text = existsSync(yamlPath) ? readFileSync(yamlPath, 'utf8') : ''
    return {
      slug: s.slug,
      purpose: s.purpose,
      enabledWorkKinds: enabledWorkKindsOf(text, workKinds),
    }
  })
  const known = new Set(seats.map((s) => s.slug))
  for (const slug of new Set(cardSlugs)) {
    if (!known.has(slug)) seats.push({ slug, purpose: 'retired', enabledWorkKinds: [] })
  }
  return seats.sort((a, b) => a.slug.localeCompare(b.slug))
}

export function build(
  rows: Rows,
  seats: SeatInfo[],
  workKinds: WorkKind[],
  all: boolean
): SeatReport[] {
  const requests = toRequests(rows.cards)
  return seats
    .filter((s) => all || s.purpose === 'client')
    .map((s) => seatReport(s, requests, rows.shortfalls, workKinds))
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
    console.error(`kinds: ${args.error}`)
    console.error('usage: .claude/bin/kinds [--since 30d|48h] [--all] [--json]')
    return 1
  }
  const sinceIso = new Date(nowMs - args.sinceMs).toISOString()
  let rows: Rows
  try {
    rows = await deps.read(sinceIso)
  } catch (err) {
    const why = String(err instanceof Error ? err.message : err).split('\n')[0]
    console.error(`kinds: unreachable: ${why}`)
    return 1
  }
  let reports: SeatReport[]
  try {
    const workKinds = parseWorkKinds(
      readFileSync(join(deps.root, 'operator/contracts/work-kinds.yaml'), 'utf8')
    )
    const seats = loadSeats(
      deps.root,
      workKinds,
      rows.cards.map((c) => c.customer_slug)
    )
    reports = build(rows, seats, workKinds, args.all)
  } catch (err) {
    const why = String(err instanceof Error ? err.message : err).split('\n')[0]
    console.error(`kinds: cannot read the kinds of work or the seat config: ${why}`)
    return 1
  }
  if (args.json) {
    console.log(JSON.stringify({ since: sinceIso, seats: reports, notes: HONESTY }))
    return 0
  }
  console.log(renderTable(reports, `${sinceIso.slice(0, 16).replace('T', ' ')}Z`))
  return 0
}

const invokedDirectly = process.argv[1]?.endsWith('kinds.ts')
if (invokedDirectly) {
  process.exitCode = await main(process.argv.slice(2))
}
