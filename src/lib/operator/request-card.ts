/**
 * Operator request cards: the parse, the email, and the send ledger behind
 * POST /api/internal/operator-request-card (migration 0122).
 *
 * A seat posts one card per request a person emailed it: `replied` once the
 * first reply has settled, `no_reply` when nothing answered inside the alarm
 * window, `job_done` when a queued task the request started ends, and
 * `lane_unproven` the moment a request asks for a kind of task not proven on
 * that seat (the proof gate per kind of work, migration 0125; the task waits until SMD
 * proves the kind, runbook docs/runbooks/operator/work-kind-proof.md), and
 * `held_reply` when the requester writes again in the thread of a request
 * whose task is HELD (migration 0136): the firm's answer to the one question a
 * hold can ask it, or a chase, and in either case SMD's to act on, because the
 * Operator cannot record a decision on a held task. That card carries the
 * requester's own opening words (`request_opening`) and the held task's id.
 * `followup` is every reply SENT that no `replied` card counted: a later reply
 * in the same request, or one answering a message the seat has no request for
 * (migration 0141, 2026-10-26: an Operator corrected itself in a second reply
 * 50 minutes after its first answer, and the log said nothing).
 * ss-web turns each card into one plain-text email to SMD ops (rendered and
 * sent by `request-card-email.ts`). The wire contract is fixed
 * by the seat side (hermes-smd-overlay `shared/request_cards.py`); change it
 * in both repos or neither.
 *
 * A `replied` or `followup` card may carry `could_not` (migration 0146,
 * 2026-11-01): a closed code saying the reply told the person the Operator
 * could not do what they asked. The email reads NOT FULFILLED; the ledger
 * keeps the code, which is a code-authored token, never client text.
 *
 * A job_done card's `task` may carry `kind` (2026-12-01): the request kind as a
 * kind key (`document-drafter.discovery_response`), code-authored on the seat.
 * It is stored in task_kind (which a lane_unproven card fills with its kind)
 * so `.claude/bin/kinds` can count first-time delivery per kind; the email
 * does not change. Absent from older seats, read as null.
 *
 * ADR 0052 s5: the card's text fields (who, who_name, subject, request_text,
 * reply_opening, reply_text, matter) reach the email and nothing else. `recordCard` takes the parsed card and
 * writes only its numbers, kinds and keys, and
 * tests/operator-request-card.test.ts asserts no text lands in D1.
 *
 * The body is signed by the seat, and is still read field by field: a body
 * that does not match the contract is a 400, never a partial card.
 */

import { WORK_KINDS, type WorkKind } from './customer-yaml/sections-capabilities'
import { HANDED_KINDS, parseHanded, type HandedRequest } from './request-card-handed'
import { withKnownCardNames } from './request-card-wire-names'

export const CARD_KINDS = [
  'replied',
  'no_reply',
  'job_done',
  'lane_unproven',
  'held_reply',
  'followup',
  // A request handed to the firm's workspace (migration 0155, request-card-handed.ts).
  ...HANDED_KINDS,
] as const
export type CardKind = (typeof CARD_KINDS)[number]
export const TASK_STATES = ['delivered', 'failed', 'held'] as const

/**
 * Why a reply did not give the person what they asked for (migration 0146,
 * 2026-11-01): the closed codes the seat's decline classifier returns
 * (overlay `shared/reply_could_not.py` CODES, pinned by
 * tests/operator-request-card.test.ts), plus `other` for a code the seat did
 * not recognise. A card carrying one reads NOT FULFILLED.
 */
export const COULD_NOT_CODES = [
  'cannot_find',
  'cannot_attach',
  'cannot_access',
  'cannot_complete',
  'not_permitted',
  'none_available',
  'product_limit',
  'looking_into',
  'other',
] as const
export type CouldNotCode = (typeof COULD_NOT_CODES)[number]

// `<sha256 of the request>:<kind>`. A job_done key may carry its task ENDING
// (`:<state>-<attempt>`): a resumed task ends again, and that ending is its own
// card under the same request. The request hash prefix is what groups them.
// A lane_unproven key carries its kind key: one card per request per kind (a
// scheduled task's hash is of its task id; an in-turn first use's, of its kind).
// A held_reply key hashes the FOLLOW-UP message, so each message the requester
// writes on a held task is its own card. A followup key is the request hash plus
// a short hash of the reply SENT: each later reply is its own card, grouped
// under the request it answers.
const CARD_KEY_RE =
  /^[0-9a-f]{64}:(?:(replied|no_reply|held_reply)|(job_done)(?::(?:delivered|failed|held)-[1-9]\d{0,3})?|(lane_unproven):([a-z0-9][a-z0-9-]{0,63}(?:\.[a-z0-9_]{1,40})?)|(followup)-[0-9a-f]{16}|(handed|handed_done|handed_waiting))$/
const TOKEN_RE = /^[a-z0-9_:.-]{1,64}$/
/** A kind key: the skill that queues the task, plus the drafting class. */
const TASK_KIND_RE = /^[a-z0-9][a-z0-9-]{0,63}(?:\.[a-z0-9_]{1,40})?$/
const TASK_ID_RE = /^[0-9A-HJKMNP-TV-Z]{26}$/
export const UNPROVEN_WHY = ['never_proven', 'revoked', 'unreadable'] as const
const ISO_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})$/

const CAP_WHO = 160
const CAP_SUBJECT = 200
const CAP_OPENING = 300
const CAP_MATTER = 60
/** The seat's request_index.TEXT_CHARS plus its ellipsis. */
const CAP_TEXT = 4003
const CAP_NAME = 120
const MAX_TOOLS = 40
/** A year of minutes; anything larger is a seat clock bug, not a wait. */
const MAX_MINUTES = 525_600
const MAX_COUNT = 100_000

export interface CardTask {
  workKind: WorkKind
  state: (typeof TASK_STATES)[number]
  reason: string | null
  /** The task's id (a ULID), when the seat named it; a held_reply names it so SMD can act. */
  id: string | null
  /**
   * The kind of request the task was, as a kind key (`document-drafter.discovery_response`),
   * when the seat named it (2026-12-01). Null from a seat that sends none; recordCard
   * stores it in task_kind so `.claude/bin/kinds` can count first-time delivery per kind.
   * Optional in the type so a card built by hand without it still compiles.
   */
  taskKind?: string | null
}

/**
 * The kind a lane_unproven card is about. `heldTask` is the queued task that
 * waits for the proof (null for an in-turn ask, which is paged, never held).
 */
export interface CardUnproven {
  taskKind: string
  workKind: WorkKind | null
  heldTask: string | null
  why: (typeof UNPROVEN_WHY)[number]
  /**
   * For a revoked kind, why and when SMD closed the seat's older route for this
   * kind (the authored `revoked:` entry or the runtime revoke event), as the seat
   * read them (2026-12-07). Null when not recorded, or from an older seat.
   */
  revokedWhy?: string | null
  revokedAt?: string | null
  /** Who takes a revoked kind now (the revocation's `taken_by`): `workrunner` only. */
  revokedTakenBy?: 'workrunner' | null
}

/**
 * The trust gate's action classes (overlay `shared/action_classes.py`), plus
 * `unmapped` for a tool the static map does not name. What the email groups
 * the Operator's work by: what it looked up apart from what it changed or sent.
 */
export const ACTION_CLASSES = [
  'read',
  'internal_write',
  'external_send',
  'external_send_internal',
  'external_send_client',
  'external_send_vendor',
  'external_send_as_staff',
  'commitment',
  'destructive',
  'code_execution',
  'refused',
  'unmapped',
] as const
export type ActionClassName = (typeof ACTION_CLASSES)[number]

export interface CardAction {
  tool: string
  actionClass: ActionClassName
  count: number
}

export interface RequestCard {
  cardKey: string
  kind: CardKind
  receivedAt: string
  eventAt: string
  minutes: number
  who: string
  /** The firm's authored name for `who` (users[].full_name); null when none is authored. */
  whoName: string | null
  subject: string
  /** The requester's own words in full, as the seat indexed them. */
  requestText: string | null
  replyOpening: string | null
  /** The reply in full; the email prefers it to the opening. */
  replyText: string | null
  /** The requester's own opening words; a held_reply card's reason to exist. */
  requestOpening: string | null
  matter: string | null
  tools: string[]
  /** Each tool with its action class and call count; null from a seat that sends none. */
  actions: CardAction[] | null
  replies: number
  refused: number
  failed: number
  /**
   * Set when a reply told the person the Operator could not do what they
   * asked; null for an answer, and on every card a seat posted before 0146.
   */
  couldNot: CouldNotCode | null
  task: CardTask | null
  unproven: CardUnproven | null
  /** What the seat says of a handed request (migration 0155); null on every other kind. */
  handed: HandedRequest | null
  /**
   * The seat authors `escalation.request_card_text: false`: it sent no words
   * (subject, request, reply, matter), and the email must carry none. False on
   * every card a seat posted before the switch existed.
   */
  textWithheld: boolean
}

export type ParseResult = { ok: true; card: RequestCard } | { ok: false; field: string }

/** C0/C1 controls, DEL, and the bidi overrides that can reorder a subject line. */
const UNSAFE_CHARS_RE = new RegExp(
  // eslint-disable-next-line no-control-regex -- removing control characters is the point
  '[\\u0000-\\u001f\\u007f-\\u009f\\u200e\\u200f\\u202a-\\u202e\\u2066-\\u2069]',
  'g'
)

/**
 * Display text from the seat: controls replaced by spaces (so a header can
 * never carry a line break), whitespace collapsed, capped. Over-length text
 * is truncated, not refused: the cap protects the email, and refusing would
 * cost SMD the alert over a long subject line.
 */
export function cleanText(value: string, cap: number): string {
  const flat = value.replace(UNSAFE_CHARS_RE, ' ').replace(/\s+/g, ' ').trim()
  return flat.length > cap ? flat.slice(0, cap) : flat
}

/**
 * A block of message text: the same unsafe characters removed, but line breaks
 * kept (runs of blank lines collapse to one), so a request or reply reads as
 * it was written. Capped like cleanText.
 */
export function cleanBlock(value: string, cap: number): string {
  const lines = value
    .replace(/\r\n?/g, '\n')
    .split('\n')
    .map((line) => line.replace(UNSAFE_CHARS_RE, ' ').replace(/\s+/g, ' ').trim())
  const kept: string[] = []
  for (const line of lines) {
    if (line.length > 0 || (kept.length > 0 && kept[kept.length - 1] !== '')) kept.push(line)
  }
  const flat = kept.join('\n').trim()
  return flat.length > cap ? flat.slice(0, cap) : flat
}

function parseOptionalBlock(v: unknown, cap: number): string | null | undefined {
  if (v === null || v === undefined) return null
  if (typeof v !== 'string') return undefined
  const text = cleanBlock(v, cap)
  return text.length > 0 ? text : null
}

/** null when the seat sent none (an older image), undefined for a malformed list. */
function parseActions(v: unknown): CardAction[] | null | undefined {
  if (v === null || v === undefined) return null
  if (!Array.isArray(v) || v.length > MAX_TOOLS) return undefined
  const out: CardAction[] = []
  for (const item of v) {
    if (typeof item !== 'object' || item === null || Array.isArray(item)) return undefined
    const a = item as Record<string, unknown>
    if (typeof a.tool !== 'string' || !TOKEN_RE.test(a.tool)) return undefined
    const actionClass = ACTION_CLASSES.find((c) => c === a.class)
    if (!actionClass || !isCount(a.count, MAX_COUNT) || a.count === 0) return undefined
    out.push({ tool: a.tool, actionClass, count: a.count })
  }
  return out
}

function isCount(v: unknown, max: number): v is number {
  return typeof v === 'number' && Number.isInteger(v) && v >= 0 && v <= max
}

function parseIso(v: unknown): string | null {
  if (typeof v !== 'string' || !ISO_RE.test(v)) return null
  const ms = Date.parse(v)
  return Number.isNaN(ms) ? null : new Date(ms).toISOString()
}

function parseOptionalText(v: unknown, cap: number): string | null | undefined {
  if (v === null || v === undefined) return null
  if (typeof v !== 'string') return undefined
  const text = cleanText(v, cap)
  return text.length > 0 ? text : null
}

function parseTools(v: unknown): string[] | null {
  if (!Array.isArray(v) || v.length > MAX_TOOLS) return null
  const out: string[] = []
  for (const t of v) {
    if (typeof t !== 'string' || !TOKEN_RE.test(t)) return null
    if (!out.includes(t)) out.push(t)
  }
  return out
}

/** null for absent or null, the string when it matches, undefined otherwise. */
function optionalMatch(v: unknown, re: RegExp): string | null | undefined {
  if (v === null || v === undefined) return null
  return typeof v === 'string' && re.test(v) ? v : undefined
}

function parseTask(v: unknown): CardTask | null | undefined {
  if (v === null || v === undefined) return null
  if (typeof v !== 'object' || Array.isArray(v)) return undefined
  const sent = v as Record<string, unknown>
  const workKind = WORK_KINDS.find((k) => k === sent.work_kind)
  const state = TASK_STATES.find((s) => s === sent.state)
  if (!workKind || !state) return undefined
  const reason = optionalMatch(sent.reason, TOKEN_RE)
  const id = optionalMatch(sent.id, TASK_ID_RE)
  const taskKind = optionalMatch(sent.kind, TASK_KIND_RE)
  if (reason === undefined || id === undefined || taskKind === undefined) return undefined
  return { workKind, state, reason, id, taskKind }
}

/** null for none (or absent: an older seat), the code for a known one, undefined otherwise. */
function parseCouldNot(v: unknown): CouldNotCode | null | undefined {
  if (v === null || v === undefined) return null
  return COULD_NOT_CODES.find((c) => c === v)
}

/** null for none, the kind of work for a known one, undefined for anything else. */
function parseWorkKind(v: unknown): CardUnproven['workKind'] | undefined {
  return v === null || v === undefined ? null : WORK_KINDS.find((k) => k === v)
}

function parseHeldTask(v: unknown): string | null | undefined {
  if (v === null || v === undefined) return null
  return typeof v === 'string' && TASK_ID_RE.test(v) ? v : undefined
}

function parseUnproven(v: unknown, keyKind: string | undefined): CardUnproven | null | undefined {
  if (v === null || v === undefined) return null
  if (typeof v !== 'object' || Array.isArray(v)) return undefined
  const sent = v as Record<string, unknown>
  if (typeof sent.key !== 'string' || !TASK_KIND_RE.test(sent.key) || sent.key !== keyKind)
    return undefined
  const why = UNPROVEN_WHY.find((w) => w === sent.why)
  const workKind = parseWorkKind(sent.task_work_kind)
  const heldTask = parseHeldTask(sent.held_task)
  if (!why || workKind === undefined || heldTask === undefined) return undefined
  // A held task belongs to a kind of work; an in-turn first use has neither.
  if ((heldTask === null) !== (workKind === null)) return undefined
  const revokedWhy = revokedText(sent.revoked_why, 300)
  const revokedAt = revokedText(sent.revoked_at, 40)
  return {
    taskKind: sent.key,
    workKind,
    heldTask,
    why,
    ...(revokedWhy ? { revokedWhy } : {}),
    ...(revokedAt ? { revokedAt } : {}),
    ...(sent.revoked_taken_by === 'workrunner' ? { revokedTakenBy: 'workrunner' as const } : {}),
  }
}

/** A revocation's why or when as the seat sent it: a short plain string, else null. */
function revokedText(v: unknown, cap: number): string | null {
  if (typeof v !== 'string') return null
  const text = v.replace(/\s+/g, ' ').trim()
  return text ? text.slice(0, cap) : null
}

interface Identity {
  cardKey: string
  kind: CardKind
  keyKind?: string
  receivedAt: string
  eventAt: string
  minutes: number
}

function parseIdentity(body: Record<string, unknown>): Identity | { field: string } {
  const kind = CARD_KINDS.find((k) => k === body.kind)
  if (!kind) return { field: 'kind' }
  const key = body.card_key
  if (typeof key !== 'string') return { field: 'card_key' }
  const keyMatch = CARD_KEY_RE.exec(key)
  if (
    !keyMatch ||
    (keyMatch[1] ?? keyMatch[2] ?? keyMatch[3] ?? keyMatch[5] ?? keyMatch[6]) !== kind
  ) {
    return { field: 'card_key' }
  }
  const keyKind = keyMatch[4]
  const receivedAt = parseIso(body.received_at)
  if (!receivedAt) return { field: 'received_at' }
  const eventAt = parseIso(body.event_at)
  if (!eventAt) return { field: 'event_at' }
  if (!isCount(body.minutes, MAX_MINUTES)) return { field: 'minutes' }
  return { cardKey: key, kind, receivedAt, eventAt, minutes: body.minutes, keyKind }
}

interface Content {
  who: string
  whoName: string | null
  subject: string
  requestText: string | null
  replyOpening: string | null
  replyText: string | null
  requestOpening: string | null
  matter: string | null
}

function parseContent(body: Record<string, unknown>): Content | { field: string } {
  if (typeof body.who !== 'string') return { field: 'who' }
  const who = cleanText(body.who, CAP_WHO)
  if (who.length === 0) return { field: 'who' }
  if (typeof body.subject !== 'string') return { field: 'subject' }
  const replyOpening = parseOptionalText(body.reply_opening, CAP_OPENING)
  if (replyOpening === undefined) return { field: 'reply_opening' }
  // Absent on every card a seat posted before 0136; null and absent read alike.
  const requestOpening = parseOptionalText(body.request_opening, CAP_OPENING)
  if (requestOpening === undefined) return { field: 'request_opening' }
  const matter = parseOptionalText(body.matter, CAP_MATTER)
  if (matter === undefined) return { field: 'matter' }
  // The three below are absent on every card a seat posted before 2026-10-27;
  // null and absent read alike, and the email falls back to the openings.
  const whoName = parseOptionalText(body.who_name, CAP_NAME)
  if (whoName === undefined) return { field: 'who_name' }
  const requestText = parseOptionalBlock(body.request_text, CAP_TEXT)
  if (requestText === undefined) return { field: 'request_text' }
  const replyText = parseOptionalBlock(body.reply_text, CAP_TEXT)
  if (replyText === undefined) return { field: 'reply_text' }
  return {
    who,
    whoName,
    subject: cleanText(body.subject, CAP_SUBJECT),
    requestText,
    replyOpening,
    replyText,
    requestOpening,
    matter,
  }
}

/** The kinds whose card quotes a reply the Operator sent. */
const REPLY_KINDS: ReadonlySet<CardKind> = new Set<CardKind>(['replied', 'followup'])

interface KindFields {
  couldNot: CouldNotCode | null
  task: CardTask | null
  unproven: CardUnproven | null
  handed: HandedRequest | null
}

/**
 * A job_done card carries its task, and so does a held_reply (the task the requester
 * wrote about, which must be held); a handed request's ending names its
 * task's kind of work when the request was a task's (0155); a reply or alarm card carries none.
 */
function parseKindTask(v: unknown, kind: CardKind): CardTask | null | undefined {
  const task = parseTask(v)
  const wantsTask = kind === 'job_done' || kind === 'held_reply'
  const mayTask = wantsTask || kind === 'handed_done'
  if (task === undefined || (task !== null && !mayTask) || (wantsTask && task === null)) {
    return undefined
  }
  if (kind === 'held_reply' && task?.state !== 'held') return undefined
  return task
}

/** The fields only some kinds carry, each checked against the card's kind. */
function parseKindFields(
  body: Record<string, unknown>,
  id: Identity
): KindFields | { field: string } {
  const couldNot = parseCouldNot(body.could_not)
  // Only a reply can decline: a card with no reply in it carries no code.
  if (couldNot === undefined || (couldNot !== null && !REPLY_KINDS.has(id.kind))) {
    return { field: 'could_not' }
  }
  const task = parseKindTask(body.task, id.kind)
  if (task === undefined) return { field: 'task' }
  // A lane_unproven card carries its kind, the same kind its key names; no other does.
  const unproven = parseUnproven(body.work_kind, id.keyKind)
  if (unproven === undefined || (id.kind === 'lane_unproven') !== (unproven !== null)) {
    return { field: 'work_kind' }
  }
  const handed = parseHanded(body.handed, id.kind)
  if (handed === undefined) return { field: 'handed' }
  return { couldNot, task, unproven, handed }
}

/** Parse a card body against the wire contract. Any deviation names its field. */
export function parseRequestCard(sent: Record<string, unknown>): ParseResult {
  const body = withKnownCardNames(sent)
  const id = parseIdentity(body)
  if ('field' in id) return { ok: false, field: id.field }
  const content = parseContent(body)
  if ('field' in content) return { ok: false, field: content.field }
  const tools = parseTools(body.tools)
  if (!tools) return { ok: false, field: 'tools' }
  const actions = parseActions(body.actions)
  if (actions === undefined) return { ok: false, field: 'actions' }
  for (const f of ['replies', 'refused', 'failed'] as const) {
    if (!isCount(body[f], MAX_COUNT)) return { ok: false, field: f }
  }
  const kindFields = parseKindFields(body, id)
  if ('field' in kindFields) return { ok: false, field: kindFields.field }
  const withheld = body.text_withheld
  if (withheld !== undefined && withheld !== null && typeof withheld !== 'boolean') {
    return { ok: false, field: 'text_withheld' }
  }
  const { couldNot, task, unproven, handed } = kindFields
  const { keyKind: _keyKind, ...identity } = id
  return {
    ok: true,
    card: {
      ...identity,
      ...content,
      tools,
      actions,
      replies: body.replies as number,
      refused: body.refused as number,
      failed: body.failed as number,
      couldNot,
      task,
      unproven,
      handed,
      textWithheld: withheld === true,
    },
  }
}

// ---------------------------------------------------------------------------
// The send ledger (operator_request_cards). Numbers and keys only.
// ---------------------------------------------------------------------------

const TASK_SUBMIT_RE = /^([a-z]+)_(?:job|task)_submit$/
/** Moving a colleague's cases queues a litigation task from tools of its own: the list, and the move a yes starts. */
const STAFF_REASSIGN_TOOLS = ['staff_reassign', 'staff_reassign_move']

/**
 * The kinds of work a turn queued, read from its tool names (`medchron_job_submit`
 * or `medchron_task_submit` -> `medchron`), sorted and comma-joined; '' when it queued none (migration
 * 0134). WHY: a `replied` card's work_kind stays null even when the request
 * started a task, so without this a queued chronology read as no task at all.
 */
export function tasksQueued(tools: readonly string[]): string {
  const kinds = new Set<string>()
  for (const tool of tools) {
    const kind = STAFF_REASSIGN_TOOLS.includes(tool) ? 'litigation' : TASK_SUBMIT_RE.exec(tool)?.[1]
    if (kind && (WORK_KINDS as readonly string[]).includes(kind)) kinds.add(kind)
  }
  return [...kinds].sort().join(',')
}

/**
 * Record the card if new and report whether it has already been sent. Insert
 * only: the first post's numbers stand, a re-post changes nothing.
 */
export async function recordCard(
  db: D1Database,
  slug: string,
  card: RequestCard
): Promise<{ alreadySent: boolean }> {
  await db
    .prepare(
      `INSERT INTO operator_request_cards
         (customer_slug, card_key, kind, received_at, event_at, minutes, tools_count,
          replies, refused, failed, could_not, work_kind, task_state, task_kind, tasks_queued)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
       ON CONFLICT (customer_slug, card_key) DO NOTHING`
    )
    .bind(
      slug,
      card.cardKey,
      card.kind,
      card.receivedAt,
      card.eventAt,
      card.minutes,
      card.tools.length,
      card.replies,
      card.refused,
      card.failed,
      card.couldNot,
      card.task?.workKind ?? card.unproven?.workKind ?? card.handed?.workKind ?? null,
      card.task?.state ?? null,
      // task_kind: a lane_unproven card's kind, else a job_done card's request kind.
      // TASK_KIND_RE caps a key at 105 characters, the column's CHECK (0156).
      card.unproven?.taskKind ?? card.task?.taskKind ?? null,
      tasksQueued(card.tools)
    )
    .run()
  const row = await db
    .prepare('SELECT status FROM operator_request_cards WHERE customer_slug = ? AND card_key = ?')
    .bind(slug, card.cardKey)
    .first<{ status: string }>()
  return { alreadySent: row?.status === 'sent' }
}

export async function markCardAttempt(
  db: D1Database,
  slug: string,
  cardKey: string,
  sent: boolean
): Promise<void> {
  await db
    .prepare(
      sent
        ? `UPDATE operator_request_cards
              SET status = 'sent', sent_at = datetime('now'), attempts = attempts + 1
            WHERE customer_slug = ? AND card_key = ?`
        : `UPDATE operator_request_cards SET attempts = attempts + 1
            WHERE customer_slug = ? AND card_key = ?`
    )
    .bind(slug, cardKey)
    .run()
}
