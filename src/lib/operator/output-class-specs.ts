/**
 * Reader of the customer's output-class specs (ADR 0083): how the firm wants
 * each kind of writing to sound and be shaped. The Advanced settings page shows
 * what this returns.
 *
 * THE OBJECT. `vaults/<slug>/output-classes.json`, in the `CUSTOMER_CONFIG` R2
 * bucket. The console only reads it. Its writer is the Operator itself: the
 * overlay's `establish_intake`, once the firm has sent its documents or
 * confirmed an adjustment (ADR 0085), with
 * `operator/bin/publish-output-class-spec.py` as SMD's by-hand form. The
 * overlay's `spec_applier` verifies and installs it. The portal form that also
 * wrote it, and the writer behind that form, were removed 2027-01-01: nothing
 * had posted to it since ADR 0085 made this page a window.
 *
 * ONE KEY SPACE. `customer.yaml` sits beside this key. The basename is a literal
 * constant, the slug is charset-constrained so it cannot carry a `.` or a `/`,
 * and `assertSpecKey` re-checks the assembled key against a whole-string
 * pattern, so no input to this module reads any other key.
 *
 * FIELDS THIS PAGE DOES NOT SHOW (`provenance`, `adjustments`, `customer`) are
 * not returned. `adjustments` is still checked, because a property may hold only
 * those and no body, which is a valid spec and not an unreadable document.
 */

import { assertionsApplyTo, parseAssertions, type Assertions } from './format-assertions'
import { isRecord } from '../api/helpers'

/** Schema version of the vault document. Must match the applier's constant. */
export const SPEC_SCHEMA_VERSION = 1

/**
 * The ONLY object name this module may address. Deliberately a constant, for
 * the reason in the header: an object name that is an input is an object name
 * that can become `customer.yaml`.
 */
const SPEC_OBJECT_BASENAME = 'output-classes.json'

/** Whole-string shape of every key this module may touch. */
const SPEC_KEY_PATTERN = /^vaults\/[a-z0-9-]+\/output-classes\.json$/

/** Customer slug charset. No `.`, no `/` — the two characters that could reach a neighbouring key. */
const SLUG_PATTERN = /^[a-z0-9-]+$/

/** Output-class slug charset. Mirrors the applier's `_safe_slug`. */
const CLASS_SLUG_PATTERN = /^[a-z0-9_-]+$/

/** The two spec properties an output class can carry (ADR 0083). */
export const SPEC_PROPERTIES = ['voice', 'format'] as const
export type SpecProperty = (typeof SPEC_PROPERTIES)[number]

/**
 * One authored body, with the digest its writer computed over it, and — for
 * the `format` property only — the machine-checkable rules that ride beside it.
 *
 * TWO HALVES OF ONE SUBMISSION, NEITHER DERIVED FROM THE OTHER. `body` is the
 * prose that goes in front of the model; `assertions` is what goes in front of
 * the seat's checker. The seat's `shared/format_check.py` says it first:
 * nothing parses English into rules, and nothing infers prose from rules. They
 * are authored together and stored together. See `./format-assertions`.
 */
export interface SpecBody {
  /**
   * Absent ONLY on an adjustments-only property: one the firm has instructed
   * by confirmed sentence but never established from documents. `sha256`
   * covers this field and is present exactly when it is.
   */
  body?: string
  sha256?: string
  assertions?: Assertions
}

/** The vault document: per class, per property, an authored body. */
export type SpecDocument = {
  schema_version: number
  classes: Record<string, Partial<Record<SpecProperty, SpecBody>>>
}

export class SpecKeyError extends Error {}

/**
 * The R2 key for a customer's authored specs, or a throw. A blank or
 * out-of-charset slug is refused rather than sanitized: both are bugs, and a
 * quietly-rewritten path is how a write lands somewhere nobody looked.
 */
export function specObjectKey(slug: string): string {
  const trimmed = typeof slug === 'string' ? slug.trim() : ''
  if (!SLUG_PATTERN.test(trimmed)) {
    throw new SpecKeyError(`refusing a customer slug outside [a-z0-9-]: ${JSON.stringify(slug)}`)
  }
  const key = `vaults/${trimmed}/${SPEC_OBJECT_BASENAME}`
  assertSpecKey(key)
  return key
}

/**
 * The last gate before any read or write. Belt to the constant basename's
 * braces: even if a future edit made the basename variable, a key outside this
 * one shape throws rather than reaching a neighbouring key space.
 */
export function assertSpecKey(key: string): void {
  if (!SPEC_KEY_PATTERN.test(key)) {
    throw new SpecKeyError(`refusing an R2 key outside the output-classes key space: ${key}`)
  }
}

// ---------------------------------------------------------------------------
// Parse
// ---------------------------------------------------------------------------

export type SpecParseResult =
  { ok: true; doc: SpecDocument } | { ok: false; errors: readonly string[] }

/**
 * Parse the vault document from raw text. External input, so every field is
 * checked rather than cast — this text comes back from R2, where a previous
 * writer (or a hand edit) may have left any shape at all.
 */
export function parseSpecDocument(text: string): SpecParseResult {
  let raw: unknown
  try {
    raw = JSON.parse(text)
  } catch (err) {
    return { ok: false, errors: [`not valid JSON: ${(err as Error).message}`] }
  }
  if (!isRecord(raw)) return { ok: false, errors: ['document must be a JSON object'] }
  if (raw['schema_version'] !== SPEC_SCHEMA_VERSION) {
    return {
      ok: false,
      errors: [
        `schema_version must be ${SPEC_SCHEMA_VERSION}; got ${String(raw['schema_version'])}`,
      ],
    }
  }
  const classes = raw['classes']
  if (!isRecord(classes)) {
    return { ok: false, errors: ['classes must be an object keyed by class slug'] }
  }

  const errors: string[] = []
  const out: SpecDocument['classes'] = {}
  for (const [slug, entry] of Object.entries(classes)) {
    if (!CLASS_SLUG_PATTERN.test(slug) || slug.length > 64) {
      errors.push(`classes.${slug}: class slug must match [a-z0-9_-] and be at most 64 characters`)
      continue
    }
    if (!isRecord(entry)) {
      errors.push(`classes.${slug}: must be an object`)
      continue
    }
    const parsed = parseClassEntry(slug, entry, errors)
    if (Object.keys(parsed).length > 0) out[slug] = parsed
  }
  if (errors.length > 0) return { ok: false, errors }
  return { ok: true, doc: { schema_version: SPEC_SCHEMA_VERSION, classes: out } }
}

function parseClassEntry(
  slug: string,
  entry: Record<string, unknown>,
  errors: string[]
): Partial<Record<SpecProperty, SpecBody>> {
  const parsed: Partial<Record<SpecProperty, SpecBody>> = {}
  for (const prop of SPEC_PROPERTIES) {
    const value = entry[prop]
    if (value === undefined || value === null) continue
    if (!isRecord(value)) {
      errors.push(`classes.${slug}.${prop}: must be an object with body and sha256`)
      continue
    }
    const stored = parseBody(`classes.${slug}.${prop}`, value, errors)
    if (stored === null) continue
    // Assertions on a non-format property are refused rather than dropped: a
    // stored rule this surface will not render is a rule the client cannot see
    // and cannot have chosen. See `assertionsApplyTo`.
    if (value['assertions'] !== undefined && !assertionsApplyTo(prop)) {
      errors.push(`classes.${slug}.${prop}.assertions: only the format property carries rules`)
      continue
    }
    const rules = parseAssertions(value['assertions'], `classes.${slug}.${prop}.assertions`, errors)
    if (rules !== null) stored.assertions = rules
    parsed[prop] = stored
  }
  return parsed
}

/**
 * The body and its digest for one property, or null with the reason pushed onto
 * `errors`.
 *
 * The applier's own rule decides what is a property: a body, a list of
 * adjustments (empty once its last rule is taken back), or both, never neither.
 * A malformed `adjustments` value is refused, never dropped, for the applier's
 * reason: these are sentences the firm was told were in effect.
 */
function parseBody(
  path: string,
  value: Record<string, unknown>,
  errors: string[]
): SpecBody | null {
  const body = value['body']
  const declared = value['sha256']
  const adjustments = value['adjustments']
  if (adjustments !== undefined && !Array.isArray(adjustments)) {
    errors.push(`${path}.adjustments: must be a list when present`)
    return null
  }
  if (typeof body === 'string' && body.trim().length > 0) {
    if (typeof declared !== 'string' || declared.trim().length === 0) {
      errors.push(`${path}.sha256: must be a hex sha256 string`)
      return null
    }
    return { body, sha256: declared.trim().toLowerCase() }
  }
  // An empty list is a property whose last rule was taken back: read, and nothing to install.
  if ((body !== undefined && typeof body !== 'string') || adjustments === undefined) {
    errors.push(`${path}.body: must be a non-empty string`)
    return null
  }
  return {}
}

// ---------------------------------------------------------------------------
// Read
// ---------------------------------------------------------------------------

export type SpecReadResult =
  | { kind: 'absent' }
  | { kind: 'document'; doc: SpecDocument }
  | { kind: 'unreadable'; errors: readonly string[] }

/**
 * Read the customer's authored specs.
 *
 * `absent` is the ORDINARY state of a seat whose customer has authored
 * nothing, and is deliberately distinct from `unreadable`: the second holds
 * authored prose we failed to display, and the page says so.
 */
export async function readSpecDocument(bucket: R2Bucket, slug: string): Promise<SpecReadResult> {
  const object = await bucket.get(specObjectKey(slug))
  if (object === null) return { kind: 'absent' }
  const parsed = parseSpecDocument(await object.text())
  if (!parsed.ok) return { kind: 'unreadable', errors: parsed.errors }
  return { kind: 'document', doc: parsed.doc }
}
