/**
 * The ONE client-language map for what the Operator is allowed to do.
 *
 * Two stored scales, one wording (Captain's vocabulary page, 2026-12-26: "one
 * scale for everything it does"). Routines store three values and kinds of
 * action store four; both read their phrase from PERMISSION_SCALE below. The
 * stored values are never renamed.
 *
 * Before 2026-09-17 three surfaces carried three copies: the one-pager's
 * Duties said "Handles it", Settings and the Activity feed said "Handles it end
 * to end", so the same routine read two ways on two pages. This module is the
 * only place the words live; every portal surface imports it.
 *
 * The reader is a colleague, not a technician: the internal tokens
 * (flag-only / prepare-and-route / auto-handle) never reach a client page.
 */

import type { ExposureCeiling } from '../../operator/customer-yaml/types'
import type { RoutineTier } from '../../operator/routine-grid'

/** The four phrases, exactly as the vocabulary page gives them. */
const PERMISSION_SCALE = {
  surfaces: 'Surfaces it',
  prepares: 'Prepares it',
  asks: 'Asks first',
  handles: 'Handles it',
} as const

export const CLIENT_TIER_SENTENCE: Readonly<Record<RoutineTier, string>> = {
  'flag-only': PERMISSION_SCALE.surfaces,
  'prepare-and-route': PERMISSION_SCALE.prepares,
  'auto-handle': PERMISSION_SCALE.handles,
}

/** The same scale for a kind of action. `refused` is off the scale: the answer is no. */
export const CLIENT_CEILING_SENTENCE: Readonly<Record<ExposureCeiling, string>> = {
  autonomous: PERMISSION_SCALE.handles,
  confirm: PERMISSION_SCALE.asks,
  draft_for_review: PERMISSION_SCALE.prepares,
  refused: 'Never',
}

/**
 * The agreement's own names for the three levels, as Schedule A-1 writes a
 * plain starting setting. A row whose `start_verbatim` is exactly one of these
 * adds nothing beyond the level sentence, so the Duties row does not repeat it;
 * any other starting setting ("On request (a run builds it, ...)") is the
 * routine's definition and renders verbatim.
 */
export const AGREEMENT_TIER_NAME: Readonly<Record<RoutineTier, string>> = {
  'flag-only': 'Flag-only',
  'prepare-and-route': 'Prepare-and-route',
  'auto-handle': 'Auto-handle',
}
