/**
 * Product access helpers for the customer-first portal.
 *
 * Two layers govern whether a portal user can use a given product on a
 * given entity:
 *
 *   1. `subscriptions(entity_id, product_slug)` — does this customer
 *      have an active subscription to the product? Status lifecycle:
 *      provisioning → active → paused → cancelled.
 *
 *   2. `product_roles(user_id, entity_id, product_slug, role)` — is
 *      this specific user granted a role inside the product? The roles
 *      are CLIENT_ROLES (operator/client-rbac.ts).
 *
 * Both layers must pass for the product surface to render. Anything
 * less degrades to the appropriate empty state per
 * docs/style/empty-state-pattern.md (no fabrication).
 */

import { isClientRole, type ClientRole } from './operator/client-rbac'

/**
 * The product slug of an Operator bought online. It is the same Operator as
 * `operator` (ADR 0100); the slug says how it was bought, and keeps its roles
 * apart from those of a seat SMD set up for the same client.
 *
 * It was stored as `hosted-agent` until the migration that follows. Both
 * values are read here and nowhere else spelled out; the old one goes once no
 * row and no open page holds it.
 */
export const ONLINE_PRODUCT_SLUG = 'operator-online'
const OLD_ONLINE_PRODUCT_SLUG = 'hosted-agent'
const ONLINE_PRODUCT_SLUGS: readonly string[] = [ONLINE_PRODUCT_SLUG, OLD_ONLINE_PRODUCT_SLUG]

/** The value new rows are written with. The migration's PR makes it ONLINE_PRODUCT_SLUG. */
export const WRITTEN_ONLINE_PRODUCT_SLUG = OLD_ONLINE_PRODUCT_SLUG

/** Whether a product slug, stored or posted, means an Operator bought online. */
export function isOnlineProduct(productSlug: string): boolean {
  return ONLINE_PRODUCT_SLUGS.includes(productSlug)
}

/**
 * The stored values a product slug is read under, as a SQL list with its
 * binds: `product_slug IN ${list.sql}` then `.bind(..., ...list.binds)`.
 */
export function productSlugList(productSlug: string): { sql: string; binds: readonly string[] } {
  const binds = isOnlineProduct(productSlug) ? ONLINE_PRODUCT_SLUGS : [productSlug]
  return { sql: `(${binds.map(() => '?').join(', ')})`, binds }
}

export interface SubscriptionRow {
  id: string
  org_id: string
  entity_id: string
  product_slug: string
  /**
   * Per-instance discriminator for multi-instance products (migration 0089).
   * For `operator` it holds the `customer_slug` of the instance; `null` for
   * single-instance products (an Operator bought online, and 'engagement'). A new operator
   * subscription MUST always be written WITH this set — see
   * {@link getOperatorSubscriptionByInstance}.
   */
  instance_slug: string | null
  status: string
  started_at: string
  ended_at: string | null
  settings_json: string | null
  /** COGS/MRR service linkage (nullable; $0 internal instances leave it null). */
  service_id: string | null
  /** Set by the client's own checkout (operator) or by an online purchase; null until started. */
  stripe_subscription_id: string | null
  created_at: string
  updated_at: string
}

export interface ProductAccess {
  subscription: SubscriptionRow
  roles: ClientRole[]
}

/**
 * Return the customer's active subscription for a given product slug, or
 * null if no row exists or the row is cancelled. `provisioning`,
 * `active`, and `paused` are all returned — the caller decides which
 * statuses unlock which UI states.
 */
export async function getProductSubscription(
  db: D1Database,
  entityId: string,
  productSlug: string
): Promise<SubscriptionRow | null> {
  const slugs = productSlugList(productSlug)
  return await db
    .prepare(
      `SELECT * FROM subscriptions
        WHERE entity_id = ? AND product_slug IN ${slugs.sql}
          AND status IN ('provisioning', 'active', 'paused')`
    )
    .bind(entityId, ...slugs.binds)
    .first<SubscriptionRow>()
}

/**
 * Return a specific operator INSTANCE's live subscription for an entity,
 * addressed by `instance_slug` (= the instance's `customer_slug`). This is the
 * multi-instance-aware counterpart to `getProductSubscription`: an entity may
 * hold several `operator` subscriptions since migration 0089, so the product
 * slug alone no longer identifies one. Returns null when no live row matches.
 */
export async function getOperatorSubscriptionByInstance(
  db: D1Database,
  entityId: string,
  instanceSlug: string
): Promise<SubscriptionRow | null> {
  return await db
    .prepare(
      `SELECT * FROM subscriptions
        WHERE entity_id = ? AND product_slug = 'operator' AND instance_slug = ?
          AND status IN ('provisioning', 'active', 'paused')`
    )
    .bind(entityId, instanceSlug)
    .first<SubscriptionRow>()
}

/**
 * All live (provisioning/active/paused) subscriptions for an entity in
 * one query. The offerings resolver and the Billing surface consume this
 * instead of per-slug getProductSubscription calls.
 */
export async function listActiveSubscriptionsForEntity(
  db: D1Database,
  entityId: string
): Promise<SubscriptionRow[]> {
  const result = await db
    .prepare(
      `SELECT * FROM subscriptions
        WHERE entity_id = ? AND status IN ('provisioning', 'active', 'paused')
        ORDER BY created_at ASC`
    )
    .bind(entityId)
    .all<SubscriptionRow>()
  return result.results ?? []
}

/**
 * Return the list of active (non-revoked) roles this user holds on this
 * (entity, product) tuple. Empty array means the user has no access
 * inside the product even if the customer has a subscription. A stored role
 * that is not a client role (an old `compliance` grant) is left out, so it
 * grants nothing on any page.
 */
export async function listProductRoles(
  db: D1Database,
  userId: string,
  entityId: string,
  productSlug: string
): Promise<ClientRole[]> {
  const slugs = productSlugList(productSlug)
  const result = await db
    .prepare(
      `SELECT role FROM product_roles
        WHERE user_id = ? AND entity_id = ? AND product_slug IN ${slugs.sql}
          AND revoked_at IS NULL
        ORDER BY granted_at ASC`
    )
    .bind(userId, entityId, ...slugs.binds)
    .all<{ role: string }>()
  return (result.results ?? []).map((r) => r.role).filter(isClientRole)
}

/**
 * Combined check: does this user have access to this product on this
 * customer? Returns the subscription + role list when both layers pass.
 * Returns null when either the subscription is missing/cancelled or the
 * user has no roles granted.
 */
export async function resolveProductAccess(
  db: D1Database,
  userId: string,
  entityId: string,
  productSlug: string
): Promise<ProductAccess | null> {
  const subscription = await getProductSubscription(db, entityId, productSlug)
  if (!subscription) return null

  const roles = await listProductRoles(db, userId, entityId, productSlug)
  if (roles.length === 0) return null

  return { subscription, roles }
}
