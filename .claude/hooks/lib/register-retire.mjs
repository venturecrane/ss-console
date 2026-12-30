/**
 * The Captain acts that take a captured row OFF its path to `verified`:
 * `cancel` (the client released the promise) and `reopen` (a recorded delivery
 * did not hold). Split out of register.mjs on 2026-10-13, when `reopen` would
 * have pushed that file past the 500-line ceiling; register.mjs dispatches here
 * and passes its shared helpers in, so there is no import cycle.
 *
 * `register reopen`: `deliver` moves a captured row to `delivered` on a sent
 * email. Found 2026-10-13: a delivered draft was withdrawn after it went out,
 * and the row had no way back. `cancel` refuses from `delivered` (a kept
 * promise cannot be released), and the nightly reconcile would have certified
 * it `verified`. The state machine already allows `delivered -> active`; reopen
 * is the command for that one edge and no other. Same evidence discipline as
 * `cancel`: the email is cited by sender, date sent and subject, it cannot be the
 * email that made the promise, and a quote from it is required. A Captain act:
 * the CLI does not decide a delivery failed, it records the email that shows
 * it did. After a reopen the row is owed work again; `cancel` it if the
 * client's email also released it.
 */

import {
  markAwaitingExternal,
  markCancelledAttested,
  markReopenedAttested,
  markRetired,
} from '../../../src/lib/db/obligation-capture.ts'
import {
  explainRefusal,
  validateAwait,
  validateCancellation,
  validateReopen,
  validateRetire,
} from './register-close.mjs'
import { emailRef } from './register-grounding.mjs'

/** The first line of a failure, which is the line that says why. */
function firstLine(err) {
  return String(err?.message ?? err).split('\n')[0]
}

// ------------------------------------------------------------------- cancel

/** Write the cancellation through the module, which guards the state and reads it back. */
async function recordCancellation(db, row, email) {
  let write
  try {
    write = await markCancelledAttested(db, {
      obligationId: row.obligation_id,
      fromState: row.state,
      surface: 'email',
      locator: email.ref,
      disposition: `client withdrew the ask: ${email.ref}`,
    })
  } catch (err) {
    return { ok: false, error: `the write failed (${firstLine(err)})` }
  }
  if (write.ok) return { ok: true }
  if (write.error === 'illegal_transition') {
    return { ok: false, error: `the register refuses ${row.state} -> cancelled` }
  }
  const reads = write.reads ? `"${write.reads}"` : 'unreadable'
  return { ok: false, error: `the write did not land: row ${row.obligation_id} reads ${reads}` }
}

/**
 * Retire a captured obligation the client withdrew, citing the client's
 * email that withdrew it.
 *
 * `deliver` closes a promise that was kept; this closes one that was released.
 * Without it a withdrawn ask sat `open` until the age ladder called it
 * critical, and the only ways out were a reconciler that refuses captured rows
 * or a hand-written UPDATE nobody could audit (found
 * 2026-09-28). Same evidence discipline as `deliver`: the email is cited by
 * sender, date sent and subject, it cannot be the email that made the promise,
 * and a quote from it is required. The row goes to `cancelled` with a
 * disposition that names the client's email; it never passes through
 * `delivered`. A Captain
 * act: the CLI does not decide a promise is released, it records that the
 * client said so.
 */
export async function cmdCancel(args, cli) {
  const absent = ['client', 'key', 'quote'].find((field) => !args[field])
  if (absent) {
    console.error(`register: --${absent} is required`)
    cli.usage()
    return 1
  }
  const found = await cli.findOpenRow(args)
  if (!found.ok) {
    if (found.error === 'ambiguous_key') explainRefusal(found, args)
    else console.error(`register: ${found.error}`)
    return 1
  }
  const row = found.row
  const email = emailRef(args)
  const check = validateCancellation(row, email, args.quote)
  if (!check.ok) {
    explainRefusal(check, args)
    return 1
  }
  const recorded = await recordCancellation(cli.registerDb(), row, email)
  if (!recorded.ok) {
    console.error(`register: ${recorded.error}`)
    return 1
  }
  cli.journalAppend({
    ts: new Date().toISOString(),
    kind: 'cancelled',
    client: args.client,
    key: row.stable_key,
    obligation_id: row.obligation_id,
    evidence: email.ref,
    quote: args.quote,
    session: cli.sessionId(),
    synced: true,
  })
  console.log(`register: cancelled ${row.customer_slug}/${row.kind}/${row.stable_key}`)
  console.log(`  the client withdrew it: ${email.ref}`)
  return 0
}

// ------------------------------------------------------------------- reopen


/** Write the reopening through the module, which guards the state and reads it back. */
async function recordReopen(db, row, email, why) {
  let write
  try {
    write = await markReopenedAttested(db, {
      obligationId: row.obligation_id,
      fromState: row.state,
      disposition: `delivery reopened: ${why.trim()} (${email.ref})`,
    })
  } catch (err) {
    return { ok: false, error: `the write failed (${firstLine(err)})` }
  }
  if (write.ok) return { ok: true }
  if (write.error === 'illegal_transition') {
    return { ok: false, error: `the register refuses ${row.state} -> active` }
  }
  const reads = write.reads ? `"${write.reads}"` : 'unreadable'
  return { ok: false, error: `the write did not land: row ${row.obligation_id} reads ${reads}` }
}

/**
 * @param {object} args parsed CLI flags
 * @param {object} cli  { findOpenRow, registerDb, journalAppend, sessionId, usage }
 */
export async function cmdReopen(args, cli) {
  const absent = ['client', 'key', 'quote', 'why'].find((field) => !args[field])
  if (absent) {
    console.error(`register: --${absent} is required`)
    cli.usage()
    return 1
  }
  const found = await cli.findOpenRow(args)
  if (!found.ok) {
    if (found.error === 'ambiguous_key') explainRefusal(found, args)
    else console.error(`register: ${found.error}`)
    return 1
  }
  const row = found.row
  const email = emailRef(args)
  const check = validateReopen(row, email, args.quote, args.why)
  if (!check.ok) {
    explainRefusal(check, args)
    return 1
  }
  const recorded = await recordReopen(cli.registerDb(), row, email, String(args.why))
  if (!recorded.ok) {
    console.error(`register: ${recorded.error}`)
    return 1
  }
  cli.journalAppend({
    ts: new Date().toISOString(),
    kind: 'reopened',
    client: args.client,
    key: row.stable_key,
    obligation_id: row.obligation_id,
    evidence: email.ref,
    quote: args.quote,
    why: args.why,
    session: cli.sessionId(),
    synced: true,
  })
  console.log(`register: reopened ${row.customer_slug}/${row.kind}/${row.stable_key}`)
  console.log(`  the delivery did not hold: ${email.ref}`)
  console.log('  the row is active (owed) again; cancel it if the client also released it.')
  return 0
}

// ------------------------------------------------------------ retire, await

/** Write a state-plus-disposition move through `mark`, and say why it failed if it did. */
async function recordMove(mark, db, row, disposition, to) {
  let write
  try {
    write = await mark(db, { obligationId: row.obligation_id, fromState: row.state, disposition })
  } catch (err) {
    return { ok: false, error: `the write failed (${firstLine(err)})` }
  }
  if (write.ok) return { ok: true }
  if (write.error === 'illegal_transition') {
    return { ok: false, error: `the register refuses ${row.state} -> ${to}` }
  }
  const reads = write.reads ? `"${write.reads}"` : 'unreadable'
  return { ok: false, error: `the write did not land: row ${row.obligation_id} reads ${reads}` }
}

/** The one row a client's key names, or null after printing why there is not one. */
async function resolveRow(args, cli, required) {
  const absent = required.find((field) => !args[field])
  if (absent) {
    console.error(`register: --${absent} is required`)
    cli.usage()
    return null
  }
  const found = await cli.findOpenRow(args)
  if (!found.ok) {
    if (found.error === 'ambiguous_key') explainRefusal(found, args)
    else console.error(`register: ${found.error}`)
    return null
  }
  return { row: found.row }
}

/**
 * `register retire`: the row was NEVER an obligation (-> void).
 *
 * Found 2026-10-20: two A&P rows were a contract term (the monthly page
 * allowance, which every chronology task's pre-flight already checks) and a
 * scheduled routine (which work-health already grades per run). Neither was
 * work owed, neither could honestly be delivered or cancelled, and both paged
 * the ops inbox daily as "open with no due date". The reason is required and
 * stored as the disposition; the act is journaled like every other transition.
 * A Captain act: the CLI records the call, it does not make it.
 */
export async function cmdRetire(args, cli) {
  const resolved = await resolveRow(args, cli, ['client', 'key', 'why'])
  if (!resolved) return 1
  const { row } = resolved
  const check = validateRetire(row, args.why)
  if (!check.ok) {
    explainRefusal(check, args)
    return 1
  }
  const why = String(args.why).trim()
  const disposition = `retired, never an obligation: ${why}`
  const recorded = await recordMove(markRetired, cli.registerDb(), row, disposition, 'void')
  if (!recorded.ok) {
    console.error(`register: ${recorded.error}`)
    return 1
  }
  cli.journalAppend({
    ts: new Date().toISOString(),
    kind: 'retired',
    client: args.client,
    key: row.stable_key,
    obligation_id: row.obligation_id,
    why,
    session: cli.sessionId(),
    synced: true,
  })
  console.log(`register: retired ${row.customer_slug}/${row.kind}/${row.stable_key} (void)`)
  console.log(`  never an obligation: ${why}`)
  return 0
}

/**
 * `register await`: the next step is someone else's (-> awaiting_external).
 *
 * The state existed from day one and nothing could put a row in it but a
 * hand-written UPDATE, so a quote waiting on the client's answers aged into a
 * daily alert about our own lateness. The evidence is an email whose
 * quote says whose move it is; the disposition stores its reference and that
 * quote. `deliver` still works from this state.
 */
export async function cmdAwait(args, cli) {
  const resolved = await resolveRow(args, cli, ['client', 'key', 'quote'])
  if (!resolved) return 1
  const { row } = resolved
  const email = emailRef(args)
  const check = validateAwait(row, email, args.quote)
  if (!check.ok) {
    explainRefusal(check, args)
    return 1
  }
  const disposition = `awaiting external: "${String(args.quote).trim()}" (${email.ref})`
  const to = 'awaiting_external'
  const recorded = await recordMove(markAwaitingExternal, cli.registerDb(), row, disposition, to)
  if (!recorded.ok) {
    console.error(`register: ${recorded.error}`)
    return 1
  }
  cli.journalAppend({
    ts: new Date().toISOString(),
    kind: 'awaiting_external',
    client: args.client,
    key: row.stable_key,
    obligation_id: row.obligation_id,
    evidence: email.ref,
    quote: args.quote,
    session: cli.sessionId(),
    synced: true,
  })
  console.log(`register: ${row.customer_slug}/${row.kind}/${row.stable_key} is awaiting_external`)
  console.log(`  evidence ${email.ref}`)
  return 0
}
