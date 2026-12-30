/**
 * Optional `drafting_cost_limit:` block validator.
 *
 * What a firm has agreed to pay for drafting in one billing cycle, when it is
 * told, and how much more it is asked for. Absent means no limit. The block's
 * reader on the seat is `operator/workspace_broker/drafting_usage.py`
 * (`settings_of`): a block it cannot read holds nothing and pages SMD, so what it
 * cannot read is refused here, an authored-but-empty block included. An unknown
 * key is refused too, because a misspelled one would be a setting nobody reads.
 *
 * The on-seat half is the overlay's `bootstrap/drafting_cost_limit.py`; the
 * parity cases hold the two and the reader to the same answers.
 *
 * The cycle is the firm's one billing cycle, authored on the chronology skill's
 * settings and read by `cycle_from_customer_yaml`. Elsewhere on the seat no cycle
 * day means the calendar month; here it would bill the wrong days, so a block on a
 * seat with no cycle day the seat can read is refused.
 */

import { resolveAnchor, resolveEffectiveFrom } from '../../admin/cycle-window'
import { isPlainObject } from './helpers'
import { WORK_KIND_SKILL, WORK_KINDS } from './sections-capabilities'
import type { DraftingCostLimit, ValidationError } from './types'

const DRAFTING_COST_LIMIT = 'drafting_cost_limit'
const KEYS = ['per_cycle_usd', 'tell_at_usd', 'ask_step_usd', 'work_kinds', 'copy_to']

/** The authored block, or null when it is absent or refused. */
export function checkDraftingCostLimit(
  root: Record<string, unknown>,
  errors: ValidationError[]
): DraftingCostLimit | null {
  const raw = root[DRAFTING_COST_LIMIT]
  if (raw === undefined) return null
  if (!isPlainObject(raw)) {
    refuse(errors, 'TypeMismatch', '', 'must be a mapping when present')
    return null
  }
  for (const key of Object.keys(raw)) {
    if (!KEYS.includes(key)) {
      refuse(errors, 'EnumViolation', `.${key}`, `is not one of ${KEYS.join(', ')}`)
    }
  }
  if (!hasCycleDay(root)) {
    refuse(
      errors,
      'MissingField',
      '',
      `needs the firm's billing cycle: ${WORK_KIND_SKILL.medchron}, enabled, with chronology_package_cycle_anchor_day a whole number from 1 to 31 (and any chronology_package_cycle_effective_from a quoted 'YYYY-MM-DD')`
    )
  }
  const perCycle = amount(raw, 'per_cycle_usd', errors)
  const tellAt = amount(raw, 'tell_at_usd', errors)
  const askStep = amount(raw, 'ask_step_usd', errors)
  const workKinds = listedKinds(raw['work_kinds'], errors)
  const copyTo = copied(raw, errors)
  if (perCycle === null || tellAt === null) return null
  if (tellAt > perCycle) {
    refuse(errors, 'InvalidFormat', '.tell_at_usd', 'must not be above per_cycle_usd')
    return null
  }
  if (askStep === null || workKinds === null || copyTo === null) return null
  return {
    per_cycle_usd: perCycle,
    tell_at_usd: tellAt,
    ask_step_usd: askStep,
    work_kinds: workKinds,
    copy_to: copyTo,
  }
}

/** Whether the seat would read a cycle day: the first listing of the chronology skill, as its reader takes it. */
function hasCycleDay(root: Record<string, unknown>): boolean {
  const personas = Array.isArray(root['personas']) ? root['personas'] : []
  const skill = personas
    .flatMap((p: unknown): unknown[] =>
      isPlainObject(p) && Array.isArray(p['skills']) ? p['skills'] : []
    )
    .filter(isPlainObject)
    .find((s) => s['name'] === WORK_KIND_SKILL.medchron)
  if (skill === undefined || skill['enabled'] === false) return false
  try {
    resolveEffectiveFrom(skill['settings'])
    return resolveAnchor(skill['settings']) !== null
  } catch {
    return false
  }
}

function refuse(
  errors: ValidationError[],
  code: ValidationError['code'],
  at: string,
  says: string
): void {
  const path = `${DRAFTING_COST_LIMIT}${at}`
  errors.push({ code, path, message: `${path} ${says}` })
}

function amount(
  raw: Record<string, unknown>,
  key: string,
  errors: ValidationError[]
): number | null {
  const v = raw[key]
  if (typeof v === 'number' && Number.isFinite(v) && v > 0) return v
  refuse(errors, 'TypeMismatch', `.${key}`, 'must be an amount in dollars above zero')
  return null
}

function listedKinds(v: unknown, errors: ValidationError[]): string[] | null {
  const known: readonly unknown[] = WORK_KINDS
  if (Array.isArray(v) && v.length > 0 && v.every((k) => known.includes(k))) return v as string[]
  refuse(
    errors,
    'EnumViolation',
    '.work_kinds',
    `must list one or more kinds of work (${WORK_KINDS.join(', ')})`
  )
  return null
}

function copied(raw: Record<string, unknown>, errors: ValidationError[]): string[] | null {
  if (!('copy_to' in raw)) return []
  const v = raw['copy_to']
  const isAddress = (c: unknown): c is string => typeof c === 'string' && c.split('@').length === 2
  if (Array.isArray(v) && v.every(isAddress)) return v
  refuse(errors, 'TypeMismatch', '.copy_to', 'must be a list of email addresses when present')
  return null
}
