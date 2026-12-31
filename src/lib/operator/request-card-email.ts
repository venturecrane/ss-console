/**
 * The request-card email: what SMD ops reads for every request a person sends
 * an Operator seat (the card is parsed and ledgered in `request-card.ts`).
 *
 * Readable first (Captain, 2026-11-02: "when I get a message about a request,
 * it's something that I can actually consume"). The top of the email answers
 * three questions in plain words: who asked, what happened, what you need to do.
 * Then their words and the Operator's words (2026-10-27). Everything an agent
 * needs (tool names, task ids, card keys) sits under DETAILS at the bottom. Times
 * are Arizona time.
 *
 * ADR 0052 s5: the text here exists in the email and nowhere else; nothing in
 * this module writes D1.
 */

import { KIND_EMAIL_LABEL } from './work-kinds.generated'
import { nothingTakes } from './work-kind-takers.generated'
import {
  tasksQueued,
  UNPROVEN_WHY,
  type ActionClassName,
  type CouldNotCode,
  type RequestCard,
} from './request-card'
import {
  handedDetailLines,
  handedHappened,
  handedHeadline,
  handedToDo,
  isHandedKind,
} from './request-card-handed'

const SUBJECT_EXCERPT = 70

function subjectExcerpt(subject: string): string {
  if (subject.length === 0) return '(no subject)'
  return subject.length > SUBJECT_EXCERPT ? `${subject.slice(0, SUBJECT_EXCERPT - 3)}...` : subject
}

/** What a decline code says the reply told the requester, as a clause. */
const COULD_NOT_TEXT: Record<CouldNotCode, string> = {
  cannot_find: 'it could not find what they asked for',
  cannot_attach: 'it could not send or attach what they asked for',
  cannot_access: 'it could not open or reach what they asked about',
  cannot_complete: 'it could not do what they asked',
  not_permitted: 'it is not permitted to do what they asked',
  none_available: 'none of what they asked for was available',
  product_limit: "a limit of the Operator's own (a tool, a format, how it works)",
  looking_into: 'it is looking into it and will reply in the thread, so SMD owes the answer',
  other: 'it could not do what they asked',
}

function couldNotLines(card: RequestCard): string[] {
  if (!card.couldNot) return []
  return [
    `NOT FULFILLED: the reply told the requester ${COULD_NOT_TEXT[card.couldNot]} (${card.couldNot}).`,
    'The tool counts below can all be clean; the reply is what says it.',
  ]
}

/**
 * What a person calls a kind of work (the email_label column of
 * operator/contracts/work-kinds.yaml). An unknown kind reads as its own name.
 */
const KIND_WORDS: Readonly<Record<string, string>> = KIND_EMAIL_LABEL

function kindWords(card: RequestCard): string {
  const kind = card.task?.workKind
  return kind ? (KIND_WORDS[kind] ?? kind) : 'task'
}

/** The subject's first words: the outcome, so a cut-off subject still says it. */
function cardHeadline(card: RequestCard): string {
  if (isHandedKind(card.kind)) return handedHeadline(card)
  const declined = card.couldNot ? ', NOT FULFILLED' : ''
  switch (card.kind) {
    case 'replied':
      return `answered in ${card.minutes}m${declined}`
    case 'no_reply':
      return `NO REPLY after ${card.minutes}m`
    case 'job_done':
      return `${kindWords(card)} ${card.task?.state ?? 'ended'}`
    case 'lane_unproven':
      return newKindHeadline(card)
    case 'held_reply':
      return `REQUESTER WROTE on held ${kindWords(card)}`
    case 'followup':
      return `later reply${declined}`
  }
}

/** The words of a card about a task waiting on a kind SMD closed (its proof revoked), or that nothing takes. */
interface ClosedWords {
  head: string
  happened: string
  todo: string
  tail: string[]
}

/**
 * A queued task nothing takes (2026-12-27): no workspace takes its kind off the
 * seat and the seat has no run for it (`work-kind-takers.generated.ts`, from the
 * workspace's switched-on kinds and the seat's own commands). It never starts,
 * so the card says it needs a hand finish, whatever the seat's file says of the
 * kind: neither a proof run nor the workspace is coming.
 */
function handFinishWords(card: RequestCard): ClosedWords | null {
  const unproven = card.unproven
  if (card.kind !== 'lane_unproven' || !unproven?.heldTask || !nothingTakes(unproven.taskKind))
    return null
  const cause =
    unproven.why === 'unreadable'
      ? "The seat's switch file could not be read, so this request was not handed to the Document Deliverables System."
      : 'The request was queued on the seat and was not handed to the Document Deliverables System.'
  return {
    head: `Task needs a hand finish: ${unproven.taskKind}`,
    happened: 'They asked for a kind of task that nothing takes once it is queued on the seat.',
    todo: 'Give this email to an agent to finish the task by hand. It will not start by itself.',
    tail: [
      cause,
      'Nothing on the seat takes this queued task, nor does the Document Deliverables System, and repairing the switch file does not release it.',
      'Runbook: docs/runbooks/operator/work-kind-proof.md, "A task nothing takes".',
    ],
  }
}

/**
 * A task waiting on a kind whose proof SMD REVOKED on purpose (2026-12-07). The
 * revocation says who takes the kind now (`taken_by: workrunner`, explicit data,
 * never read from its why): then the card is the workspace's. Without it the
 * kind is closed on this seat and the card says so. Neither suggests the proof
 * run (re-opening a closed kind is a decision, not a command to paste), and
 * neither calls the kind new. Null for any other card. A task nothing takes is
 * `handFinishWords` whatever its revocation says.
 */
function closedWords(card: RequestCard): ClosedWords | null {
  const handFinish = handFinishWords(card)
  if (handFinish) return handFinish
  const unproven = card.unproven
  if (card.kind !== 'lane_unproven' || unproven?.why !== 'revoked' || !unproven.heldTask)
    return null
  if (unproven.revokedTakenBy === 'workrunner') {
    return {
      head: `Task waiting for the Document Deliverables System: ${unproven.taskKind}`,
      happened:
        'They asked for a kind of task the Document Deliverables System does. The task is waiting for it.',
      todo: 'Nothing yet. If it is still waiting after 30 minutes, give this email to an agent.',
      tail: [
        'The Document Deliverables System picks it up from the seat and replies in the thread.',
        `If it is still waiting after 30 minutes, look on the ops workspace: ${WORKSPACE_PAGE}.`,
      ],
    }
  }
  return {
    head: `Task waiting: this kind is closed on this seat: ${unproven.taskKind}`,
    happened: 'They asked for a kind of task that is closed on this seat. The task is waiting.',
    todo: 'Give this email to an agent.',
    tail: [
      'Nothing on the seat takes this kind while it is closed. Re-opening it is a decision for SMD.',
    ],
  }
}

/** A lane_unproven card's headline: a closed kind's wait, or a new kind of ask. */
function newKindHeadline(card: RequestCard): string {
  const closed = closedWords(card)
  if (closed) return closed.head
  return card.unproven?.heldTask
    ? `NEW KIND OF ASK, task waiting: ${card.unproven.taskKind}`
    : `NEW KIND OF ASK, first use: ${card.unproven?.taskKind ?? 'unknown'}`
}

/** Where to look when a task the workspace takes is still waiting. */
const WORKSPACE_PAGE =
  'docs/handbook/ops-machine.md, "Document requests the workspace finishes by itself"'

/** "Chris Price" when the firm authored a name, else the address. */
function askedBy(card: RequestCard): string {
  return card.whoName ?? card.who
}

/**
 * A card that says a firm person was left waiting: the reply told them the
 * Operator could not do what they asked (any could-not code, including the
 * "Let me look into that. I'll reply in this thread." promise). On 2026-11-25
 * such a card reached team@ only, among the routine cards, and nobody acted for
 * 19 hours; this card also goes to the Captain. A reply to SMD's own address is
 * SMD writing in, not a client waiting.
 */
export function cardLeavesClientWaiting(card: RequestCard): boolean {
  if (card.kind !== 'replied' && card.kind !== 'followup') return false
  if (!card.couldNot) return false
  return !/@smd\.services>?$/i.test(card.who.trim())
}

export function cardSubject(slug: string, card: RequestCard): string {
  if (cardLeavesClientWaiting(card)) {
    // Leads with the wait, so it stands apart from the routine cards in a list.
    return `Client waiting: ${slug}: ${askedBy(card)} asked: ${subjectExcerpt(card.subject)}`
  }
  return `[SMD Ops] ${slug}: ${cardHeadline(card)}: ${askedBy(card)}: ${subjectExcerpt(card.subject)}`
}

/** A wait as a person says it. "1910 minutes" was the first live email, 2026-11-02. */
export function minutes(n: number): string {
  const unit = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`
  if (n < 90) return unit(n, 'minute')
  if (n < 48 * 60) return unit(Math.round(n / 60), 'hour')
  return unit(Math.round(n / (24 * 60)), 'day')
}

/** One plain sentence: what happened. */
function whatHappened(card: RequestCard): string {
  if (isHandedKind(card.kind)) return handedHappened(card, minutes)
  const told = card.couldNot ? ` and told them ${COULD_NOT_TEXT[card.couldNot]}` : ''
  switch (card.kind) {
    case 'replied':
      return `The Operator answered in ${minutes(card.minutes)}${told}.`
    case 'no_reply':
      return `Nothing has answered them after ${minutes(card.minutes)}.`
    case 'job_done': {
      const state = card.task?.state
      if (state === 'delivered') return `The ${kindWords(card)} was delivered.`
      if (state === 'held') return `The ${kindWords(card)} is held and has not been delivered.`
      return `The ${kindWords(card)} failed and has not been delivered.`
    }
    case 'lane_unproven':
      return closedWords(card)?.happened ?? neverDone(card)
    case 'held_reply':
      return `They wrote again about a ${kindWords(card)} that is held.`
    case 'followup':
      return `The Operator sent another reply, ${minutes(card.minutes)} after the request${told}.`
  }
}

/** One plain sentence: what the reader does. "Nothing." is a real answer. */
function whatToDo(card: RequestCard): string {
  if (isHandedKind(card.kind)) return handedToDo(card)
  const handOff =
    'Read the reply below, then answer them or give this email to an agent to finish it.'
  switch (card.kind) {
    case 'replied':
    case 'followup':
      return card.couldNot ? handOff : 'Nothing.'
    case 'no_reply':
      return 'Someone needs to answer them. Give this email to an agent now.'
    case 'job_done':
      return card.task?.state === 'delivered'
        ? 'Nothing.'
        : 'Give this email to an agent to find out why, and decide what they are told.'
    case 'lane_unproven':
      return (
        closedWords(card)?.todo ??
        (card.unproven?.heldTask
          ? 'Nothing yet. An agent tests this kind of task, then you accept or decline it.'
          : "Nothing yet. An agent checks the Operator's answer.")
      )
    case 'held_reply':
      return 'Read what they wrote. If it answers the hold, give this email to an agent to resume the task.'
  }
}

/**
 * What a held_reply card asks of SMD. The Operator has already answered the
 * requester in plain words and cannot act on a held task (no email talks a seat
 * past a hold); the person reading this email is the one who records the
 * decision on the seat.
 */
function heldReplyLines(card: RequestCard): string[] {
  const task = card.task
  const reason = task?.reason ? ` (${task.reason})` : ''
  const id = task?.id ? ` ${task.id}` : ''
  return [
    `Written: ${phoenixTime(card.eventAt)} (${card.minutes} min after the request it answers)`,
    `Task: ${task?.workKind ?? 'unknown'}${id} is HELD${reason}.`,
    'The requester wrote again in the thread of a request whose task is held. If the hold',
    "was the firm's question, their words above are its answer: read them, record the",
    'decision on the seat, and resume the task. The Operator has acknowledged the message',
    'and will not act on it; nothing goes to the requester until the task delivers.',
  ]
}

const UNPROVEN_WHY_TEXT: Record<(typeof UNPROVEN_WHY)[number], string> = {
  never_proven: 'it has never been proven on this seat',
  revoked: 'its proof was revoked',
  unreadable:
    "the seat could not read its record of proven kinds (see the seat's work-kind-proof status)",
}

/** What happened on a never-proven kind's card, as it always read. */
function neverDone(card: RequestCard): string {
  return card.unproven?.heldTask
    ? 'They asked for a kind of task this seat has never done. The task is waiting.'
    : 'They asked for something this seat has never done. The Operator answered it directly.'
}

function taskLine(card: RequestCard, unproven: NonNullable<RequestCard['unproven']>): string {
  return `Task: ${unproven.heldTask} (${unproven.taskKind}), matter ${card.matter ?? 'not named on the card'}.`
}

/** A revoked kind's task: the task, when and why the route closed, who takes it or not. */
function closedLines(card: RequestCard, closed: ClosedWords): string[] {
  const unproven = card.unproven
  if (!unproven) return []
  const when = unproven.revokedAt ? ` on ${unproven.revokedAt.slice(0, 10)}` : ''
  const why = unproven.revokedWhy ? ` ("${unproven.revokedWhy}")` : ''
  return [
    taskLine(card, unproven),
    `The seat's older route for this kind was closed${when}${why}.`,
    ...closed.tail,
  ]
}

function newKindLines(slug: string, card: RequestCard): string[] {
  const unproven = card.unproven
  if (!unproven) return []
  const handFinish = handFinishWords(card)
  if (handFinish) {
    // Never the revocation's own why: it may still say the workspace takes the kind.
    return [
      taskLine(card, unproven),
      ...handFinish.tail,
      `When it is finished, withdraw the queued task: operator/bin/work-kind-proof.sh ${slug} withdraw ${unproven.workKind ?? '<kind>'} ${unproven.heldTask} --by <you> --why "<reason>"`,
    ]
  }
  const closed = closedWords(card)
  if (closed) return closedLines(card, closed)
  const head = `Kind: ${unproven.taskKind} is not proven on this seat: ${UNPROVEN_WHY_TEXT[unproven.why]}.`
  if (!unproven.heldTask) {
    return [
      head,
      'An in-turn ask: the Operator answered it in the turn (nothing is held). Read that answer',
      "on this request's first-reply card; once it is right, add the skill to the seat's",
      'kind-proofs.yaml with its evidence.',
    ]
  }
  return [
    head,
    `The ${unproven.workKind} task ${unproven.heldTask} is QUEUED and will not run until the kind is proven.`,
    'The requester has the acknowledgement the Operator already sent; nothing more goes out.',
    `Prove it: operator/bin/work-kind-proof.sh ${slug} dry-run ${unproven.heldTask} --wait 3600`,
    'Runbook: docs/runbooks/operator/work-kind-proof.md',
  ]
}

function outcomeLines(card: RequestCard): string[] {
  const at = phoenixTime(card.eventAt)
  if (isHandedKind(card.kind)) return handedDetailLines(card, at)
  switch (card.kind) {
    case 'replied':
      return [`First reply: ${at} (${card.minutes} min after the request)`]
    case 'no_reply':
      return [
        `NO REPLY: nothing has answered this request after ${card.minutes} min (checked ${at}).`,
        'No reply went out, no queued task claims it, and the seat is not holding a reply for it.',
      ]
    case 'job_done': {
      const task = card.task
      const reason = task?.reason ? ` (${task.reason})` : ''
      return [
        `Task: ${task?.workKind ?? 'unknown'} ${task?.state ?? 'ended'}${reason} at ${at}, ${card.minutes} min after the request`,
      ]
    }
    case 'lane_unproven':
      return [`Noticed: ${at} (${card.minutes} min after the request)`]
    case 'held_reply':
      return heldReplyLines(card)
    case 'followup':
      return [
        `Later reply sent: ${at} (${card.minutes} min after the request)`,
        'The Operator sent this after the first reply was carded, or in answer to a message',
        'with no request on record. It is what the requester was told; read it before saying',
        'what they have or have not been told.',
      ]
  }
}

const PHOENIX = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/Phoenix',
  weekday: 'short',
  month: 'short',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
})

/** A card time in Arizona, which keeps MST all year: "Tue, Oct 27, 9:43 AM MST". */
export function phoenixTime(iso: string): string {
  const ms = Date.parse(iso)
  return Number.isNaN(ms) ? iso : `${PHOENIX.format(new Date(ms))} MST`
}

/** "Chris Price <chris@...>" when the firm authored a name, else the address alone. */
function requester(card: RequestCard): string {
  return card.whoName ? `${card.whoName} <${card.who}>` : card.who
}

/** Each line of a block, indented, so the message stands apart from the labels. */
function indented(text: string): string[] {
  return text.split('\n').map((line) => (line.length > 0 ? `  ${line}` : ''))
}

const SERVER_LABELS: Record<string, string> = {
  smokeball: 'Smokeball',
  msgraph: 'Microsoft 365',
  agentmail: 'Mailbox',
  clio: 'Clio',
  ga4: 'Google Analytics',
  wordpress: 'WordPress',
  youtube: 'YouTube',
  reference: 'Reference',
}

/**
 * A tool name as a reader says it: `mcp_msgraph_mail_create_draft` is
 * "Microsoft 365: mail create draft", `operations_request` is "operations
 * request". Mechanical and reversible on purpose: the raw name follows in
 * brackets, so nothing is renamed into a claim the tool does not make.
 */
export function toolLabel(tool: string): string {
  const mcp = /^mcp_([a-z0-9]+)_(.+)$/.exec(tool)
  const words = (s: string) => s.replace(/[_.:-]+/g, ' ').trim()
  if (mcp && SERVER_LABELS[mcp[1]]) return `${SERVER_LABELS[mcp[1]]}: ${words(mcp[2])}`
  return words(tool)
}

/** The headings the work is grouped under, in reading order. */
const ACTION_GROUPS: { heading: string; classes: readonly ActionClassName[] }[] = [
  {
    heading: 'Sent',
    classes: [
      'external_send',
      'external_send_internal',
      'external_send_client',
      'external_send_vendor',
      'external_send_as_staff',
    ],
  },
  { heading: 'Committed', classes: ['commitment'] },
  { heading: 'Deleted or irreversible', classes: ['destructive'] },
  { heading: 'Ran code', classes: ['code_execution'] },
  { heading: 'Recorded or drafted (nothing sent)', classes: ['internal_write'] },
  { heading: 'Looked up', classes: ['read'] },
  { heading: 'Not in the trust map', classes: ['refused', 'unmapped'] },
]

/** What the Operator did, grouped by what each tool can do; [] when nothing ran. */
function actionLines(card: RequestCard): string[] {
  const queued = tasksQueued(card.tools)
  const lines: string[] = []
  if (card.actions) {
    for (const group of ACTION_GROUPS) {
      const inGroup = card.actions.filter((a) => group.classes.includes(a.actionClass))
      if (inGroup.length === 0) continue
      lines.push(`${group.heading}:`)
      for (const a of inGroup) {
        const times = a.count > 1 ? ` x${a.count}` : ''
        lines.push(`  - ${toolLabel(a.tool)}${times} [${a.tool}]`)
      }
    }
  } else if (card.tools.length > 0) {
    lines.push(`Tools run (${card.tools.length}): ${card.tools.join(', ')}`)
  }
  if (queued) lines.push(`Started a task: ${queued.split(',').join(', ')}`)
  return lines
}

/** The agent's half of the email, below the fold. */
function detailLines(slug: string, card: RequestCard): string[] {
  const lines = [
    `Seat: ${slug}. From: ${requester(card)}. Received ${phoenixTime(card.receivedAt)}.`,
    ...couldNotLines(card),
    ...outcomeLines(card),
    ...newKindLines(slug, card),
  ]
  // Only when the seat named one. "Matter: none named" is law-firm vocabulary
  // and read as noise on every non-legal seat (Brokery, 2026-10-16).
  if (card.matter) lines.push(`Matter: ${card.matter}`)
  if (card.kind === 'lane_unproven') {
    // The seat builds this card with no tools and zero counts by construction
    // (overlay shared/request_cards.py _work_kind_card), so tallies here would read
    // as "did nothing". On 2026-10-30 a first-use card said "No tools ran" and
    // "Replies sent: 0" for a mail bundle the Operator had filed 8 letters from.
    lines.push(
      "Not counted on this card. The request's first-reply card carries the Operator's reply",
      'and every tool it ran.'
    )
  } else if (isHandedKind(card.kind)) {
    // The seat sends these cards with no tools and zero counts by construction
    // (overlay shared/handed_cards.py), so tallies here would read as "did nothing".
    lines.push("The Document Deliverables System's own work is not counted on this card.")
  } else {
    const did = actionLines(card)
    lines.push(...(did.length > 0 ? did : ['No tools ran for this card.']))
    lines.push(`Replies sent: ${card.replies}. Refused: ${card.refused}. Failed: ${card.failed}.`)
  }
  lines.push(`Card: ${card.cardKey}`, 'List recent requests from a terminal: .claude/bin/requests')
  return lines
}

/**
 * The plain-text body. SMD ops only; this text never reaches a client or D1.
 * A card from a seat that predates the full texts falls back to the openings.
 */
/** What a withheld card's subject reads, and what its word sections say. */
export const WITHHELD_SUBJECT = '(words not sent by this seat)'
const WITHHELD_WORDS = '  (this seat does not send the words of requests or replies)'

/**
 * The card with every word field emptied: who, what happened, the counts and
 * the keys stay. Applied when the card says the seat withheld its text, or the
 * seat's projected config says it should have (`escalation.request_card_text:
 * false`), so a seat that posts words it should not have still sends none.
 */
export function withholdCardText(card: RequestCard): RequestCard {
  return {
    ...card,
    subject: card.subject === '(no request on record)' ? card.subject : WITHHELD_SUBJECT,
    requestText: null,
    requestOpening: null,
    replyText: null,
    replyOpening: null,
    matter: null,
    textWithheld: true,
  }
}

/** False only when a projected `escalation_json` says `request_card_text: false`. */
export function seatSendsCardText(escalationJson: string | null | undefined): boolean {
  if (!escalationJson) return true
  try {
    const block: unknown = JSON.parse(escalationJson)
    if (typeof block !== 'object' || block === null) return true
    return (block as Record<string, unknown>).request_card_text !== false
  } catch {
    return true
  }
}

export function cardText(slug: string, card: RequestCard): string {
  if (card.textWithheld) return withheldCardText(slug, card)
  const asked = card.requestText ?? card.requestOpening
  const answer = card.replyText ?? card.replyOpening
  const lines = [
    `WHO: ${askedBy(card)}, ${phoenixTime(card.receivedAt)}`,
    `WHAT HAPPENED: ${whatHappened(card)}`,
    `WHAT YOU NEED TO DO: ${whatToDo(card)}`,
    '',
    // A held_reply card is about a LATER message on a held task, not the ask.
    card.kind === 'held_reply' ? 'WHAT THEY WROTE' : 'WHAT THEY ASKED',
    `  Subject: ${card.subject.length > 0 ? card.subject : '(no subject)'}`,
  ]
  if (asked) lines.push('', ...indented(asked))
  else if (card.kind === 'held_reply') lines.push('  (no words in the message)')
  else lines.push('  (the seat did not record the words of this message)')
  if (answer) {
    // A no_reply card's words are the turn's own note of what is left: nobody was sent them.
    const heading =
      card.kind === 'no_reply' ? "THE OPERATOR'S NOTE (not sent)" : 'WHAT THE OPERATOR SAID'
    lines.push('', heading, ...indented(answer))
  } else if (card.kind === 'replied' || card.kind === 'followup') {
    lines.push('', 'WHAT THE OPERATOR SAID', '  (the seat did not record the words of this reply)')
  }
  lines.push('', '---', 'DETAILS, for the agent who picks this up', ...detailLines(slug, card), '')
  return lines.join('\n')
}

/** The body of a card whose seat sends no words: who, what happened, details. */
function withheldCardText(slug: string, card: RequestCard): string {
  return [
    `WHO: ${askedBy(card)}, ${phoenixTime(card.receivedAt)}`,
    `WHAT HAPPENED: ${whatHappened(card)}`,
    `WHAT YOU NEED TO DO: ${whatToDo(card)}`,
    '',
    card.kind === 'held_reply' ? 'WHAT THEY WROTE' : 'WHAT THEY ASKED',
    WITHHELD_WORDS,
    '',
    '---',
    'DETAILS, for the agent who picks this up',
    ...detailLines(slug, card),
    '',
  ].join('\n')
}

export interface CardMailEnv {
  RESEND_API_KEY?: string
  ALERT_TO_EMAIL?: string
  ALERT_FROM_EMAIL?: string
  /** Where a card that leaves a client waiting also goes; defaults to the Captain. */
  CAPTAIN_ALERT_EMAIL?: string
}

const DEFAULT_TO = 'team@smd.services'
const DEFAULT_FROM = 'SMD Services Ops <team@smd.services>'
const DEFAULT_CAPTAIN = 'scott@smd.services'

/** team@ for every card; the Captain as well when a client is left waiting. */
export function cardRecipients(mailEnv: CardMailEnv, card: RequestCard): string[] {
  const team = mailEnv.ALERT_TO_EMAIL || DEFAULT_TO
  if (!cardLeavesClientWaiting(card)) return [team]
  const captain = mailEnv.CAPTAIN_ALERT_EMAIL || DEFAULT_CAPTAIN
  return captain === team ? [team] : [team, captain]
}

/**
 * Send one card. `Idempotency-Key` is `<slug>:<card_key>`, so two racing
 * retries of the same card are one email at Resend. No key configured is a
 * failure, not a dev-mode success: a card reported sent that never left would
 * be the silent loss this table exists to prevent.
 */
export async function sendCardEmail(
  mailEnv: CardMailEnv,
  slug: string,
  card: RequestCard
): Promise<{ ok: boolean; detail?: string }> {
  if (!mailEnv.RESEND_API_KEY) return { ok: false, detail: 'RESEND_API_KEY unset' }
  try {
    const resp = await fetch('https://api.resend.com/emails', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${mailEnv.RESEND_API_KEY}`,
        'Content-Type': 'application/json',
        'Idempotency-Key': `${slug}:${card.cardKey}`,
      },
      body: JSON.stringify({
        from: mailEnv.ALERT_FROM_EMAIL || DEFAULT_FROM,
        to: cardRecipients(mailEnv, card),
        subject: cardSubject(slug, card),
        text: cardText(slug, card),
      }),
    })
    if (!resp.ok) return { ok: false, detail: `resend ${resp.status}` }
    return { ok: true }
  } catch (err) {
    return { ok: false, detail: err instanceof Error ? err.message : String(err) }
  }
}
