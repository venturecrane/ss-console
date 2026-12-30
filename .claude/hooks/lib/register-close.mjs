/**
 * The evidence half of the register: how a captured row LEAVES the list.
 *
 * `deliver` closes a promise that was kept; `cancel` retires one the client
 * released. Both cite an email by sender, date sent and subject, refuse the
 * email that made the promise, and require a quote from it. Split out of
 * register.mjs on 2026-09-28 when `cancel`
 * pushed that file past the 500-line ceiling; register.mjs re-exports these
 * so callers and tests keep one import surface.
 */

import { MIN_QUOTE_WORDS, checkQuoteLength, normalize } from './register-grounding.mjs'

// ------------------------------------------------------------------ deliver

/**
 * The states a row can be delivered FROM. Mirrors the `delivered` edges in
 * VALID_TRANSITIONS (src/lib/db/obligations.ts); tests/register-deliver.test.ts
 * pins the two lists equal, and markDeliveredAttested re-checks the edge.
 */
export const DELIVERABLE_FROM = ['open', 'active', 'awaiting_external']

/**
 * The evidence gate `deliver`, `cancel`, `reopen` and `await` share: a full
 * email reference, a quote long enough to bind it to this row, and not the email
 * that MADE the promise (unless the caller allows it).
 *
 * The quote is not compared to the email. The email is in the mailbox and this
 * code cannot open it, so the session that read it is what vouches for the words.
 * A row recorded before 2026-12-30 names a letter file as its promise; it never
 * equals an email reference, so for those rows the promise check cannot fire.
 */
function checkEvidence(row, email, quote, { promiseAllowed = false } = {}) {
  if (!email.ok) return email
  if (!promiseAllowed && normalize(row.source_ref) === normalize(email.ref)) {
    return { ok: false, error: 'evidence_is_the_promise' }
  }
  return checkQuoteLength(quote ?? '')
}

/**
 * Validate a delivery. Pure over its inputs: the row and the email reference
 * are passed in, so every refusal is testable without a database.
 *
 * What it refuses, and why each is a real failure rather than pedantry:
 *   - an IMPORTED row: those close from their own source (the issue, the
 *     alert, the change request) on the nightly run. A hand-marked delivery
 *     would be a second opinion that can disagree with the source.
 *   - the PROMISE cited as the DELIVERY: the email that said "we will" cannot
 *     be the proof that we did. The easiest wrong evidence to reach for, since
 *     it is already sitting in the row.
 *   - an email with no sender, date or subject, or a quote of a few words:
 *     neither says which email kept THIS promise.
 */
export function validateDelivery(row, email, quote) {
  if (!row) return { ok: false, error: 'no_such_obligation' }
  if (row.origin !== 'captured') return { ok: false, error: 'imported_rows_close_from_their_source' }
  if (!DELIVERABLE_FROM.includes(row.state)) {
    return { ok: false, error: 'not_deliverable_from_state', state: row.state }
  }
  return checkEvidence(row, email, quote)
}

// ------------------------------------------------------------------- cancel

/**
 * The states a row can be cancelled FROM. Mirrors the `cancelled` edges in
 * VALID_TRANSITIONS; tests/register-cancel.test.ts pins the two lists equal.
 * `parked` is here and not in DELIVERABLE_FROM on purpose: a stalled promise
 * can still be released by the client, but it cannot have been kept.
 */
export const CANCELLABLE_FROM = ['open', 'active', 'awaiting_external', 'parked']

/**
 * Validate a cancellation. Same shape as validateDelivery, and the same gate
 * against the same wrong evidence: an imported row (its source withdraws it on
 * the nightly run), a row already settled, and the email that MADE the promise
 * offered as the email that released it. The evidence here is the CLIENT's
 * email withdrawing the ask; our
 * own decision to drop a promise is not a cancellation and has no command.
 */
export function validateCancellation(row, email, quote) {
  if (!row) return { ok: false, error: 'no_such_obligation' }
  if (row.origin !== 'captured') return { ok: false, error: 'imported_rows_close_from_their_source' }
  if (!CANCELLABLE_FROM.includes(row.state)) {
    return { ok: false, error: 'not_cancellable_from_state', state: row.state }
  }
  return checkEvidence(row, email, quote)
}

// ------------------------------------------------------------------- reopen

/**
 * The ONE state a row can be reopened from. VALID_TRANSITIONS lets `delivered`
 * go back to `active`, and nothing else is a reopening: `verified` and `closed`
 * have their own exits (`parked`, `open`), and every working state is already
 * open. tests/register-reopen.test.ts walks every state to prove the rest are
 * refused.
 */
export const REOPENABLE_FROM = ['delivered']

/**
 * Validate a reopening: a recorded delivery that turned out not to be one.
 * Same gate as cancellation -- a captured row, the right state, an email
 * that is not the promise, and a quote from it -- plus a stated reason,
 * because "reopened" with no why is a row nobody can audit.
 */
export function validateReopen(row, email, quote, why) {
  if (!row) return { ok: false, error: 'no_such_obligation' }
  if (row.origin !== 'captured') return { ok: false, error: 'imported_rows_close_from_their_source' }
  if (!REOPENABLE_FROM.includes(row.state)) {
    return { ok: false, error: 'not_reopenable_from_state', state: row.state }
  }
  if (!String(why ?? '').trim()) return { ok: false, error: 'reopen_needs_a_reason' }
  return checkEvidence(row, email, quote)
}

// ------------------------------------------------------------------- retire

/**
 * The states a row can be retired FROM. Mirrors the `void` edges in
 * VALID_TRANSITIONS; tests/register-retire-await.test.ts pins the two equal.
 * Every working state: a row that was never an obligation can be noticed at
 * any point before it settles. Settled rows (delivered onward, cancelled) have
 * their own exits and a retire would overwrite what they already record.
 */
export const RETIRABLE_FROM = ['open', 'active', 'awaiting_external', 'parked']

/** A reason shorter than this is a label, not a reason ("n/a", "not needed"). */
export const MIN_RETIRE_REASON_WORDS = 6

/**
 * Validate a retirement: the row was never an obligation. There is no email,
 * because nothing was promised and nothing was released; the stated reason IS
 * the evidence, and it is stored on the row. Imported rows are allowed (a
 * retired imported row stays retired through the nightly import; see
 * markRetired). A Captain act, like `cancel`.
 */
export function validateRetire(row, why) {
  if (!row) return { ok: false, error: 'no_such_obligation' }
  if (!RETIRABLE_FROM.includes(row.state)) {
    return { ok: false, error: 'not_retirable_from_state', state: row.state }
  }
  const words = String(why ?? '').trim().split(/\s+/).filter(Boolean).length
  if (words < MIN_RETIRE_REASON_WORDS) return { ok: false, error: 'retire_needs_a_reason', words }
  return { ok: true }
}

// -------------------------------------------------------------------- await

/** The states a row can start waiting on someone else FROM (the `awaiting_external` edges). */
export const AWAITABLE_FROM = ['open', 'active', 'parked']

/**
 * Validate a move to `awaiting_external`: an email whose quote says the next
 * step belongs to someone else. Unlike `deliver`, the email that made the
 * promise IS acceptable evidence here, because a promise is often
 * stated with its prerequisites ("the quote follows those"). Captured
 * rows only: an imported row's state follows its source.
 */
export function validateAwait(row, email, quote) {
  if (!row) return { ok: false, error: 'no_such_obligation' }
  if (row.origin !== 'captured') return { ok: false, error: 'imported_rows_follow_their_source' }
  if (!AWAITABLE_FROM.includes(row.state)) {
    return { ok: false, error: 'not_awaitable_from_state', state: row.state }
  }
  return checkEvidence(row, email, quote, { promiseAllowed: true })
}

export function explainRefusal(check, args) {
  console.error(`register: REFUSED (${check.error})`)
  const why = {
    no_such_obligation: `  no open row with key "${args.key}" for ${args.client}; \`register list --client ${args.client}\` shows the keys.`,
    ambiguous_key: `  "${args.key}" matches more than one row for ${args.client}; pass --kind to pick one.`,
    imported_rows_close_from_their_source:
      '  this row was imported; it closes on the nightly run when its source (issue, alert, change request) clears.',
    not_deliverable_from_state: `  the row is "${check.state}"; only ${DELIVERABLE_FROM.join(', ')} rows can be delivered.`,
    not_cancellable_from_state: `  the row is "${check.state}"; only ${CANCELLABLE_FROM.join(', ')} rows can be cancelled.`,
    not_reopenable_from_state: `  the row is "${check.state}"; only ${REOPENABLE_FROM.join(', ')} rows can be reopened.`,
    reopen_needs_a_reason: '  --why is required: say in one sentence why the delivery was not one.',
    not_retirable_from_state: `  the row is "${check.state}"; only ${RETIRABLE_FROM.join(', ')} rows can be retired.`,
    retire_needs_a_reason: `  --why must say in a sentence (${MIN_RETIRE_REASON_WORDS}+ words) why this was never an obligation; it is stored on the row.`,
    not_awaitable_from_state: `  the row is "${check.state}"; only ${AWAITABLE_FROM.join(', ')} rows can move to awaiting_external.`,
    imported_rows_follow_their_source:
      "  this row was imported; its state follows its source (issue, alert, change request), not an email.",
    evidence_is_the_promise:
      '  that is the email that MADE the promise. Cite the one that kept it, or the client email that released it. A second email the same day under the same subject: add its time, --sent "YYYY-MM-DD HH:MM".',
    quote_too_short: `  a ${check.words}-word quote matches too much; give at least ${MIN_QUOTE_WORDS}.`,
  }[check.error]
  if (why) console.error(why)
  if (check.detail) console.error(`  ${check.detail}`)
}
