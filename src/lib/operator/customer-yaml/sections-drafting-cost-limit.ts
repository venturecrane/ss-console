/**
 * Optional `drafting_cost_limit:` block: what a firm agreed to pay for drafting in
 * one billing cycle. Absent means no limit. The on-seat half is the overlay's
 * `bootstrap/drafting_cost_limit.py`; the parity cases hold the two together.
 */

import { ANCHOR_SETTING } from '../../admin/cycle-window'
import { canonRosterAddress, isPlainObject } from './helpers'
import { WORK_KIND_SKILL, WORK_KINDS } from './sections-capabilities'
import { isSmdAddress } from './sections-scope'
import type { DraftingCostLimit, ValidationError } from './types'

/** The authored block, or null when it is absent or refused. */
export function checkDraftingCostLimit(
  root: Record<string, unknown>,
  errors: ValidationError[]
): DraftingCostLimit | null {
  if (root['drafting_cost_limit'] === undefined) return null
  const raw = isPlainObject(root['drafting_cost_limit']) ? root['drafting_cost_limit'] : {}
  const kinds = raw['work_kinds']
  const copyTo = raw['copy_to'] === undefined ? [] : raw['copy_to']
  const known: readonly unknown[] = WORK_KINDS
  const broken = [
    !hasAmounts(raw) &&
      'per_cycle_usd, tell_at_usd and ask_step_usd must be dollars above zero, tell_at_usd not above per_cycle_usd',
    !(Array.isArray(kinds) && kinds.length > 0 && kinds.every((k) => known.includes(k))) &&
      `work_kinds must list one or more of ${WORK_KINDS.join(', ')}`,
    !(Array.isArray(copyTo) && copyTo.every((c) => typeof c === 'string' && c.includes('@'))) &&
      'copy_to must be a list of email addresses',
    !hasCycleDay(root) &&
      `needs the firm's billing cycle: ${ANCHOR_SETTING} on ${WORK_KIND_SKILL.medchron}`,
    !hasFirmAdministrator(root['scope']) &&
      'needs an administrator on scope.admins who is not at SMD, to approve more drafting',
  ].filter((says) => says !== false)
  for (const says of broken) {
    errors.push({
      code: 'InvalidFormat',
      path: 'drafting_cost_limit',
      message: `drafting_cost_limit: ${says}`,
    })
  }
  return broken.length > 0 ? null : ({ ...raw, copy_to: copyTo } as unknown as DraftingCostLimit)
}

function hasAmounts(raw: Record<string, unknown>): boolean {
  const isAmount = (v: unknown): v is number => typeof v === 'number' && v > 0
  const { per_cycle_usd: per, tell_at_usd: tell, ask_step_usd: ask } = raw
  return isAmount(per) && isAmount(tell) && isAmount(ask) && tell <= per
}

/** Without the day the seat would bill the calendar month. Its reader takes the first listing of the skill. */
function hasCycleDay(root: Record<string, unknown>): boolean {
  const personas = Array.isArray(root['personas']) ? root['personas'].filter(isPlainObject) : []
  const skill = personas
    .flatMap((p): unknown[] => (Array.isArray(p['skills']) ? p['skills'] : []))
    .filter(isPlainObject)
    .find((s) => s['name'] === WORK_KIND_SKILL.medchron)
  if (!skill || skill['enabled'] === false || !isPlainObject(skill['settings'])) return false
  return Number.isInteger(skill['settings'][ANCHOR_SETTING])
}

function hasFirmAdministrator(scope: unknown): boolean {
  const admins = isPlainObject(scope) && Array.isArray(scope['admins']) ? scope['admins'] : []
  return admins
    .map((a: unknown) => (typeof a === 'string' ? canonRosterAddress(a) : null))
    .some((a) => a !== null && !isSmdAddress(a))
}
