/**
 * The closed vocabulary of machine-checkable shape rules beside an output
 * class's format body (ADR 0083 §3): parsed from the vault object, and shown to
 * the client as plain English. The seat's checker (`shared/format_check.py`)
 * is what enforces them.
 *
 * RULES → SENTENCE, NEVER SENTENCE → RULES. `describeAssertions` renders the
 * stored rules. Deriving rules from typed prose is refused by design: a
 * misreading would become a hard block on a rule the client never wrote and
 * cannot see.
 *
 * FORMAT ONLY, NEVER VOICE. Format is binary, voice is probabilistic.
 * `assertionsApplyTo` is the single place that says so.
 *
 * GROWING THIS SET. A rule listed here that the seat's `KNOWN_ASSERTIONS` does
 * not carry is ignored on the seat, leaving the client believing something is
 * enforced that is not. The seat must understand a rule first.
 * `tests/format-assertions.test.ts` pins the set.
 */

import type { SpecProperty } from './output-class-specs'

/**
 * Every rule name, mirroring the seat's `shared/format_check.py`
 * `KNOWN_ASSERTIONS`.
 */
export const ASSERTION_RULES = [
  'opening_line_prefix',
  'closing_line_prefix',
  'single_closing_line',
  'forbid_bullets',
  'forbid_substrings',
  'max_chars',
] as const

export type AssertionRule = (typeof ASSERTION_RULES)[number]

/** The stored shape: what rides in the vault object beside a format body. */
export type Assertions = Partial<{
  opening_line_prefix: string
  closing_line_prefix: string
  single_closing_line: true
  forbid_bullets: true
  forbid_substrings: string[]
  max_chars: number
}>

/**
 * Which spec property may carry assertions. See the FORMAT ONLY note above —
 * a rule stored on voice makes the document unreadable.
 */
export function assertionsApplyTo(property: SpecProperty): boolean {
  return property === 'format'
}

// ---------------------------------------------------------------------------
// Parse (vault object → stored shape)
// ---------------------------------------------------------------------------

/**
 * Parse assertions read back from the vault.
 *
 * STRICT, AND THE STRICTNESS IS THE POINT. An unrecognised rule name or a
 * malformed value fails the parse, which surfaces the whole document as
 * unreadable. Skipping it would leave a client looking at a page that does not
 * describe what their Operator enforces.
 */
export function parseAssertions(raw: unknown, path: string, errors: string[]): Assertions | null {
  if (raw === undefined || raw === null) return null
  if (typeof raw !== 'object' || Array.isArray(raw)) {
    errors.push(`${path}: must be an object when present`)
    return null
  }
  const out: Assertions = {}
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (!(ASSERTION_RULES as readonly string[]).includes(key)) {
      errors.push(`${path}.${key}: not a rule this surface can show`)
      continue
    }
    parseOneRule(key as AssertionRule, value, `${path}.${key}`, out, errors)
  }
  return Object.keys(out).length > 0 ? out : null
}

function parseOneRule(
  rule: AssertionRule,
  value: unknown,
  path: string,
  out: Assertions,
  errors: string[]
): void {
  if (rule === 'opening_line_prefix' || rule === 'closing_line_prefix') {
    if (typeof value !== 'string' || value.length === 0) {
      errors.push(`${path}: must be a non-empty string`)
      return
    }
    out[rule] = value
    return
  }
  if (rule === 'single_closing_line' || rule === 'forbid_bullets') {
    if (value !== true) {
      errors.push(`${path}: must be true when present`)
      return
    }
    out[rule] = true
    return
  }
  if (rule === 'forbid_substrings') {
    if (!Array.isArray(value) || value.some((v) => typeof v !== 'string' || v.length === 0)) {
      errors.push(`${path}: must be an array of non-empty strings`)
      return
    }
    out.forbid_substrings = value as string[]
    return
  }
  if (!Number.isInteger(value) || typeof value !== 'number' || value <= 0) {
    errors.push(`${path}: must be a positive whole number`)
    return
  }
  out.max_chars = value
}

// ---------------------------------------------------------------------------
// Describe (stored shape → plain English)
// ---------------------------------------------------------------------------

/**
 * What is enforced, as sentences a client can check against their intent.
 *
 * This is the readable half of the contract. The client picked rules; this
 * shows them back in the words they would have used, so the rule and the
 * understanding of the rule cannot drift apart. Empty means nothing is
 * mechanically enforced for this class — which the caller must say plainly
 * rather than leave as an absence.
 */
export function describeAssertions(assertions: Assertions | null | undefined): string[] {
  if (!assertions) return []
  const out: string[] = []
  if (assertions.opening_line_prefix !== undefined) {
    out.push(`The first line must begin "${assertions.opening_line_prefix}".`)
  }
  if (assertions.closing_line_prefix !== undefined) {
    out.push(`The last line must begin "${assertions.closing_line_prefix}".`)
  }
  if (assertions.single_closing_line === true && assertions.closing_line_prefix !== undefined) {
    out.push(`Exactly one line may begin "${assertions.closing_line_prefix}".`)
  }
  if (assertions.forbid_bullets === true) {
    out.push('No line may be a bullet or a numbered item.')
  }
  if (assertions.forbid_substrings !== undefined) {
    out.push(`These may not appear: ${assertions.forbid_substrings.join(', ')}.`)
  }
  if (assertions.max_chars !== undefined) {
    out.push(`The whole output must be under ${assertions.max_chars} characters.`)
  }
  return out
}
