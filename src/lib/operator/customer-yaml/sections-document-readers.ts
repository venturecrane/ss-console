/**
 * Optional `document_readers:` list: who the client's documents are written to.
 * A rule about documents may be kept for one of them. Absent means a law firm's
 * readers. The on-seat half is the overlay's `bootstrap/document_readers.py`;
 * the parity cases hold the two together.
 */

import type { ValidationError } from './types'

const NAME = /^[a-z][a-z0-9_]{0,39}$/

/** The authored list, or null when it is absent or refused. */
export function checkDocumentReaders(
  root: Record<string, unknown>,
  errors: ValidationError[]
): string[] | null {
  const raw = root['document_readers']
  if (raw === undefined) return null
  const isName = (r: unknown): r is string => typeof r === 'string' && NAME.test(r)
  if (Array.isArray(raw) && raw.length > 0 && raw.every(isName) && new Set(raw).size === raw.length)
    return raw
  errors.push({
    code: 'InvalidFormat',
    path: 'document_readers',
    message:
      'document_readers: must list one or more different names in lower case, digits and underscores',
  })
  return null
}
