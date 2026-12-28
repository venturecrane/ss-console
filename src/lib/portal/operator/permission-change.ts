/**
 * A permission change: runtime transport + governance ledger (#2003 Q7).
 *
 * One governed path from a Named Administrator's click to the running
 * Operator, modeled exactly as the pause (Q6) is modeled:
 *
 *   compile (letter ceiling + vertical floor, both non-raisable)
 *     →  governance row (status `submitted`)
 *     →  Machine gate (POST /entitlement/set — the runtime override store)
 *     →  the row closed: `applied`, or `abandoned` when the Machine refused
 *
 * Captain ruling 2026-07-28: the within-ceiling entitlement level is
 * CLIENT-OWNED RUNTIME POSTURE, not an edit to authored config. The authored
 * ceiling stays in git (`entitlements.exposure_ceiling`, gate (i) of the
 * commitments suite); the setting underneath it lives in the Machine's
 * volume-backed override store, takes effect on the next tool call, and
 * survives restart and reprovision. The Machine clamps every set to the
 * authored ceiling itself — the console is trusted for WHO, never for HOW FAR.
 *
 * The row is written BEFORE the Machine is asked, so a level can never change on
 * an Operator with no record of who changed it. If the row cannot be written the
 * Machine is not asked. Only `applied` is a change made: `abandoned` means the
 * Machine refused it, and `submitted` left standing means nobody knows whether
 * the Machine took it. The first is never shown to a client as made, and the
 * second is reported to SMD (the `unknown` outcome), then settled as soon as the
 * portal next learns the seat's live levels (`readLiveLevels`). The portal
 * activity feed unions the applied rows alongside pause events.
 *
 * The PR-based delivery leg this module previously carried (compile → yaml
 * edit → reviewable PR, #2020) is superseded and removed — one path only.
 */

import type { D1Database } from '@cloudflare/workers-types'
import { machineBaseUrl } from '../../operator/machine-url'
import { captureError } from '../../observability/sentry'
import {
  compileTierChange,
  liveTierOf,
  type LiveExposure,
  type Rejection,
  type TierChangeDelta,
} from '../../operator/entitlement-compiler'
import type { RoutineGrid } from '../../operator/routine-grid'
import { deriveRuntimeReadKey } from '../../operator/runtime-read-transport'
import { resolveCustomerFlyApp } from '../../operator/fly-app-registry'
import type { CustomerConfigRow } from '../customer-config'

export interface PermissionGateEnv {
  OPERATOR_MCP_WEBHOOK_SECRET?: string
  OPERATOR_RUNTIME_READ_URL?: string
}

export interface TierChangeActor {
  userId: string
  email: string
  role: string
}

export interface TierChangeInput {
  entityId: string
  customerSlug: string
  routine: string
  targetTier: string
  reason: string
  vertical: string | null
  actor: TierChangeActor
  source: 'portal' | 'admin'
}

export type TierChangeOutcome =
  | { kind: 'applied'; delta: TierChangeDelta }
  | { kind: 'noop'; delta: TierChangeDelta }
  | { kind: 'rejected'; rejections: readonly Rejection[] }
  /** The Operator did not take the change. */
  | { kind: 'failed'; error: string }
  /** The Operator may have taken it: its row stays `submitted`, and SMD must hear. */
  | { kind: 'unknown'; changeId: string; error: string }

export interface GateEntitlementResult {
  applied: { action_class: string; ceiling: string }[]
  persona: string
  updated_at: string
}

/** True when the entitlement transport can reach a Machine (secret + URL present). */
function isEntitlementConfigured(env: PermissionGateEnv): boolean {
  return (
    typeof env.OPERATOR_MCP_WEBHOOK_SECRET === 'string' &&
    env.OPERATOR_MCP_WEBHOOK_SECRET.length > 0 &&
    typeof env.OPERATOR_RUNTIME_READ_URL === 'string' &&
    env.OPERATOR_RUNTIME_READ_URL.length > 0
  )
}

/**
 * A compiled exposure change as the gate speaks it. `to: null` (deauthorize —
 * the flag-only target) maps to `refused`: the override store has no delete
 * verb, and a refused send class is enforcement-equivalent to the unauthored
 * key (ADR 0056 fail-closed) the authored-config model expressed by absence.
 */
export function gateChangesOf(delta: TierChangeDelta): { action_class: string; ceiling: string }[] {
  return delta.exposureChanges.map((c) => ({
    action_class: c.actionClass,
    ceiling: c.to ?? 'refused',
  }))
}

/** The change certainly did not take effect; any other error leaves that unknown. */
class ChangeRefused extends Error {}

/**
 * Proxy the compiled change to the customer's Machine gate. Throws on any
 * failure: a change the Machine did not acknowledge must never be reported as
 * applied. ChangeRefused when it was never sent, or the gate answered 4xx,
 * which it does only before writing (409 is its own clamp refusing a raise
 * above the authored ceiling). A lost connection, a 5xx (the gate's own, or the
 * proxy's in front of it) or an answer that does not confirm every change can
 * each follow a write, so those throw a plain Error.
 */
async function setEntitlementOnMachine(
  env: PermissionGateEnv,
  customerSlug: string,
  body: {
    persona: string
    changes: { action_class: string; ceiling: string }[]
    actor_id: string
    reason: string
  }
): Promise<GateEntitlementResult> {
  if (!isEntitlementConfigured(env)) {
    throw new ChangeRefused(
      'entitlement transport not configured (OPERATOR_MCP_WEBHOOK_SECRET / URL unset)'
    )
  }
  const app = resolveCustomerFlyApp(customerSlug)
  if (!app) throw new ChangeRefused(`entitlement: unknown customer ${customerSlug}`)

  const bearer = await deriveRuntimeReadKey(env.OPERATOR_MCP_WEBHOOK_SECRET!, customerSlug)
  const url = `${machineBaseUrl(env.OPERATOR_RUNTIME_READ_URL!, app)}/entitlement/set`
  const resp = await fetch(url, {
    method: 'POST',
    headers: { Authorization: `Bearer ${bearer}`, 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!resp.ok) {
    const detail = await resp.text().catch(() => '')
    const message = `gate entitlement set failed: ${resp.status} ${detail.slice(0, 200)}`
    throw resp.status < 500 ? new ChangeRefused(message) : new Error(message)
  }
  const data: Partial<GateEntitlementResult> = await resp.json()
  const applied = Array.isArray(data.applied) ? data.applied : []
  // The Machine echoes the rows it actually wrote. Compare it to what we sent
  // (ss#2314): a 200 whose echo is empty or partial means the seat dropped a
  // change — the shape an override key it cannot index takes when it does not
  // 409 — and recording that as `applied` would put a posture in the client's
  // ledger that the runtime never took.
  const missing = unacknowledgedChanges(body.changes, applied)
  if (missing.length > 0) {
    throw new Error(
      `gate entitlement set incomplete: the Operator acknowledged ${applied.length} of ` +
        `${body.changes.length} changes (unconfirmed: ${missing.join(', ')})`
    )
  }
  return { applied, persona: data.persona ?? body.persona, updated_at: data.updated_at ?? '' }
}

/**
 * Requested changes the Machine's echo does not confirm at the exact ceiling
 * we asked for. Order-independent; an echo carrying extra rows is fine (the
 * batch is atomic seat-side, so extras are other personas' rows, never a
 * substitution for ours).
 */
export function unacknowledgedChanges(
  requested: readonly { action_class: string; ceiling: string }[],
  applied: readonly { action_class: string; ceiling: string }[]
): string[] {
  const seen = new Set(applied.map((a) => `${a.action_class}=${a.ceiling}`))
  return requested
    .filter((c) => !seen.has(`${c.action_class}=${c.ceiling}`))
    .map((c) => `${c.action_class}=${c.ceiling}`)
}

/** Write the change down as asked for, before the Operator is asked. Returns its id. */
async function recordSubmitted(
  db: D1Database,
  input: TierChangeInput,
  delta: TierChangeDelta
): Promise<string> {
  const id = crypto.randomUUID()
  await db
    .prepare(
      'INSERT INTO operator_permission_changes ' +
        '(id, entity_id, customer_slug, routine, from_tier, to_tier, delta_json, actor_user_id, ' +
        "actor_email, actor_role, source, reason, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'submitted')"
    )
    .bind(
      id,
      input.entityId,
      input.customerSlug,
      delta.routine,
      delta.fromTier,
      delta.toTier,
      JSON.stringify(delta.exposureChanges),
      input.actor.userId,
      input.actor.email,
      input.actor.role,
      input.source,
      input.reason
    )
    .run()
  return id
}

async function closeChange(
  db: D1Database,
  id: string,
  status: 'applied' | 'abandoned'
): Promise<void> {
  await db
    .prepare('UPDATE operator_permission_changes SET status = ? WHERE id = ?')
    .bind(status, id)
    .run()
}

const messageOf = (err: unknown): string => (err instanceof Error ? err.message : String(err))

/**
 * Execute one tier change end to end: compile, record, apply on the Machine,
 * close the record. `applied` is returned only once the Machine has confirmed
 * the level and the row says so. A database error on the first write is thrown:
 * nothing was changed, and the Machine was never asked.
 */
export async function applyTierChange(
  db: D1Database,
  env: PermissionGateEnv,
  deps: { grid: RoutineGrid; live: LiveExposure },
  input: TierChangeInput
): Promise<TierChangeOutcome> {
  const compiled = compileTierChange(deps.grid, deps.live, {
    routine: input.routine,
    targetTier: input.targetTier,
    vertical: input.vertical,
  })
  if (!compiled.ok) return { kind: 'rejected', rejections: compiled.rejections }
  const delta = compiled.delta
  if (delta.noop) return { kind: 'noop', delta }

  const changeId = await recordSubmitted(db, input, delta)
  let refusal: string | null = null
  try {
    await setEntitlementOnMachine(env, input.customerSlug, {
      persona: deps.live.personaSlug,
      changes: gateChangesOf(delta),
      actor_id: input.actor.email,
      reason: input.reason,
    })
  } catch (err) {
    if (!(err instanceof ChangeRefused)) return { kind: 'unknown', changeId, error: messageOf(err) }
    refusal = err.message
  }

  try {
    await closeChange(db, changeId, refusal === null ? 'applied' : 'abandoned')
  } catch (err) {
    return { kind: 'unknown', changeId, error: `entry not closed: ${messageOf(err)}` }
  }
  return refusal === null ? { kind: 'applied', delta } : { kind: 'failed', error: refusal }
}

export interface LiveOverrideReadEnv {
  OPERATOR_RUNTIME_READ_SECRET?: string
  OPERATOR_RUNTIME_READ_URL?: string
}

/**
 * Outcome of reading the Machine's live override store, as a state the caller
 * can render honestly (ss#2314). The old `Record | null` return collapsed four
 * different situations into two values: an empty map meant BOTH "no overrides
 * are set" and "the persona name did not match anything on the seat", and null
 * meant BOTH "this seat has no read transport configured" and "the read
 * failed" — so a display fell back to authored-only config without ever being
 * able to say the live posture was unknown.
 */
type LiveOverrideRead =
  /** The seat answered. `overrides` may legitimately be empty. */
  | { status: 'ok'; overrides: Record<string, string> }
  /** No read transport for this seat — the live posture was never asked for. */
  | { status: 'unconfigured' }
  /** The seat was asked and did not answer usably. */
  | { status: 'unavailable'; detail: string }
  /** The seat answered about OTHER personas only — a config/identity defect. */
  | { status: 'persona_mismatch'; requested: string; seatPersonas: string[] }

/**
 * Project the seat's `/runtime/entitlements` payload onto one persona.
 *
 * Split out so the caller stays inside the complexity ceiling, and because the
 * persona discrimination is the interesting half: an empty projection is only
 * "no overrides are set" when the seat reported NO personas at all or reported
 * the one we asked about. If it reported rows under other names, the client's
 * overrides are being enforced somewhere we cannot see them (ss#2314).
 */
function projectOverridesForPersona(
  entries: readonly { persona?: string; action_class?: string; ceiling?: string }[],
  personaSlug: string
): LiveOverrideRead {
  const out: Record<string, string> = {}
  const seatPersonas = new Set<string>()
  for (const entry of entries) {
    if (typeof entry.persona === 'string') seatPersonas.add(entry.persona)
    if (entry.persona === personaSlug && entry.action_class && entry.ceiling) {
      out[entry.action_class] = entry.ceiling
    }
  }
  if (seatPersonas.size > 0 && !seatPersonas.has(personaSlug)) {
    return { status: 'persona_mismatch', requested: personaSlug, seatPersonas: [...seatPersonas] }
  }
  return { status: 'ok', overrides: out }
}

/**
 * Read the Machine's live override store (`GET /runtime/entitlements`).
 * Private: `readLiveLevels` is how the portal learns a seat's levels.
 *
 * Every non-`ok` status means the displayed tier is the AUTHORED one and the
 * enforced one is unknown — the caller must not present it as the live
 * posture. Enforcement is Machine-side regardless; this is a display path, and
 * its failure mode is a wrong-looking safety control, not a wrong enforcement.
 */
async function readLiveOverrides(
  env: LiveOverrideReadEnv,
  customerSlug: string,
  personaSlug: string
): Promise<LiveOverrideRead> {
  const secret = env.OPERATOR_RUNTIME_READ_SECRET
  const urlTemplate = env.OPERATOR_RUNTIME_READ_URL
  if (typeof secret !== 'string' || secret.length === 0) return { status: 'unconfigured' }
  if (typeof urlTemplate !== 'string' || urlTemplate.length === 0) {
    return { status: 'unconfigured' }
  }
  const app = resolveCustomerFlyApp(customerSlug)
  if (!app) return { status: 'unconfigured' }
  try {
    const bearer = await deriveRuntimeReadKey(secret, customerSlug)
    const resp = await fetch(`${machineBaseUrl(urlTemplate, app)}/runtime/entitlements`, {
      headers: { Authorization: `Bearer ${bearer}`, 'X-Tenant-Slug': customerSlug },
    })
    if (!resp.ok) return { status: 'unavailable', detail: `runtime read ${resp.status}` }
    const data: {
      entries?: { persona?: string; action_class?: string; ceiling?: string }[]
    } = await resp.json()
    return projectOverridesForPersona(Array.isArray(data.entries) ? data.entries : [], personaSlug)
  } catch (err) {
    return {
      status: 'unavailable',
      detail: err instanceof Error ? err.message : 'runtime read failed',
    }
  }
}

/** A seat's routines and the exposure they run at: authored, with live overrides on top. */
export interface LiveLevels {
  grid: RoutineGrid
  live: LiveExposure
  overrides: Record<string, string>
  /** Only `ok` means `live` is what the Machine enforces; otherwise it is the authored posture. */
  status: LiveOverrideRead['status']
}

/**
 * The one step by which the portal learns a seat's live levels, for a page or a
 * change. Knowing them is also what settles an earlier change nobody could
 * confirm, so that happens here and nowhere else; a failure to settle is
 * reported to SMD and never reaches the caller. Null when the seat has no grid.
 */
export async function readLiveLevels(
  db: D1Database,
  env: LiveOverrideReadEnv,
  customerSlug: string,
  config: Pick<CustomerConfigRow, 'routine_grid' | 'personas'>
): Promise<LiveLevels | null> {
  const grid = config.routine_grid
  if (!grid) return null
  const authored = config.personas.find((p) => p.slug === grid.persona)?.entitlements.exposure
  const read = await readLiveOverrides(env, customerSlug, grid.persona)
  const overrides = read.status === 'ok' ? read.overrides : {}
  const live = { personaSlug: grid.persona, exposure: { ...authored, ...overrides } }
  if (read.status === 'ok') {
    try {
      await settleTaken(db, customerSlug, grid, live)
    } catch (err) {
      captureError(err, 'portal/operator/permission-change')
    }
  }
  return { grid, live, overrides, status: read.status }
}

/**
 * Mark `applied` each unconfirmed change the Machine turns out to have taken:
 * its routine is at the level it asked for. Only the newest such row, and only
 * when no later change was applied, because a later one already explains the
 * level and an older row would show the client a change that never happened.
 */
async function settleTaken(
  db: D1Database,
  customerSlug: string,
  grid: RoutineGrid,
  live: LiveExposure
): Promise<void> {
  const { results } = await db
    .prepare(
      'SELECT DISTINCT routine, to_tier FROM operator_permission_changes ' +
        "WHERE customer_slug = ? AND status = 'submitted'"
    )
    .bind(customerSlug)
    .all<{ routine: string; to_tier: string }>()
  for (const { routine, to_tier } of results) {
    const row = grid.rows.find((r) => r.routine === routine)
    if (!row || liveTierOf(row, live) !== to_tier) continue
    await db
      .prepare(
        "UPDATE operator_permission_changes SET status = 'applied' WHERE rowid = (" +
          'SELECT MAX(rowid) FROM operator_permission_changes ' +
          "WHERE customer_slug = ?1 AND routine = ?2 AND to_tier = ?3 AND status = 'submitted') " +
          'AND NOT EXISTS (SELECT 1 FROM operator_permission_changes AS later ' +
          "WHERE later.customer_slug = ?1 AND later.routine = ?2 AND later.status = 'applied' " +
          'AND later.rowid > operator_permission_changes.rowid)'
      )
      .bind(customerSlug, routine, to_tier)
      .run()
  }
}

export interface PermissionChangeRow {
  id: string
  routine: string
  from_tier: string
  to_tier: string
  actor_email: string
  actor_role: string
  source: string
  reason: string
  status: string
  pr_url: string | null
  created_at: string
}

/** Changes an Operator took, newest first. One refused or unconfirmed is never listed. */
export async function listPermissionChanges(
  db: D1Database,
  customerSlug: string,
  limit = 50
): Promise<PermissionChangeRow[]> {
  const res = await db
    .prepare(
      'SELECT id, routine, from_tier, to_tier, actor_email, actor_role, source, reason, ' +
        'status, pr_url, created_at FROM operator_permission_changes ' +
        "WHERE customer_slug = ? AND status = 'applied' ORDER BY created_at DESC LIMIT ?"
    )
    .bind(customerSlug, limit)
    .all<PermissionChangeRow>()
  return res.results ?? []
}
