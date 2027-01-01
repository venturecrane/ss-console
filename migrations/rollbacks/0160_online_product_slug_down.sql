-- Rollback for 0160 and for 0162, which repeats it. Needed only to put back a
-- Worker from before the code read the new value: every later one reads it. Put that Worker back first, then
-- run this at once; until it has run, an online buyer's pages do not open.

UPDATE subscriptions          SET product_slug = 'hosted-agent' WHERE product_slug = 'operator-online';
UPDATE product_roles          SET product_slug = 'hosted-agent' WHERE product_slug = 'operator-online';
UPDATE stripe_checkout_orders SET product_slug = 'hosted-agent' WHERE product_slug = 'operator-online';
