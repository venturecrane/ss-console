-- 0160: an Operator bought online is stored as `operator-online`.
--
-- The value `hosted-agent` is the retired product name. It is the same Operator
-- as `operator` (ADR 0100); the stored value says how it was bought and keeps
-- its roles apart from those of a seat SMD set up for the same client, so it
-- gets its own value and is not folded into `operator`.
--
-- THE WORKER MUST ALREADY READ BOTH VALUES (src/lib/portal/product-access.ts).
-- This runs before the Worker that writes the new value is live, so a purchase
-- in between is stored under the old one. The Worker keeps reading both until a
-- later migration repeats these updates.
--
-- Manual-only rollback at migrations/rollbacks/0160_online_product_slug_down.sql.

UPDATE subscriptions          SET product_slug = 'operator-online' WHERE product_slug = 'hosted-agent';
UPDATE product_roles          SET product_slug = 'operator-online' WHERE product_slug = 'hosted-agent';
UPDATE stripe_checkout_orders SET product_slug = 'operator-online' WHERE product_slug = 'hosted-agent';
