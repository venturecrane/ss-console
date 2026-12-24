/**
 * A request the seat handed to the firm's workspace (migration 0155, 2026-12-23).
 *
 * The seat cards such a request from its hand-over row (overlay
 * `shared/handed_cards.py`): `handed` when the request is with the workspace,
 * `handed_done` when the workspace's work on it ended, and `handed_waiting`,
 * the NO REPLY of a handed request nobody on the workspace picked up in 30
 * minutes. Each carries `handover`: closed codes and flags, never text.
 *
 * The wire contract is the seat's; change it in both or neither. The parse
 * and the email's words for these kinds live here so the card module and the
 * email module each gain one call, not a copy.
 */

import {
  JOB_LANES as CAPABILITY_JOB_LANES,
  type JobLane,
} from './customer-yaml/sections-capabilities'

// The same list request-card.ts names, read from the one table (no import cycle).
const JOB_LANES = Object.keys(CAPABILITY_JOB_LANES) as readonly JobLane[]

export const HANDED_KINDS = ['handed', 'handed_done', 'handed_waiting'] as const
export type HandedKind = (typeof HANDED_KINDS)[number]

/** Why the request was handed over (workspace_broker/handover.py REASONS), plus `other`. */
export const HANDOVER_REASONS = [
  'request',
  'no_reply',
  'could_not_reply',
  'unfamiliar_request',
  'change_to_filed',
  'job_stopped',
  'other',
] as const
export type HandoverReason = (typeof HANDOVER_REASONS)[number]

/** How the workspace's work on it ended. */
export const HANDOVER_ENDINGS = [
  'delivered',
  'already_answered',
  'nothing_asked',
  'covered',
  'could_not',
  'closed',
] as const
export type HandoverEnding = (typeof HANDOVER_ENDINGS)[number]

export interface CardHandover {
  reason: HandoverReason
  lane: JobLane | null
  /** The email was added to another request's open hand-over (one reply answers both). */
  added: boolean
  /** The workspace had picked the row up when the card was decided. */
  claimed: boolean
  ending: HandoverEnding | null
  /** On handed_done: a reply has reached the requester. Null where it is not asked. */
  replySent: boolean | null
}

export function isHandedKind(kind: string): kind is HandedKind {
  return (HANDED_KINDS as readonly string[]).includes(kind)
}

/** One of `allowed`, null for null or absent, or undefined for anything else. */
function oneOf<T extends string>(v: unknown, allowed: readonly T[]): T | null | undefined {
  if (v === null || v === undefined) return null
  return allowed.find((a) => a === v)
}

/** true/false, null for null or absent, or undefined for anything else. */
function flag(v: unknown): boolean | null | undefined {
  if (v === null || v === undefined) return null
  return typeof v === 'boolean' ? v : undefined
}

/** null for absent (any other kind), the handover, or undefined for a malformed one. */
export function parseHandover(v: unknown, kind: string): CardHandover | null | undefined {
  if (v === null || v === undefined) return isHandedKind(kind) ? undefined : null
  if (!isHandedKind(kind) || typeof v !== 'object' || Array.isArray(v)) return undefined
  const h = v as Record<string, unknown>
  const reason = oneOf(h.reason, HANDOVER_REASONS)
  const lane = oneOf(h.lane, JOB_LANES)
  const ending = oneOf(h.ending, HANDOVER_ENDINGS)
  const replySent = flag(h.reply_sent)
  const added = flag(h.added)
  const claimed = flag(h.claimed)
  if (!reason || lane === undefined || ending === undefined || replySent === undefined) {
    return undefined
  }
  if (typeof added !== 'boolean' || typeof claimed !== 'boolean') return undefined
  // Only a handed_done card names an ending, and it always does.
  if ((kind === 'handed_done') !== (ending !== null)) return undefined
  return { reason, lane, added, claimed, ending, replySent }
}

// ---------------------------------------------------------------------------
// The email's words
// ---------------------------------------------------------------------------

/** Why it was handed over, as a clause. */
const REASON_TEXT: Record<HandoverReason, string> = {
  request: 'it asked for a job, which the workspace does',
  no_reply: 'nothing on the seat had answered it in 30 minutes',
  could_not_reply: 'the Operator could not give them what they asked',
  unfamiliar_request: "it asked something the Operator's guide does not cover",
  change_to_filed: 'it asked for a change to a document already filed',
  job_stopped: "the seat's job for it stopped",
  other: 'the seat handed it over',
}

const ENDING_TEXT: Record<HandoverEnding, string> = {
  delivered: 'The workspace finished it',
  already_answered: 'The workspace found it was already answered in the thread',
  nothing_asked: 'The workspace found it asked for nothing (nothing filed or sent)',
  covered: "The workspace answered it with another email's reply in the same thread",
  could_not: 'The workspace could not finish it, and it is back with SMD',
  closed: 'Its hand-over was closed',
}

interface HandedCard {
  kind: string
  minutes: number
  handover: CardHandover | null
}

/** The subject's words for an ending that is not a failure: only a delivery says delivered. */
const ENDING_HEADLINE: Record<HandoverEnding, string> = {
  delivered: 'workspace delivered',
  already_answered: 'workspace found it already answered',
  nothing_asked: 'workspace found nothing asked',
  covered: 'workspace answered it in the thread',
  could_not: 'workspace COULD NOT finish',
  closed: 'hand-over closed',
}

function failed(h: CardHandover | null): boolean {
  return h?.ending === 'could_not' || (h?.ending === 'delivered' && h.replySent === false)
}

/** The subject's first words. */
export function handedHeadline(card: HandedCard): string {
  const h = card.handover
  if (card.kind === 'handed') return 'handed to the workspace'
  if (card.kind === 'handed_waiting')
    return `NO REPLY after ${card.minutes}m, workspace has not started`
  if (h?.ending === 'could_not') return 'workspace COULD NOT finish'
  if (failed(h)) return 'workspace filed it, NO REPLY RECORDED'
  return ENDING_HEADLINE[h?.ending ?? 'closed']
}

/** One plain sentence: what happened. */
export function handedHappened(card: HandedCard, minutes: (n: number) => string): string {
  const h = card.handover
  const why = REASON_TEXT[h?.reason ?? 'other']
  if (card.kind === 'handed') {
    const added = h?.added ? ', added to an earlier request of theirs that the workspace has' : ''
    return `The Operator handed it to the firm's workspace${added}, because ${why}.`
  }
  if (card.kind === 'handed_waiting') {
    return `It was handed to the firm's workspace because ${why}, and after ${minutes(card.minutes)} nobody there has picked it up and nothing has answered them.`
  }
  const ending = ENDING_TEXT[h?.ending ?? 'closed']
  const reply =
    h?.replySent === true
      ? ' and its reply reached them'
      : h?.ending === 'delivered'
        ? ', but no reply to them is recorded as sent'
        : ''
  return `${ending}${reply}, ${minutes(card.minutes)} after the request.`
}

/** One plain sentence: what the reader does. */
export function handedToDo(card: HandedCard): string {
  if (card.kind === 'handed')
    return 'Nothing. You get another email when the workspace finishes it.'
  if (card.kind === 'handed_waiting' || failed(card.handover)) {
    return 'Someone needs to answer them. Give this email to an agent now.'
  }
  return 'Nothing.'
}

/** The agent's lines under DETAILS. */
export function handedDetailLines(card: HandedCard, at: string): string[] {
  const h = card.handover
  if (!h) return []
  const lane = h.lane ? `, lane ${h.lane}` : ''
  const lines = [`Hand-over: reason ${h.reason}${lane}${h.added ? ', added to an open row' : ''}.`]
  if (card.kind === 'handed') lines.push(`Handed: ${at} (${card.minutes} min after the request).`)
  if (card.kind === 'handed_waiting') {
    lines.push(
      `NO REPLY: checked ${at}. The workspace has not claimed the row, no row of the same thread is`,
      'being worked, and no reply has reached the requester. Check the workspace monitor',
      '(docs/handbook/ops-machine.md) and the row on the seat (ops-handoff).'
    )
  }
  if (card.kind === 'handed_done') {
    lines.push(
      `Ended: ${h.ending} at ${at}. Reply recorded as sent: ${h.replySent === true ? 'yes' : 'no'}.`
    )
  }
  return lines
}
