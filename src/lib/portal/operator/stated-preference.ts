/**
 * A rule the seat recorded itself from one of the client's staff's own words.
 *
 * Two routes write it: anyone on the staff tells the Operator how they want
 * documents, or its own emails to everyone there, written
 * (operator/workspace_broker/rule_record_stated.py), or the attorney who signs a document says it while asking for work on one
 * (operator/workspace_broker/preference_record.py). Nobody was asked to confirm
 * it, so its two audit rows carry this actor (preference_marker.py `MARK`): the
 * recording's row renders as the one line below, and the install's row renders
 * nothing, so the feed says what happened once and never claims a confirmation.
 *
 * THE LINE IS ONE CONSTANT so the Captain's wording is a one-line change.
 */

import type { AuditEntry } from './audit'

/** The `actor` of both rows (operator/workspace_broker/preference_marker.py `MARK`). */
export const STATED_IN_REVISION_ACTOR = 'stated-in-revision'

/** What the firm's feed says for the recording's row. */
export const STATED_PREFERENCE_LINE =
  'Recorded how someone here asked for documents or emails to be written'

/** Whether a row is a rule the seat recorded from a person's own words. */
export function isStatedInRevision(entry: { actor?: string | null }): boolean {
  return entry.actor === STATED_IN_REVISION_ACTOR
}

/**
 * Who the row says acted, as the firm sees it. The seat kept the sentence, so a
 * marked row shows the Operator the way the Operator's own rows show it
 * (actor `operator`, role `agent`: the install's evidence row,
 * operator/workspace_broker/establishment_validation.py `build_result_row`),
 * never the mark itself and never SMD's role.
 */
export function shownActor(
  entry: Pick<AuditEntry, 'actor' | 'actorRole'>
): Pick<AuditEntry, 'actor' | 'actorRole'> {
  if (!isStatedInRevision(entry)) return { actor: entry.actor, actorRole: entry.actorRole }
  return { actor: 'operator', actorRole: 'agent' }
}
