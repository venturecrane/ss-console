-- 0162: the last rows stored as `hosted-agent` take `operator-online`.
--
-- 0160 ran before the Worker that writes the new value was live, so a purchase
-- in between was stored under the old one. Every Worker since #5056 writes the
-- new value and reads both, so this can run while it serves. The Worker that
-- reads only the new value is deployed after this.
--
-- Rollback: migrations/rollbacks/0160_online_product_slug_down.sql, the same
-- three updates the other way; nothing here needs one of its own.

UPDATE subscriptions          SET product_slug = 'operator-online' WHERE product_slug = 'hosted-agent';
UPDATE product_roles          SET product_slug = 'operator-online' WHERE product_slug = 'hosted-agent';
UPDATE stripe_checkout_orders SET product_slug = 'operator-online' WHERE product_slug = 'hosted-agent';
