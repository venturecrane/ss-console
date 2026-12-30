/**
 * The words Stripe holds for an Operator bought online (ADR 0067).
 *
 * Stripe carries the offering's first name in the metadata of its product, its
 * sessions and its live subscriptions, and in the founding coupon's id. Those
 * are identities on Stripe's side: changing one would mint a second product or
 * restart the coupon's cap, and events for existing subscriptions would stop
 * being recognized. So the old word stays here, whatever the console stores.
 */

const WIRE_VALUE = 'hosted-agent'

/** Marks the shared Stripe product; its identity, whatever its name. */
export const STRIPE_PRODUCT_MARKER = { key: 'smd_product', value: WIRE_VALUE } as const

/** Marks a checkout session, and the subscription it creates, as an online purchase. */
export const STRIPE_PURCHASE_MARKER = { key: 'product_slug', value: WIRE_VALUE } as const

/** Fixed coupon id: Stripe treats coupon ids as idempotent identities. */
export const FOUNDING_COUPON_ID = 'hosted-agent-founding'

/** Whether a checkout session's metadata names it an online purchase. */
export function isOnlinePurchaseSession(metadata: Record<string, string>): boolean {
  return metadata[STRIPE_PURCHASE_MARKER.key] === STRIPE_PURCHASE_MARKER.value
}
