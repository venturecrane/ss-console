/**
 * Copy and link tables for the Operator Settings page (the ACT surface):
 * the permission rows, the banner each redirect status resolves to, and the
 * operable sub-surfaces the page links to.
 *
 * Split out of settings/index.astro on 2026-09-11 (review 2026-09-10,
 * Architecture 3). Pure; no I/O, so the page keeps every read and every write.
 */

import {
  permissionKinds,
  resolveRoutineLevel,
  sendActionClassOf,
  type RejectionCode,
} from '../../operator/entitlement-compiler'
import type { LiveLevels } from './permission-change'
import { NOT_SET, kindLabel, levelPhrase, routineLevelPhrase } from './tier-language'

/** One kind of action on the page: its level, its routines, what may be picked. */
export interface PermissionControl {
  actionClass: string
  label: string
  routines: readonly string[]
  level: string
  /** Options for the select, or null when there is no other level to pick. */
  choices: { value: string; label: string; selected: boolean }[] | null
}

export interface PermissionRows {
  controls: PermissionControl[]
  /** Routines nothing on the page can move, each with its level as text. */
  fixed: { routine: string; level: string }[]
}

/** The permission rows, from the same live levels the Duties page reads. */
export function permissionRows(
  { grid, live }: Pick<LiveLevels, 'grid' | 'live'>,
  vertical: string | null
): PermissionRows {
  const kinds = permissionKinds(grid, live, vertical)
  const controls = kinds.map(({ actionClass, routines, level, options }) => {
    const current = level ?? NOT_SET
    // The level in force always shows, even one that cannot be picked here.
    const shown = (options as readonly string[]).includes(current) ? options : [current, ...options]
    // With nothing set, a lone "refused" is the answer already given.
    const movable = options.some((o) => o !== (level ?? 'refused'))
    return {
      actionClass,
      label: kindLabel(actionClass),
      routines,
      level: levelPhrase(current),
      choices: movable
        ? shown.map((o) => ({
            value: o === NOT_SET ? '' : o,
            label: levelPhrase(o),
            selected: o === current,
          }))
        : null,
    }
  })
  const movedByKind = new Set<string | null>(kinds.map((k) => k.actionClass))
  const fixed = grid.rows
    .filter((row) => !movedByKind.has(sendActionClassOf(row)))
    .map((row) => ({
      routine: row.routine,
      level: routineLevelPhrase(resolveRoutineLevel(row, live)),
    }))
  return { controls, fixed }
}

export type Banner = { text: string; tone: 'success' | 'error' | 'info' }

// Actionable reason copy for `status=failed`. Unknown reasons collapse to a
// generic retry message rather than leaking a raw reason code to the client.
const FAILED_REASONS: Record<string, string> = {
  missing_refresh_token:
    'The client system connected but did not return offline access. Remove the client system and reconnect, approving offline access when prompted.',
  denied: 'The permission request was declined. Reconnect and approve access to finish.',
  scope_mismatch:
    'The permissions granted did not match what the client system needs. Reconnect and approve the full set.',
}

function resolveBanner(status: string | null, reason: string | null): Banner | null {
  if (!status) return null
  if (status === 'connected') return { text: 'Client system connected.', tone: 'success' }
  if (status === 'failed') {
    const specific = reason ? FAILED_REASONS[reason] : null
    return {
      text:
        specific ??
        'We could not connect the client system. Try again, or contact us if the problem persists.',
      tone: 'error',
    }
  }
  return null
}

const NOT_CHANGEABLE =
  'That setting cannot be changed here. Nothing was changed. Contact us if you expected it to work.'

/** One banner for every way a change can be refused before the Operator is asked. */
const REJECTION_TEXT: Readonly<Record<RejectionCode, string>> = {
  above_limit:
    'That level is above the limit set for this kind of action. Nothing was changed. Changing the limit is a scope conversation with us, not a settings change.',
  asks_first_unavailable: 'Asks first cannot be chosen here. Nothing was changed.',
  invalid_level: 'Choose a level to change this setting. Nothing was changed.',
  not_changeable: NOT_CHANGEABLE,
  persona_missing: NOT_CHANGEABLE,
  unknown_exposure_key: NOT_CHANGEABLE,
}

const PAUSE_BANNERS: Record<string, Banner> = {
  paused: { text: 'The Operator is paused. It stays off until an admin resumes it.', tone: 'info' },
  resumed: { text: 'The Operator is resumed and running.', tone: 'success' },
  pause_reason_required: { text: 'A reason is required to pause or resume.', tone: 'error' },
  pause_gate_unreachable: {
    text: 'We could not reach the Operator to change its state. Nothing was changed. Try again, or contact us if the problem persists.',
    tone: 'error',
  },
  pause_not_operable: {
    text: 'Pause and resume are not enabled for your account yet.',
    tone: 'error',
  },
  pause_invalid_action: { text: 'Invalid pause action.', tone: 'error' },
  entitlement_applied: {
    text: 'Done. The new level is in force, and the change is in the Activity log.',
    tone: 'success',
  },
  entitlement_no_change: { text: 'It is already set that way.', tone: 'info' },
  entitlement_reason_required: { text: 'A reason is required to change a setting.', tone: 'error' },
  entitlement_not_operable: {
    text: 'Changing permissions is not enabled for your account yet.',
    tone: 'error',
  },
  entitlement_config_unreadable: {
    text: 'We could not read this Operator configuration. Nothing was changed.',
    tone: 'error',
  },
  entitlement_unconfirmed: {
    text: 'We could not confirm whether the Operator made this change. Try again, or contact us if the problem persists.',
    tone: 'error',
  },
  entitlement_failed: {
    text: 'We could not reach the Operator to change this setting. Nothing was changed. Try again, or contact us if the problem persists.',
    tone: 'error',
  },
}

/** What the route puts before a rejection code. */
export const REJECTED = 'entitlement_rejected_'

/**
 * The banner for a `?status=` redirect: pause and entitlement outcomes first,
 * then the connect-flow statuses (with `reason` narrowing the failed copy).
 */
export function resolveSettingsBanner(status: string | null, reason: string | null): Banner | null {
  const code = status?.startsWith(REJECTED) ? status.slice(REJECTED.length) : null
  if (code !== null && Object.hasOwn(REJECTION_TEXT, code)) {
    return { text: REJECTION_TEXT[code as RejectionCode], tone: 'error' }
  }
  return (status && PAUSE_BANNERS[status]) || resolveBanner(status, reason)
}

// The operable sub-surfaces. Each links to an existing page; a client (or an
// OAuth redirect) always lands somewhere real.
//
// "Advanced" was removed here by #1966 because its resolver failed by
// construction for every customer and the page rendered a raw configuration
// error — a link to a broken page is worse than no link. Both halves of that
// are fixed (#2089): the resolver validates the editable surface and tolerates
// the locked fields the projection cannot carry (#1965), and the page no
// longer reports a change as applied when nothing was written. It also now
// carries the output-shape authoring form, which is the one control here that
// reaches the running Operator (ADR 0083).
export function settingsLinks(
  operatorBase: string
): ReadonlyArray<{ href: string; label: string; description: string }> {
  return [
    {
      href: `${operatorBase}/connections`,
      label: 'Client systems',
      description:
        'The client systems your Operator works with. Connect a new one or review what is linked.',
    },
    {
      href: `${operatorBase}/settings/users`,
      label: 'Team access',
      description: 'Who can see and manage this Operator, and what each person can do.',
    },
    {
      href: `${operatorBase}/settings/advanced`,
      label: 'Advanced',
      description:
        'Describe how your Operator should sound and shape its work, and review the rest of its configuration.',
    },
  ]
}
