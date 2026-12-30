/**
 * What the Operator may do, by kind of action: the level in force, the levels
 * an administrator may pick, and the change a pick compiles to (#2003, ADR 0075).
 *
 * A routine has no level of its own. It names the kind of action it sends
 * under (`enforcement.exposure_keys`), and the seat enforces one level per kind,
 * so every routine on a kind moves together. The unit of change here is
 * therefore the kind.
 *
 * PURE: no I/O, no D1. Persisting a change and delivering it to the Machine is
 * `src/lib/portal/operator/permission-change.ts`.
 *
 * What bounds a pick, the tightest winning, none raisable from the portal:
 *   - the seat's own bound for the kind (`exposure_ceiling`, else the authored
 *     exposure, else refused), which the Machine clamps to independently
 *     (`shared/exposure_override.py` max_allowed);
 *   - the agreement's ceiling for EVERY routine on the kind, because the change
 *     moves them all;
 *   - the vertical floor (ADR 0025; empty today, ADR 0073).
 *
 * `confirm` is never a pick. A send at that level waits for a yes over the
 * owner's Telegram channel, and the portal's projection of a seat does not carry
 * whether it has one, so a pick could leave sends waiting on nobody. A seat
 * whose file already says `confirm` still shows it.
 */

import {
  changeDirection,
  getVerticalFloor,
  isCeiling,
  restrictiveness,
  type Ceiling,
  type ChangeDirection,
} from './vertical-floors'
import type { RoutineGrid, RoutineGridRow, RoutineTier } from './routine-grid'
import { EXPOSURE_ACTION_CLASSES, type AuthoredExposureActionClass } from './customer-yaml/types'

/** The four levels, least to most the Operator does on its own. */
const LEVELS: readonly Ceiling[] = ['refused', 'draft_for_review', 'confirm', 'autonomous']

/** The agreement's three routine words, as levels on the one scale. */
const TIER_LEVEL: Readonly<Record<RoutineTier, Ceiling>> = {
  'flag-only': 'refused',
  'prepare-and-route': 'draft_for_review',
  'auto-handle': 'autonomous',
}

/** A persona's levels by kind of action, as the seat holds them. */
export interface LiveExposure {
  personaSlug: string
  /** The level in force; a kind nobody set is absent, and absent means no. */
  exposure: Readonly<Record<string, Ceiling>>
  /** The most the seat accepts for a kind; absent means `refused`. */
  bounds: Readonly<Record<string, Ceiling>>
  /** False when the seat did not answer, so `exposure` is only what is on file. */
  confirmed: boolean
}

interface AuthoredPersona {
  slug: string
  entitlements: {
    exposure?: Readonly<Partial<Record<string, Ceiling>>>
    exposure_ceiling?: Readonly<Partial<Record<string, Ceiling>>>
  }
}

const mostRestrictive = (levels: readonly Ceiling[]): Ceiling =>
  levels.reduce((a, b) => (restrictiveness(b) > restrictiveness(a) ? b : a))

/**
 * A persona's levels: the settings file, with the seat's saved changes on top.
 * A saved change above its bound is narrowed to it, as the seat itself does
 * (`effective_exposure`), so a page never shows more than is enforced.
 * `null` for the saved changes says the seat could not be asked for them.
 */
export function levelsOf(
  persona: AuthoredPersona | null,
  overrides: Readonly<Record<string, string>> | null = {}
): LiveExposure {
  const exposure: Record<string, Ceiling> = {}
  const bounds: Record<string, Ceiling> = {}
  for (const kind of EXPOSURE_ACTION_CLASSES) {
    const authored = persona?.entitlements.exposure?.[kind]
    const bound = persona?.entitlements.exposure_ceiling?.[kind] ?? authored ?? 'refused'
    const saved = overrides?.[kind]
    const level = isCeiling(saved) ? mostRestrictive([saved, bound]) : authored
    bounds[kind] = bound
    if (level) exposure[kind] = level
  }
  return { personaSlug: persona?.slug ?? '', exposure, bounds, confirmed: overrides !== null }
}

/** True when a grid key names a kind of action the seat can hold a level for. */
function isKindOfAction(key: string): key is AuthoredExposureActionClass {
  return (EXPOSURE_ACTION_CLASSES as readonly string[]).includes(key)
}

/**
 * The kind of action a routine's level comes from: the one exposure key that is
 * not internal bookkeeping. Null when it has none, so nothing here can move it.
 */
export function sendActionClassOf(row: RoutineGridRow): string | null {
  return Object.keys(row.enforcement.exposure_keys).find((k) => k !== 'internal_write') ?? null
}

/** The most the agreement lets a routine do, on the one scale. */
export function agreedLimitOf(row: RoutineGridRow): Ceiling {
  return TIER_LEVEL[row.ceiling_tier]
}

export interface RoutineLevel {
  /** Null when nobody has permitted the routine's kind of action: not a level. */
  level: Ceiling | null
  /**
   * The grid key the seat cannot hold a level for, or null. A config defect,
   * kept apart from `level: null` so it is never shown as a posture (ss#2314).
   */
  unknownActionClass: string | null
}

/**
 * The level a routine runs at now, from the live levels and never from the
 * grid's recorded starting point.
 *
 * A routine with no send kind stands at its agreed level wherever it may write.
 * `internal_write` has two outcomes at the enforcement point, executes or
 * refused: `draft_for_review` EXECUTES (plugins/hermes-smd-trust/enforce.py
 * `_enforce_resolved`), so there is no third state to show. Where the write is
 * refused or unset the routine does nothing, which is not a level either.
 */
export function resolveRoutineLevel(row: RoutineGridRow, live: LiveExposure): RoutineLevel {
  const kind = sendActionClassOf(row)
  if (kind === null) {
    const write = live.exposure['internal_write'] ?? 'refused'
    return {
      level: write === 'refused' ? null : TIER_LEVEL[row.start_tier],
      unknownActionClass: null,
    }
  }
  if (!isKindOfAction(kind)) return { level: null, unknownActionClass: kind }
  return { level: live.exposure[kind] ?? null, unknownActionClass: null }
}

/** One kind of action an administrator can change, with everything it moves. */
export interface PermissionKind {
  actionClass: AuthoredExposureActionClass
  /** Every routine whose level is this kind's level, in grid order. */
  routines: readonly string[]
  /** The level in force; null when nobody has set one, which means no. */
  level: Ceiling | null
  /** The most that may be picked: the tightest of the bounds above. */
  limit: Ceiling
  /** What may be picked, least to most. `compileLevelChange` accepts only these. */
  options: readonly Ceiling[]
}

/** The kinds of action the seat's routines depend on, in the shared kind order. */
export function permissionKinds(
  grid: RoutineGrid,
  live: LiveExposure,
  vertical: string | null
): PermissionKind[] {
  return EXPOSURE_ACTION_CLASSES.flatMap((actionClass) => {
    const rows = grid.rows.filter((r) => sendActionClassOf(r) === actionClass)
    if (rows.length === 0) return []
    const limit = mostRestrictive([
      live.bounds[actionClass] ?? 'refused',
      getVerticalFloor(vertical, actionClass) ?? 'autonomous',
      ...rows.map(agreedLimitOf),
    ])
    return [
      {
        actionClass,
        routines: rows.map((r) => r.routine),
        level: live.exposure[actionClass] ?? null,
        limit,
        options: LEVELS.filter(
          (l) => l !== 'confirm' && restrictiveness(l) >= restrictiveness(limit)
        ),
      },
    ]
  })
}

export type RejectionCode =
  | 'above_limit'
  | 'asks_first_unavailable'
  | 'invalid_level'
  | 'not_changeable'
  | 'persona_missing'
  | 'unknown_exposure_key'

export interface Rejection {
  code: RejectionCode
  message: string
}

/** A request to move one kind of action to one level. */
export interface LevelRequest {
  actionClass: string
  level: string
}

export interface LevelChange {
  personaSlug: string
  actionClass: AuthoredExposureActionClass
  /** Null when nobody had set a level. */
  from: Ceiling | null
  to: Ceiling
  direction: ChangeDirection
}

export type LevelChangeResult =
  | { kind: 'change'; change: LevelChange }
  | { kind: 'noop' }
  | { kind: 'rejected'; rejection: Rejection }

const reject = (code: RejectionCode, message: string): LevelChangeResult => ({
  kind: 'rejected',
  rejection: { code, message },
})

/** Compile a pick into the one change the seat must take, or say why not. */
export function compileLevelChange(
  grid: RoutineGrid,
  live: LiveExposure,
  request: LevelRequest & { vertical: string | null }
): LevelChangeResult {
  const { actionClass, level } = request
  if (live.personaSlug !== grid.persona) {
    return reject('persona_missing', `grid names "${grid.persona}", config "${live.personaSlug}"`)
  }
  if (!isKindOfAction(actionClass)) {
    return reject('unknown_exposure_key', `"${actionClass}" is not a kind the seat can enforce`)
  }
  const kind = permissionKinds(grid, live, request.vertical).find(
    (k) => k.actionClass === actionClass
  )
  if (!kind) return reject('not_changeable', `no routine depends on "${actionClass}"`)
  if (!isCeiling(level)) return reject('invalid_level', `"${level}" is not a level`)
  // Unset and refused are the same answer at the seat, so neither is a change from the other.
  const from = kind.level ?? 'refused'
  // The level on file is no reason to skip a change the seat may need: it may hold a saved one.
  if (level === from && live.confirmed) return { kind: 'noop' }
  if (restrictiveness(level) < restrictiveness(kind.limit)) {
    return reject('above_limit', `${actionClass} may go no further than ${kind.limit}`)
  }
  if (!kind.options.includes(level)) {
    return reject('asks_first_unavailable', `${actionClass} cannot be set to ${level} here`)
  }
  return {
    kind: 'change',
    change: {
      personaSlug: live.personaSlug,
      actionClass,
      from: kind.level,
      to: level,
      direction: changeDirection(from, level),
    },
  }
}

/**
 * The request a Settings page served before 2026-12-29 makes: a routine and one
 * of its three words. Read as the kind of action that routine depends on, which
 * is what it always set. Remove one release after the page stopped sending it.
 */
export function requestFromRoutineForm(
  grid: RoutineGrid,
  routine: string,
  tier: string
): LevelRequest | null {
  const row = grid.rows.find((r) => r.routine === routine)
  const actionClass = row ? sendActionClassOf(row) : null
  if (actionClass === null) return null
  return {
    actionClass,
    level: Object.hasOwn(TIER_LEVEL, tier) ? TIER_LEVEL[tier as RoutineTier] : tier,
  }
}
