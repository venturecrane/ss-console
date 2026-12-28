import type { APIRoute } from 'astro'
import { env } from 'cloudflare:workers'
import { captureError } from '../../../../../../lib/observability/sentry'
import { resolveOperatorAccess } from '../../../../../../lib/portal/operator-access'
import { getCustomerConfigBySlug } from '../../../../../../lib/portal/customer-config'
import { clientRolePermits } from '../../../../../../lib/portal/operator/client-rbac'
import { resolveDomainSurfaceMode } from '../../../../../../lib/portal/operator/domain-surface'
import {
  applyTierChange,
  readLiveLevels,
  type LiveLevels,
  type TierChangeOutcome,
} from '../../../../../../lib/portal/operator/permission-change'

/**
 * POST /api/portal/products/operator/[instance]/entitlement — the entitlement
 * dial (#2003, A&P diligence reply Q7; agreement §2.4-2.5).
 *
 * Form fields: routine, targetTier, reason (all required).
 *
 * A Named Administrator's tier change is RUNTIME POSTURE (Captain ruling
 * 2026-07-28): compiled to per-action-class ceiling values, applied on the
 * running Machine through the gate (POST /entitlement/set — the same
 * console-proxy trust boundary as the pause), and enforced from the next tool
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
 *  3. compileTierChange — letter ceiling + vertical floor, both non-raisable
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
  const routine = field('routine')
  const targetTier = field('targetTier')
  const reason = field('reason')
  if (routine === '' || targetTier === '') {
    return redirectToSettings(instance, 'entitlement_invalid_request')
  }
  if (reason === '') return redirectToSettings(instance, 'entitlement_reason_required')

  const levels = await levelsToChangeFrom(instance, config)
  if (!levels) return redirectToSettings(instance, 'entitlement_config_unreadable')

  const outcome = await applyTierChange(
    env.DB,
    {
      OPERATOR_MCP_WEBHOOK_SECRET: env.OPERATOR_MCP_WEBHOOK_SECRET,
      OPERATOR_RUNTIME_READ_URL: env.OPERATOR_RUNTIME_READ_URL,
    },
    levels,
    {
      entityId: access.client.id,
      customerSlug: instance,
      routine,
      targetTier,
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
 * ones, which is safe, because the set is absolute and the Machine re-clamps.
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
function reportUnconfirmed(outcome: TierChangeOutcome): void {
  if (outcome.kind !== 'unknown') return
  captureError(
    new Error(`permission change ${outcome.changeId} left unconfirmed: ${outcome.error}`),
    'portal/operator/permission-change'
  )
}

/** Outcome → status slug the settings page renders as client copy. */
function statusFor(outcome: TierChangeOutcome): string {
  switch (outcome.kind) {
    case 'applied':
      return 'entitlement_applied'
    case 'noop':
      return 'entitlement_no_change'
    case 'rejected':
      return `entitlement_rejected_${outcome.rejections[0].code}`
    case 'unknown':
      return 'entitlement_unconfirmed'
    default:
      return 'entitlement_failed'
  }
}
