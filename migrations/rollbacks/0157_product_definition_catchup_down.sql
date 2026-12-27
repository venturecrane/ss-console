-- Rollback for 0157: the invoice word goes back to 'implementation'.
--
-- It cannot tell apart an invoice 0157 changed from one issued as 'onboarding'
-- since the code began offering that word; both become 'implementation'. That is
-- harmless: the code reads the two words as one type, with one title, and a
-- Worker from before it knew 'onboarding' reads only this word.
--
-- The catch-up has nothing to undo: it made each new column equal its old one,
-- which is what both columns are meant to hold.

UPDATE invoices SET type = 'implementation' WHERE type = 'onboarding';
