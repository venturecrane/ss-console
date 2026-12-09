import type { ValidationError } from './types'
import { canonRosterAddress } from './helpers'

/**
 * Validate `scope.note_recipients`: who a new-message SMD note may reach. The
 * on-box half is `operator/hermes-smd-overlay/bootstrap/scope_people.py`;
 * the parity fixtures hold the two to the same answers (ADR 0094 §2).
 *
 * It is the seat-level home of what the smd-note skill's
 * `settings.scheduled_recipients` authored. The broker reads either home, this
 * key first when it is authored (`operator/workspace_broker/note_recipients.py`),
 * so the skill entry can be retired once every seat that writes notes runs that
 * reader.
 *
 * The rules are `scope.rule_requests_to`'s, for the same reason: the broker
 * refuses a note to anyone who is not a Named Administrator, so an entry that is
 * not on `scope.admins` would author a recipient no note can reach.
 *
 *   - exact person addresses (`local@domain`); a whole-@domain grant names
 *     nobody in particular;
 *   - no address twice;
 *   - every address on `scope.admins`.
 *
 * Absent/null yields `undefined`: the key is not authored, and the skill entry,
 * where authored, is read instead. An authored empty list authors nobody.
 */
export function checkNoteRecipients(
  raw: unknown,
  admins: string[],
  errors: ValidationError[]
): string[] | undefined {
  if (raw === undefined || raw === null) return undefined
  if (!Array.isArray(raw)) {
    errors.push({
      code: 'TypeMismatch',
      path: 'scope.note_recipients',
      message: 'scope.note_recipients must be a list',
    })
    return []
  }
  const known = new Set(admins)
  const seen = new Set<string>()
  const out: string[] = []
  for (let i = 0; i < raw.length; i++) {
    const canon = noteRecipient(raw[i], `scope.note_recipients[${i}]`, seen, known, errors)
    if (canon === null) continue
    seen.add(canon)
    out.push(canon)
  }
  return out
}

/** One entry: person-shaped, not repeated, and already an admin. */
function noteRecipient(
  raw: unknown,
  path: string,
  seen: Set<string>,
  admins: Set<string>,
  errors: ValidationError[]
): string | null {
  const canon = typeof raw === 'string' && raw.trim().length > 0 ? canonRosterAddress(raw) : null
  if (canon === null || canon.startsWith('@')) {
    errors.push({
      code: 'InvalidNoteRecipients',
      path,
      message:
        'note_recipients must be exact person addresses (local@domain); a whole-@domain grant names nobody in particular',
    })
    return null
  }
  if (seen.has(canon)) {
    errors.push({
      code: 'InvalidNoteRecipients',
      path,
      message: `${canon} appears more than once in scope.note_recipients`,
    })
    return null
  }
  if (!admins.has(canon)) {
    errors.push({
      code: 'InvalidNoteRecipients',
      path,
      message: `${canon} is not on scope.admins; a note reaches only a Named Administrator`,
    })
    return null
  }
  return canon
}
