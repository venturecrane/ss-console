/**
 * The one place that knows a seat's words by two names: its request cards', and its page credits'.
 *
 * The Product Definition calls a piece of work a task; a seat says so on its
 * cards once its image is released, and the others keep the old words. Here a
 * card's fields take the new names, which everything past this file reads. Its
 * kind and its key are what the table already stores and stay in the old words,
 * so one request event is one card however it is said: a seat that sends a card again after its release gets "duplicate", and
 * SMD gets one email, not two.
 *
 * The table's own check allows both names of the two kinds (migration 0161).
 */

type Fields = Record<string, unknown>
type Names = Readonly<Record<string, string>>

/** The word said (left) and the one read past this file (right). */
const KINDS: Names = { task_done: 'job_done', task_for_workspace: 'lane_unproven' }
const REASONS: Names = { job_stopped: 'task_stopped' }
const BODY: Names = { job: 'task', lane: 'work_kind', handover: 'handed' }
const IN_TASK: Names = { lane: 'work_kind' }
const IN_WORK_KIND: Names = { job_lane: 'task_work_kind', held_job: 'held_task' }
const IN_HANDED: Names = { lane: 'work_kind' }
const IN_CREDIT: Names = { job_id: 'task_id' }

/** A card key is `<request hash>:<kind>` and, for some kinds, more after another colon. */
const KEY_RE = /^([0-9a-f]{64}:)(task_done|task_for_workspace)(?=:|$)/

/** `v` with each field said by another name given as the known one. A field already there under its known name stands. */
function named(v: Fields, names: Names): Fields {
  const out = { ...v }
  for (const [said, known] of Object.entries(names)) {
    if (said in out && !(known in out)) out[known] = out[said]
    delete out[said]
  }
  return out
}

function isFields(v: unknown): v is Fields {
  return typeof v === 'object' && v !== null && !Array.isArray(v)
}

function word(v: unknown, words: Names): unknown {
  return typeof v === 'string' && Object.hasOwn(words, v) ? words[v] : v
}

/** One of SMD's page credits in the words its reader knows. */
export function withKnownCreditNames(sent: Fields): Fields {
  return named(sent, IN_CREDIT)
}

/** The card's body in the words the parser knows. A body already in them comes back the same. */
export function withKnownCardNames(sent: Fields): Fields {
  const body = named(sent, BODY)
  body.kind = word(body.kind, KINDS)
  if (typeof body.card_key === 'string') {
    body.card_key = body.card_key.replace(
      KEY_RE,
      (_all, hash: string, kind: string) => hash + KINDS[kind]
    )
  }
  if (isFields(body.task)) body.task = named(body.task, IN_TASK)
  if (isFields(body.work_kind)) body.work_kind = named(body.work_kind, IN_WORK_KIND)
  if (isFields(body.handed)) {
    const handed = named(body.handed, IN_HANDED)
    body.handed = { ...handed, reason: word(handed.reason, REASONS) }
  }
  return body
}
