/**
 * POST /api/internal/operator-request-card
 *
 * A seat reports one request a person emailed it, and SMD ops gets one email
 * (migration 0122). Kinds: `replied` (first reply settled), `no_reply` (the
 * alarm: nothing answered inside the seat's window), `job_done` (a queued task
 * the request started reached a terminal state), `lane_unproven` (the request
 * asked for a kind of task not proven on the seat; the task waits for SMD's proof
 * run, migration 0125, docs/runbooks/operator/work-kind-proof.md), `held_reply`
 * (the requester wrote again in the thread of a request whose task is held;
 * SMD reads the words and records the decision on the seat, migration 0136),
 * and for a request handed to the firm's workspace `handed`, `handed_done` and
 * `handed_waiting` (migration 0155, `src/lib/operator/request-card-handed.ts`).
 *
 * Auth: per-seat Bearer key + X-Tenant-Slug header, the heartbeat's
 * credential (`src/lib/auth/machine-key.ts`).
 *
 * Body: the wire contract in `src/lib/operator/request-card.ts`, mirrored by
 * the overlay's `shared/request_cards.py`.
 *
 * Responses (the seat treats any 200 as done and retries anything else):
 *   200 {ok:true}                  emailed now
 *   200 {ok:true, duplicate:true}  this card was already emailed
 *   200 {ok:true, quiet:true}      ledgered, deliberately not emailed: a card
 *                                  reporting success from a non-customer seat
 *                                  (request-card-quiet.ts, migration 0147)
 *   400 invalid_json | invalid_body (with `field`)
 *   401 unauthorized
 *   502 upstream_failed            Resend refused or was unreachable; retry
 *
 * ADR 0052 s5: the card's text (sender, subject, reply opening, matter) goes
 * into the email only. D1 receives the card's numbers and keys.
 */

import type { APIRoute } from 'astro'
import { env } from 'cloudflare:workers'
import { errorResponse, isRecord, jsonResponse } from '../../../lib/api/helpers'
import { failedResponse } from '../../../lib/api/failures'
import { verifyMachineRequest } from '../../../lib/auth/machine-key'
import { markCardAttempt, parseRequestCard, recordCard } from '../../../lib/operator/request-card'
import {
  seatSendsCardText,
  sendCardEmail,
  withholdCardText,
} from '../../../lib/operator/request-card-email'
import { cardIsQuiet, markCardQuiet } from '../../../lib/operator/request-card-quiet'

export const POST: APIRoute = async ({ request }) => {
  const auth = await verifyMachineRequest(request, env.DB)
  if (!auth.ok) return errorResponse(401, 'unauthorized')

  let parsed: unknown
  try {
    parsed = await request.json()
  } catch {
    return errorResponse(400, 'invalid_json')
  }
  if (!isRecord(parsed)) return errorResponse(400, 'invalid_json')

  const result = parseRequestCard(parsed)
  if (!result.ok) {
    return errorResponse(400, 'invalid_body', undefined, { field: result.field })
  }
  const card = (await cardWordsAllowed(auth.slug, result.card))
    ? result.card
    : withholdCardText(result.card)

  const { alreadySent } = await recordCard(env.DB, auth.slug, card)
  if (alreadySent) return jsonResponse(200, { ok: true, duplicate: true })

  if (await cardIsQuiet(env.DB, auth.slug, card)) {
    await markCardQuiet(env.DB, auth.slug, card.cardKey)
    return jsonResponse(200, { ok: true, quiet: true })
  }

  const sent = await sendCardEmail(env, auth.slug, card)
  await markCardAttempt(env.DB, auth.slug, card.cardKey, sent.ok)
  if (!sent.ok) {
    // The detail is a status code or a transport message; never card text.
    // Captured to Sentry: the seat retries, but a send that keeps failing is
    // SMD going blind to requests, and that pages.
    const err = new Error(`${auth.slug} ${card.kind} card not sent: ${sent.detail ?? 'unknown'}`)
    return failedResponse(err, 'operator-request-card', { status: 502, code: 'upstream_failed' })
  }
  return jsonResponse(200, { ok: true })
}

/**
 * Whether this card's words may be emailed. Not when the card says its seat
 * withheld them, and not when the seat's projected config says it should have
 * (`escalation.request_card_text: false`), so a seat on an older image still
 * sends SMD no words. A projection that cannot be read keeps today's email.
 */
async function cardWordsAllowed(slug: string, card: { textWithheld: boolean }): Promise<boolean> {
  if (card.textWithheld) return false
  try {
    const row = await env.DB.prepare(
      'SELECT escalation_json FROM customer_configs WHERE customer_slug = ?'
    )
      .bind(slug)
      .first<{ escalation_json: string | null }>()
    return seatSendsCardText(row?.escalation_json)
  } catch {
    return true
  }
}
