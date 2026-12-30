/**
 * request-cards.ts -- the terminal reader for Operator request cards
 * (migration 0122). Run it through `.claude/bin/requests`.
 *
 *   .claude/bin/requests [--client <slug>] [--since 7d|48h] [--json]
 *
 * One line per card, newest request first, then a footer of counts. The
 * footer's "still unanswered" line is the one to read: a NO REPLY alarm for a
 * request that has no later `replied` card means a person asked and, as far
 * as any seat has reported, nobody answered.
 *
 * A reply line says what the request queued (`QUEUED medchron`, `queued
 * none`, or `queued ?` for a card recorded before migration 0134). Read that,
 * not work_kind: work_kind fills only when a task ENDS.
 *
 * A reply line that says `NOT FULFILLED (<code>)` (migration 0146) is a
 * reply that told the person the Operator could not do what they asked, with
 * every tool call clean; the same reply raised a SHORTFALL.
 *
 * A `REQUESTER WROTE on held <kind> task` line (migration 0136) is a message a
 * person sent in the thread of a request whose task is held: the firm's answer
 * to the one question a hold can ask it, or a chase. Either way it is SMD's to
 * act on; the Operator cannot record a decision on a held task. The words are
 * in the email.
 *
 * The table holds numbers and keys only (ADR 0052 s5). Who asked, what they
 * asked and what the Operator replied live on the seat, in its request index
 * (/opt/data/requests.db), read from the client's ops workspace; the card
 * email in team@smd.services is a transient copy that inbox cleanup trashes.
 * Every report ends with SOURCE_NOTE saying so.
 *
 * Exit codes: 0 read (including "no cards"), 1 bad arguments or the read
 * failed. A failed read says why and never prints as an empty list.
 *
 * Env: SS_REQUESTS_D1_CMD  override the wrangler invocation (tests); called as
 *                          `<cmd> <database> <sql>`
 *      SS_REQUESTS_DB      D1 database name (default ss-console-db)
 */

import { seatsOf } from './lib/seat-clients.mjs'
import { wranglerD1 } from './lib/wrangler-d1.ts'

const D1_TIMEOUT_MS = 12_000
const ROW_LIMIT = 500

/** The two card kinds the table may hold under two names (migration 0161), each read as one. */
export const TASK_ENDING_KINDS: readonly string[] = ['job_done', 'task_done']
export const UNPROVEN_KINDS: readonly string[] = ['lane_unproven', 'task_for_workspace']

export interface CardRow {
  customer_slug: string
  card_key: string
  kind: string
  received_at: string
  event_at: string
  minutes: number
  tools_count: number
  replies: number
  refused: number
  failed: number
  work_kind: string | null
  task_state: string | null
  status: string
  /** 1: deliberately not emailed (0147, src/lib/operator/request-card-quiet.ts). */
  email_skipped?: number
  attempts: number
  /** The kind a lane_unproven card names (migration 0125); absent before it. */
  task_kind?: string | null
  /**
   * The kinds of work the request's turn queued (migration 0134): '' none, NULL
   * recorded before 0134 (unknown, never "none").
   */
  tasks_queued?: string | null
  /**
   * The reply told the person the Operator could not do what they asked
   * (migration 0146): a closed code, NULL for an answer or a card before 0146.
   */
  could_not?: string | null
}

export interface RequestsArgs {
  client: string | null
  sinceMs: number
  json: boolean
}

const UNIT_MS: Record<string, number> = { h: 3_600_000, d: 86_400_000 }

export function parseSince(value: string): number | null {
  const m = /^(\d{1,4})([hd])$/.exec(value)
  if (!m) return null
  const n = Number(m[1])
  return n > 0 ? n * UNIT_MS[m[2]] : null
}

export function parseArgs(argv: string[]): RequestsArgs | { error: string } {
  const args: RequestsArgs = { client: null, sinceMs: 7 * UNIT_MS.d, json: false }
  for (let i = 0; i < argv.length; i++) {
    const flag = argv[i]
    if (flag === '--json') {
      args.json = true
    } else if (flag === '--client' || flag === '--since') {
      const value = argv[++i]
      if (!value) return { error: `${flag} needs a value` }
      if (flag === '--client') {
        if (!/^[a-z0-9-]{1,64}$/.test(value)) return { error: `not a client slug: ${value}` }
        args.client = value
      } else {
        const ms = parseSince(value)
        if (ms === null) return { error: `--since takes e.g. 7d or 48h, not ${value}` }
        args.sinceMs = ms
      }
    } else {
      return { error: `unknown argument: ${flag}` }
    }
  }
  return args
}

/** The request half of a card key; every card for one request shares it. */
export function requestIdOf(cardKey: string): string {
  return cardKey.split(':')[0] ?? cardKey
}

/** What a reply card's turn queued; unknown is said, never shown as none. */
export function queuedLabel(row: CardRow): string {
  if (row.tasks_queued === null || row.tasks_queued === undefined) return 'queued ?'
  return row.tasks_queued === '' ? 'queued none' : `QUEUED ${row.tasks_queued}`
}

/** ", NOT FULFILLED (cannot_find)" for a reply that declined; '' otherwise. */
export function fulfilledLabel(row: CardRow): string {
  return row.could_not ? `, NOT FULFILLED (${row.could_not})` : ''
}

function outcome(row: CardRow): string {
  if (row.kind === 'replied') {
    return `replied in ${row.minutes}m${fulfilledLabel(row)}, ${queuedLabel(row)}`
  }
  if (row.kind === 'no_reply') return `NO REPLY after ${row.minutes}m`
  if (UNPROVEN_KINDS.includes(row.kind)) {
    return `NEW KIND ${row.task_kind ?? '?'} ${row.work_kind ? 'task waiting' : 'first use'}`
  }
  if (row.kind === 'held_reply') {
    return `REQUESTER WROTE on held ${row.work_kind ?? 'unnamed'} task at +${row.minutes}m`
  }
  if (row.kind === 'followup') return `later reply sent at +${row.minutes}m${fulfilledLabel(row)}`
  // A request handed to the Document Deliverables System (migration 0155).
  if (row.kind === 'handed') return `handed to the Document Deliverables System at +${row.minutes}m`
  if (row.kind === 'handed_waiting')
    return `NO REPLY after ${row.minutes}m, the Document Deliverables System has not started`
  if (row.kind === 'handed_done') {
    return `the Document Deliverables System ${row.task_state === 'failed' ? 'could not finish it' : 'finished with it'} at +${row.minutes}m`
  }
  return `${row.work_kind ?? 'task'} ${row.task_state ?? 'ended'} at +${row.minutes}m`
}

export function renderLine(row: CardRow): string {
  const when = row.received_at.slice(0, 16).replace('T', ' ')
  const sent = row.email_skipped
    ? 'not emailed (nothing to act on)'
    : row.status === 'sent'
      ? 'emailed'
      : `NOT EMAILED (${row.attempts} tries)`
  return [
    `${when}Z`,
    row.customer_slug.padEnd(16),
    outcome(row).padEnd(40),
    `tools ${row.tools_count}`,
    `refused ${row.refused}`,
    `failed ${row.failed}`,
    sent,
    requestIdOf(row.card_key).slice(0, 12),
  ].join('  ')
}

export interface Summary {
  cards: number
  requests: number
  replied: number
  noReply: number
  taskEndings: number
  newKinds: number
  /** Messages a requester wrote on a held task (migration 0136): each is SMD's to act on. */
  heldReply: number
  /** Replies sent after the first was carded, or with no request (migration 0141). */
  laterReplies: number
  notEmailed: number
  stillUnanswered: number
}

export function summarize(rows: readonly CardRow[]): Summary {
  const answered = new Set(
    rows
      // A handed request is answered only when its ending recorded a reply reaching them (replies 1).
      .filter((r) => r.kind === 'replied' || (r.kind === 'handed_done' && r.replies > 0))
      .map((r) => requestIdOf(r.card_key))
  )
  const alarms = rows.filter((r) => r.kind === 'no_reply' || r.kind === 'handed_waiting')
  return {
    cards: rows.length,
    requests: new Set(rows.map((r) => requestIdOf(r.card_key))).size,
    replied: rows.filter((r) => r.kind === 'replied').length,
    noReply: alarms.length,
    taskEndings: rows.filter((r) => TASK_ENDING_KINDS.includes(r.kind)).length,
    newKinds: rows.filter((r) => UNPROVEN_KINDS.includes(r.kind)).length,
    heldReply: rows.filter((r) => r.kind === 'held_reply').length,
    laterReplies: rows.filter((r) => r.kind === 'followup').length,
    notEmailed: rows.filter((r) => r.status !== 'sent' && !r.email_skipped).length,
    stillUnanswered: alarms.filter((r) => !answered.has(requestIdOf(r.card_key))).length,
  }
}

/**
 * Printed under every report, empty or not. Two sessions asked to "monitor the
 * A&P Operator" read this ledger and then searched Gmail for the card emails
 * (2026-10-19, 2026-11-02). This is SMD's ledger of cards, not the Operator:
 * what a client asked and was told lives on the seat, in its request index.
 */
export const SOURCE_NOTE =
  "This is SMD's card ledger (numbers only), not the Operator. To see what a client asked and " +
  'what the Operator replied on a day, run: ops-requests <client> [YYYY-MM-DD]. It reads the ' +
  "seat's request index (/opt/data/requests.db) through that client's ops workspace and takes " +
  'seconds. Never Gmail or team@ for this.'

export function renderReport(rows: readonly CardRow[], sinceLabel: string): string {
  if (rows.length === 0) return `requests: no request cards since ${sinceLabel}.\n${SOURCE_NOTE}`
  const s = summarize(rows)
  return [
    ...rows.map(renderLine),
    '',
    `${s.requests} requests, ${s.cards} cards since ${sinceLabel}: ` +
      `${s.replied} replied, ${s.noReply} NO REPLY alarms, ${s.taskEndings} task endings, ` +
      `${s.newKinds} new kinds of ask, ${s.heldReply} requester messages on held tasks, ` +
      `${s.laterReplies} later replies sent.`,
    `Still unanswered (an alarm with no later reply card): ${s.stillUnanswered}.`,
    `Not emailed yet: ${s.notEmailed}.`,
    SOURCE_NOTE,
  ].join('\n')
}

export async function readCards(args: RequestsArgs, nowMs: number): Promise<CardRow[]> {
  const db = wranglerD1({
    database: process.env.SS_REQUESTS_DB || 'ss-console-db',
    commandOverride: process.env.SS_REQUESTS_D1_CMD || null,
    timeoutMs: D1_TIMEOUT_MS,
  })
  const since = new Date(nowMs - args.sinceMs).toISOString()
  const seats = args.client ? seatsOf(args.client) : []
  const seatFilter =
    seats.length > 0 ? ` AND customer_slug IN (${seats.map(() => '?').join(', ')})` : ''
  const result = await db
    .prepare(
      `SELECT customer_slug, card_key, kind, received_at, event_at, minutes, tools_count,
              replies, refused, failed, work_kind, task_state, status, attempts, task_kind,
              tasks_queued, could_not, email_skipped
         FROM operator_request_cards
        WHERE received_at >= ?${seatFilter}
        ORDER BY received_at DESC, customer_slug, kind
        LIMIT ${ROW_LIMIT}`
    )
    .bind(since, ...seats)
    .all<CardRow>()
  return result.results
}

export async function main(argv: string[], nowMs = Date.now()): Promise<number> {
  const args = parseArgs(argv)
  if ('error' in args) {
    console.error(`requests: ${args.error}`)
    console.error('usage: .claude/bin/requests [--client <slug>] [--since 7d|48h] [--json]')
    return 1
  }
  let rows: CardRow[]
  try {
    rows = await readCards(args, nowMs)
  } catch (err) {
    const why = String(err instanceof Error ? err.message : err).split('\n')[0]
    console.error(`requests: cannot read the request cards (${why})`)
    return 1
  }
  if (args.json) {
    console.log(JSON.stringify({ rows, summary: summarize(rows) }))
    return 0
  }
  const sinceLabel = new Date(nowMs - args.sinceMs).toISOString().slice(0, 16).replace('T', ' ')
  console.log(renderReport(rows, `${sinceLabel}Z`))
  return 0
}

const invokedDirectly = process.argv[1]?.endsWith('request-cards.ts')
if (invokedDirectly) {
  process.exitCode = await main(process.argv.slice(2))
}
