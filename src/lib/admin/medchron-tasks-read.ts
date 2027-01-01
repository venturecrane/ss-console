/**
 * Chronology tasks, read live from a seat (routine 11, ss#2614).
 *
 * The seat's broker owns a small ledger of every chronology task the Operator
 * (or root on the box) submitted: its state, the documents it read, the pages,
 * the cents, the folder it delivered into. This module is the read + shape
 * guard + monthly roll-up behind the admin page.
 *
 * Two ledgers, kept apart on purpose (the same discipline as the cost page):
 * the cents here are the RUNNER'S OWN ledger, priced from the pricing table
 * on the seat; the nightly cost plane books the same tokens to the customer's
 * workspace from the vendor's usage report. They agree within the pricing
 * table's tolerance and are never presented as one number.
 *
 * Fail-closed parsing: a row without an id and a state is dropped, and every
 * count is zeroed rather than coerced. An unreachable seat is `unreachable`,
 * never a stale table.
 */

import type { D1Database } from '@cloudflare/workers-types'

import { type CycleWindow, cycleWindow, resolveAnchor, resolveEffectiveFrom } from './cycle-window'

import {
  readMachineRuntime,
  type MachineRuntimeTransport,
  type RuntimeReadAudit,
  type RuntimeReadActor,
} from '../operator/runtime-read'
import { withKnownCreditNames } from '../operator/request-card-wire-names'

export type ChronologyTaskState = 'submitted' | 'running' | 'held' | 'delivered' | 'failed'

export interface ChronologyTaskRow {
  id: string
  createdAt: string
  updatedAt: string
  state: ChronologyTaskState
  matterNumber: string
  documents: number
  pages: number
  cents: number
  reason: string | null
  folderId: string | null
  /** The seat's work key (matter + units + incident + injuries + selection).
   * Two rows with one digest are two launches of one chronology. Null on
   * rows written before the seat carried the column, or on an overlay that
   * does not yet project it; either way that row is its own group. */
  workDigest: string | null
  /** The delivered task an SMD redo rebuilds (2026-12-02), null for any other
   * row. A redo's pages are never the firm's: they count 0 toward the cycle's
   * use, as in the seat's `_DEBITS_SQL`; its cents still count. */
  redoOf: string | null
  /** Whether this delivery was recorded to debit its pages at any cents (2026-12-07, the seat's
   * `pages_debit`). False on every row recorded before, and on a seat or overlay that does not yet carry
   * it: those count by their cents, exactly as they did. */
  pagesDebit: boolean
}

export interface ChronologyMonthTotals {
  /** PROSE when a cycle is authored ("the cycle ending Oct 14"), `YYYY-MM`
   * when none is. Display only — never parse it. */
  month: string
  /** The window actually used, so the page can show it and a reader can tell a
   * cycle from a calendar month without guessing from the label. */
  cycleStart: string
  cycleEnd: string
  cycleAnchored: boolean
  tasks: number
  delivered: number
  held: number
  documents: number
  pages: number
  cents: number
  /** Pages and cents by the broker's OWN debit rule (2026-09-09): every task
   * that recorded cents, whatever state it ended in, counted against the month
   * it was CREATED in. Both halves of that rule are shared with the seat on
   * purpose. The state half, because a run that spent real money and then held
   * must not read as zero here. The keying half, because `created_at` is a
   * column both surfaces already have: a month-of-charge key would live in a
   * ledger column that is not in the broker's PROJECTION, and PROJECTION's
   * shape is pinned by the overlay this release, so a task created on the 31st
   * whose cents land on the 1st would be debited to one month on the seat and
   * shown in the other here. `pages`/`cents` above stay delivered-only: what
   * actually reached the firm. Since 2026-09-16 the rows also GROUP by the
   * seat's work digest (ADR 0087): one chronology relaunched three times is
   * one debit of its pages, three of its cents. */
  pagesUsed: number
  centsUsed: number
  /** SMD's page credits in the window (2026-10-29): pages waived from the
   * allowance (a correction of SMD's own miss). `pagesUsed` is already net of
   * them, floored at 0, by the seat's own rule (`medchron_credits.py`). */
  pagesCredited: number
}

/** One of SMD's page credits, as the seat projects it (`CREDIT_PROJECTION`):
 * counts, times and ids only. `appliesAt` decides the window: a credit linked
 * to a task applies at the task's own `created_at`, one with no task when it was
 * written, so the console never re-derives it. */
export interface ChronologyCreditRow {
  id: string
  createdAt: string
  appliesAt: string
  pages: number
  taskId: string | null
}

/** One credit row, or null when its id, its window time or a positive page
 * count is missing: a malformed credit is dropped, never guessed at. */
export function parseCreditRow(raw: unknown): ChronologyCreditRow | null {
  if (typeof raw !== 'object' || raw === null) return null
  const r = withKnownCreditNames(raw as Record<string, unknown>)
  const id = asText(r['id'])
  const appliesAt = asText(r['applies_at'])
  const pages = asCount(r['pages'])
  if (!id || !appliesAt || pages <= 0) return null
  return {
    id,
    createdAt: asText(r['created_at']) ?? '',
    appliesAt,
    pages,
    taskId: asText(r['task_id']),
  }
}

/** The seat key the allowance is authored under. */
export const ALLOWANCE_SETTING = 'chronology_package_page_allowance_per_month'

export type ChronologyTasksReadResult =
  | { status: 'not_enabled' }
  | { status: 'unreachable'; reason: string }
  | { status: 'empty' }
  | {
      status: 'items'
      tasks: ChronologyTaskRow[]
      credits: ChronologyCreditRow[]
      month: ChronologyMonthTotals
    }

const STATES: ReadonlySet<string> = new Set(['submitted', 'running', 'held', 'delivered', 'failed'])

function asCount(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? Math.floor(value) : 0
}

function asText(value: unknown): string | null {
  return typeof value === 'string' && value ? value : null
}

/** One ledger row, or null when its identity (id + state) is missing. */
export function parseTaskRow(raw: unknown): ChronologyTaskRow | null {
  if (typeof raw !== 'object' || raw === null) return null
  const r = raw as Record<string, unknown>
  const id = asText(r['id'])
  const state = asText(r['state'])
  if (!id || !state || !STATES.has(state)) return null
  return {
    id,
    createdAt: asText(r['created_at']) ?? '',
    updatedAt: asText(r['updated_at']) ?? '',
    state: state as ChronologyTaskState,
    matterNumber: asText(r['matter_number']) ?? '',
    documents: asCount(r['documents']),
    pages: asCount(r['pages']),
    cents: asCount(r['cents']),
    reason: asText(r['reason']),
    folderId: asText(r['folder_id']),
    workDigest: asText(r['work_digest']),
    redoOf: asText(r['redo_of']),
    pagesDebit: r['pages_debit'] === 1,
  }
}

/** Group the debited rows the way the seat's `_DEBITS_SQL` does: one group per
 * work digest (a row without one stands alone), pages as the group's MAX,
 * cents as its SUM. (The seat also takes MAX(documents); the console carries
 * no debited-documents figure, so it is not computed here.) A chronology that
 * took three launches is one debit of its pages and three of its cents. An
 * SMD redo's rows count no pages (the seat's `redo_of IS NULL` rule). */
function groupedDebits(debited: ChronologyTaskRow[]): { pages: number; cents: number } {
  const groups = new Map<string, { pages: number; cents: number }>()
  for (const t of debited) {
    const key = t.workDigest ?? `id:${t.id}`
    const g = groups.get(key) ?? { pages: 0, cents: 0 }
    g.pages = Math.max(g.pages, t.redoOf ? 0 : t.pages)
    g.cents += t.cents
    groups.set(key, g)
  }
  let pages = 0
  let cents = 0
  for (const g of groups.values()) {
    pages += g.pages
    cents += g.cents
  }
  return { pages, cents }
}

/** The billing cycle's roll-up (or the calendar month when none is authored). Documents and cents count DELIVERED tasks only
 * (the allowance metric and the cost that actually reached the firm); held
 * and failed tasks show in the table, not the totals. */
export function monthTotals(
  tasks: ChronologyTaskRow[],
  window: CycleWindow = cycleWindow(new Date().toISOString()),
  credits: ChronologyCreditRow[] = []
): ChronologyMonthTotals {
  // Half-open [start, end) on the SAME string field and the SAME algorithm the
  // seat meters with (operator/workspace_broker/cycle_window.py), held together
  // by the hash-pinned fixture. A row with no createdAt sorts below every
  // window and is excluded.
  const inMonth = tasks.filter((t) => t.createdAt >= window.start && t.createdAt < window.end)
  const delivered = inMonth.filter((t) => t.state === 'delivered')
  // The seat's debit rule (medchron_ledger `_DEBITS_SQL`): a row that recorded cents, in any state, or a
  // delivery recorded to debit its pages at any cents (a chronology read on SMD's subscription).
  const debited = groupedDebits(inMonth.filter((t) => t.cents > 0 || t.pagesDebit))
  // The seat's rule: used = debited minus credited in the window, floored at 0.
  const credited = credits
    .filter((c) => c.appliesAt >= window.start && c.appliesAt < window.end)
    .reduce((s, c) => s + c.pages, 0)
  return {
    month: window.label,
    cycleStart: window.start,
    cycleEnd: window.end,
    cycleAnchored: window.anchored,
    tasks: inMonth.length,
    delivered: delivered.length,
    held: inMonth.filter((t) => t.state === 'held').length,
    documents: delivered.reduce((s, t) => s + t.documents, 0),
    pages: delivered.reduce((s, t) => s + t.pages, 0),
    cents: delivered.reduce((s, t) => s + t.cents, 0),
    pagesUsed: Math.max(0, debited.pages - credited),
    centsUsed: debited.cents,
    pagesCredited: credited,
  }
}

/**
 * The seat's authored monthly PAGE allowance, from the D1 projection's
 * `personas_json`. Fail-closed: an unparseable projection, a disabled skill, a
 * missing key, or a value that is not a non-negative integer all read as "no
 * allowance authored", which the page shows as an absent denominator rather
 * than inventing one. Never throws.
 */
export function chronologySettings(raw: unknown): Record<string, unknown> | null {
  const personas = parseJson(raw)
  if (!Array.isArray(personas)) return null
  for (const persona of personas) {
    if (typeof persona !== 'object' || persona === null) continue
    const rawSkills = (persona as Record<string, unknown>)['skills']
    if (!Array.isArray(rawSkills)) continue
    const skills: unknown[] = rawSkills
    const skill = skills.find(
      (s) =>
        typeof s === 'object' &&
        s !== null &&
        (s as Record<string, unknown>)['name'] === 'medical-chronology-maintainer'
    )
    if (skill === undefined) continue
    const asRec = skill as Record<string, unknown>
    if (asRec['enabled'] === false) return null
    const settings = asRec['settings']
    return typeof settings === 'object' && settings !== null
      ? (settings as Record<string, unknown>)
      : {}
  }
  return null
}

export function allowanceFromPersonas(raw: unknown): number | null {
  const personas = parseJson(raw)
  if (!Array.isArray(personas)) return null
  for (const persona of personas) {
    if (typeof persona !== 'object' || persona === null) continue
    const rawSkills = (persona as Record<string, unknown>)['skills']
    if (!Array.isArray(rawSkills)) continue
    const skills: unknown[] = rawSkills
    const skill = skills.find(
      (s) =>
        typeof s === 'object' &&
        s !== null &&
        (s as Record<string, unknown>)['name'] === 'medical-chronology-maintainer'
    )
    if (skill !== undefined) return allowanceOfSkill(skill as Record<string, unknown>)
  }
  return null
}

/**
 * The seat's authored page allowance for one customer, from the D1 projection.
 * Lives here rather than in the page's frontmatter because raw D1 prepares stay
 * out of pages (`tests/page-sql-readers.test.ts`). Fail-closed like the parser
 * it wraps: an absent row is no allowance, not a zero.
 */
export async function loadAuthoredPageAllowance(
  db: D1Database,
  customerSlug: string
): Promise<number | null> {
  const row = await db
    .prepare('SELECT personas_json FROM customer_configs WHERE customer_slug = ?')
    .bind(customerSlug)
    .first<{ personas_json: string }>()
  return allowanceFromPersonas(row?.personas_json)
}

function parseJson(raw: unknown): unknown {
  if (typeof raw !== 'string') return raw
  try {
    return JSON.parse(raw) as unknown
  } catch {
    return null
  }
}

function allowanceOfSkill(skill: Record<string, unknown>): number | null {
  if (skill['enabled'] === false) return null
  const settings = skill['settings']
  if (typeof settings !== 'object' || settings === null) return null
  const value = (settings as Record<string, unknown>)[ALLOWANCE_SETTING]
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : null
}

/**
 * The seat's authored billing cycle, from the SAME D1 projection row the
 * allowance comes from — one source, so the two figures on the page can never be
 * read off different config. Returns the calendar-month window when none is
 * authored, and a non-null `invalid` when one is authored but unreadable, which
 * the page must SURFACE: the seat refuses outright in that case, so the two
 * surfaces are not agreeing and the console must not pretend they are.
 */
export async function loadCycleWindow(
  db: D1Database,
  customerSlug: string,
  now: string = new Date().toISOString()
): Promise<{ window: CycleWindow; invalid: string | null }> {
  const row = await db
    .prepare('SELECT personas_json FROM customer_configs WHERE customer_slug = ?')
    .bind(customerSlug)
    .first<{ personas_json: string }>()
  const settings = chronologySettings(row?.personas_json)
  try {
    return {
      window: cycleWindow(now, resolveAnchor(settings), resolveEffectiveFrom(settings)),
      invalid: null,
    }
  } catch (err) {
    return { window: cycleWindow(now), invalid: (err as Error).message }
  }
}

interface ChronologyReadDeps {
  transport: MachineRuntimeTransport
  audit: RuntimeReadAudit
}

/**
 * Read one seat's chronology ledger. `configured` mirrors the
 * runtime-observe loader: a dark read path returns `not_enabled` without a
 * read and without an audit row.
 */
export async function loadChronologyTasksView(
  deps: ChronologyReadDeps,
  customerSlug: string,
  actor: RuntimeReadActor,
  configured: boolean,
  window?: CycleWindow
): Promise<ChronologyTasksReadResult> {
  if (!configured) return { status: 'not_enabled' }
  const result = await readMachineRuntime(deps, customerSlug, { kind: 'medchron_tasks' }, actor)
  if (!result.ok) return { status: 'unreachable', reason: result.reason }
  const payload = result.data as { entries?: unknown; credits?: unknown } | null
  const entries = Array.isArray(payload?.entries) ? payload.entries : []
  const credits: ChronologyCreditRow[] = []
  for (const raw of Array.isArray(payload?.credits) ? payload.credits : []) {
    const parsed = parseCreditRow(raw)
    if (parsed) credits.push(parsed)
  }
  const tasks: ChronologyTaskRow[] = []
  for (const raw of entries) {
    const parsed = parseTaskRow(raw)
    if (parsed) tasks.push(parsed)
  }
  if (tasks.length === 0) return { status: 'empty' }
  tasks.sort((a, b) => (a.createdAt < b.createdAt ? 1 : a.createdAt > b.createdAt ? -1 : 0))
  return { status: 'items', tasks, credits, month: monthTotals(tasks, window, credits) }
}
