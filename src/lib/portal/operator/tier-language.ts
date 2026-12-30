/**
 * The ONE client-language map for what the Operator is allowed to do: the four
 * levels of the product definition, and the kinds of action they apply to.
 * Every portal surface reads its words here; the stored values never reach a page.
 */

import type {
  AuthoredExposureActionClass,
  ExposureCeiling,
} from '../../operator/customer-yaml/types'
import type { RoutineLevel } from '../../operator/entitlement-compiler'
import type { RoutineTier } from '../../operator/routine-grid'

/** What a change records as its starting point when nobody had set a level. */
export const NOT_SET = 'not_set'
/** What it records when the seat could not be asked which level was in force. */
export const NOT_KNOWN = 'not_known'

/** Every stored spelling of a level. The three routine words are in past Record rows. */
const LEVEL_PHRASE: Readonly<
  Record<ExposureCeiling | RoutineTier | typeof NOT_SET | typeof NOT_KNOWN, string>
> = {
  [NOT_SET]: 'Not set',
  [NOT_KNOWN]: 'Not known',
  refused: 'Surfaces it',
  'flag-only': 'Surfaces it',
  draft_for_review: 'Prepares it',
  'prepare-and-route': 'Prepares it',
  confirm: 'Asks first',
  autonomous: 'Handles it',
  'auto-handle': 'Handles it',
}

/** A stored level in the client's words; a value the map lacks shows as recorded. */
export function levelPhrase(stored: string): string {
  return (LEVEL_PHRASE as Readonly<Record<string, string>>)[stored] ?? stored
}

/** A routine's level, or the honest reason it has none. */
export function routineLevelPhrase({ level, unknownActionClass }: RoutineLevel): string {
  if (unknownActionClass !== null) return 'Needs our attention'
  return level === null ? 'Not currently authorized' : levelPhrase(level)
}

const KIND_LABEL: Readonly<Record<AuthoredExposureActionClass, string>> = {
  internal_write: 'Writing inside your systems',
  external_send: 'Sending outside the firm',
  external_send_internal: 'Email to your own team',
  external_send_client: 'Email to your clients',
  external_send_vendor: 'Email to your vendors',
  external_send_as_staff: 'Email sent from a staff member, on their approval',
  commitment: 'Making commitments for the firm',
  destructive: 'Deleting or changing records',
  code_execution: 'Running code',
}

/** A kind of action in the client's words; a routine's own name passes through. */
export function kindLabel(kind: string): string {
  return (KIND_LABEL as Readonly<Record<string, string>>)[kind] ?? kind
}

/** Said wherever levels are shown and the seat did not answer. */
export const LEVELS_ON_FILE_NOTE =
  'We could not reach the Operator to confirm its current levels. The levels below are the ones on file.'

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
