import type { APIRoute } from 'astro'
import { env } from 'cloudflare:workers'
import { captureError } from '../../../../../../lib/observability/sentry'
import { resolveOperatorAccess } from '../../../../../../lib/portal/operator-access'
import { getCustomerConfigBySlug } from '../../../../../../lib/portal/customer-config'
import { clientRolePermits } from '../../../../../../lib/portal/operator/client-rbac'
import { resolveDomainSurfaceMode } from '../../../../../../lib/portal/operator/domain-surface'
import { REJECTED } from '../../../../../../lib/portal/operator/settings-page'
import {
  requestFromRoutineForm,
  type LevelRequest,
} from '../../../../../../lib/operator/entitlement-compiler'
import {
  applyLevelChange,
  readLiveLevels,
  type LiveLevels,
  type LevelChangeOutcome,
} from '../../../../../../lib/portal/operator/permission-change'

/**
 * POST /api/portal/products/operator/[instance]/entitlement — the entitlement
 * dial (#2003, A&P diligence reply Q7; agreement §2.4-2.5).
 *
 * Form fields: actionClass, level, reason (all required). A page served before
 * 2026-12-29 sends routine and targetTier instead; it is read as the kind of
 * action that routine depends on, for one release.
 *
 * A Named Administrator's change is RUNTIME POSTURE (Captain ruling
 * 2026-07-28): one level for one kind of action, applied on the running Machine
 * through the gate (POST /entitlement/set, the same console-proxy trust
 * boundary as the pause), and enforced from the next tool
 * call. The authored ceiling in git is non-raisable from here — the compiler
 * refuses above-ceiling targets, and the Machine's own clamp refuses them
 * independently. Every change is recorded with who/when/why and unioned into
 * the activity feed.
 *
 * Enforcement chain:
 *  1. resolveOperatorAccess — Clerk session, entity binding, live
 *     subscription, role ∈ {principal}
 *  2. `trust` authority domain must be client-operable AND the role matrix
 *     must permit; unauthored authority = managed = refused (fail-closed)
 *  3. compileLevelChange: the agreed limit of every routine on the kind, the
 *     seat's own bound and the vertical floor, none raisable
 *  4. Written down first, then the Machine, then marked applied or abandoned;
 *     an outcome nobody could confirm is reported to SMD (the Machine re-clamps
 *     as defense in depth)
 */

const OPERATOR_LANDING = '/portal/products/operator'

function redirectToSettings(instance: string, status: string): Response {
  return new Response(null, {
    status: 303,
    headers: {
      Location: `${OPERATOR_LANDING}/${instance}/settings?status=${encodeURIComponent(status)}`,
    },
  })
}

export const POST: APIRoute = async ({ params, request, locals }) => {
  const instance = typeof params.instance === 'string' ? params.instance : ''
  if (instance === '') return new Response('Not found', { status: 404 })

  const access = await resolveOperatorAccess(env.DB, locals, {
    allowedRoles: ['principal'],
    customerSlug: instance,
  })
  if (access.kind === 'redirect') return new Response('Forbidden', { status: 403 })

  const config = await getCustomerConfigBySlug(env.DB, instance)
  const mode = resolveDomainSurfaceMode(
    config?.authority ?? null,
    'trust',
    clientRolePermits(access.roles, 'trust')
  )
  if (mode !== 'operable') return redirectToSettings(instance, 'entitlement_not_operable')

  const formData = await request.formData()
  const field = (name: string): string => {
    const v = formData.get(name)
    return typeof v === 'string' ? v.trim() : ''
  }
  const reason = field('reason')
  if (reason === '') return redirectToSettings(instance, 'entitlement_reason_required')

  const levels = await levelsToChangeFrom(instance, config)
  if (!levels) return redirectToSettings(instance, 'entitlement_config_unreadable')

  const requested: LevelRequest | null =
    field('routine') === ''
      ? { actionClass: field('actionClass'), level: field('level') }
      : requestFromRoutineForm(levels.grid, field('routine'), field('targetTier'))
  if (!requested) return redirectToSettings(instance, `${REJECTED}not_changeable`)

  const outcome = await applyLevelChange(
    env.DB,
    {
      OPERATOR_MCP_WEBHOOK_SECRET: env.OPERATOR_MCP_WEBHOOK_SECRET,
      OPERATOR_RUNTIME_READ_URL: env.OPERATOR_RUNTIME_READ_URL,
    },
    levels,
    {
      entityId: access.client.id,
      customerSlug: instance,
      ...requested,
      reason,
      vertical: config?.vertical ?? null,
      actor: { userId: access.user.id, email: access.user.email, role: 'principal' },
      source: 'portal',
    }
  )

  reportUnconfirmed(outcome)
  return redirectToSettings(instance, statusFor(outcome))
}

/**
 * The live levels a change is compiled against: the level the client is moving
 * FROM is the enforced one. When the seat did not answer they are the authored
 * ones, which is safe: the set is absolute, the Machine re-clamps, and a pick
 * that matches the file is still sent, since the seat may hold another level.
 * Null refuses the change: no grid, a grid whose persona the config does not
 * carry, or a seat enforcing overrides under a name the grid does not know
 * (ss#2314), where the level we would compile from is fiction.
 */
async function levelsToChangeFrom(
  instance: string,
  config: Awaited<ReturnType<typeof getCustomerConfigBySlug>>
): Promise<LiveLevels | null> {
  const levels = config ? await readLiveLevels(env.DB, env, instance, config) : null
  const personaKnown = config?.personas.some((p) => p.slug === levels?.live.personaSlug)
  return personaKnown && levels?.status !== 'persona_mismatch' ? levels : null
}

/** A change nobody could confirm goes to SMD's error report; every other outcome is settled. */
function reportUnconfirmed(outcome: LevelChangeOutcome): void {
  if (outcome.kind !== 'unknown') return
  captureError(
    new Error(`permission change ${outcome.changeId} left unconfirmed: ${outcome.error}`),
    'portal/operator/permission-change'
  )
}

/** Outcome → status slug the settings page renders as client copy. */
function statusFor(outcome: LevelChangeOutcome): string {
  switch (outcome.kind) {
    case 'applied':
      return 'entitlement_applied'
    case 'noop':
      return 'entitlement_no_change'
    case 'rejected':
      return `${REJECTED}${outcome.rejection.code}`
    case 'unknown':
      return 'entitlement_unconfirmed'
    default:
      return 'entitlement_failed'
  }
}
