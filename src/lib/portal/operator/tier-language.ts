/**
 * The ONE client-language map for what the Operator is allowed to do: the four
 * levels of the product definition, and the kinds of action they apply to.
 * Every portal surface reads its words here; the stored values never reach a page.
 */

import type { AuthoredExposureActionClass } from '../../operator/customer-yaml/types'
import type { RoutineLevel } from '../../operator/entitlement-compiler'
import { wordOfStored, type PermissionWord } from '../../operator/permission-scale'

/** What a change records as its starting point when nobody had set a level. */
export const NOT_SET = 'not_set'
/** What it records when the seat could not be asked which level was in force. */
export const NOT_KNOWN = 'not_known'

const LEVEL_PHRASE: Readonly<Record<PermissionWord, string>> = {
  surfaces_it: 'Surfaces it',
  prepares_it: 'Prepares it',
  asks_first: 'Asks first',
  handles_it: 'Handles it',
}

/** A stored level, in whatever spelling, as the client reads it; any other value shows as recorded. */
export function levelPhrase(stored: string): string {
  if (stored === NOT_SET) return 'Not set'
  if (stored === NOT_KNOWN) return 'Not known'
  const word = wordOfStored(stored)
  return word === null ? stored : LEVEL_PHRASE[word]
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
