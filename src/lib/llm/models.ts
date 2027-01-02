/**
 * The one Claude model the main app names. No other file under `src/` holds a
 * model id (`tests/llm-models.test.ts`).
 *
 * The website itself makes no model calls. This is written into a new Operator's
 * setup file by the provisioning page; after that the seat's own `customer.yaml`
 * is what it runs on.
 */

/** The model a new Operator starts on: the one the live Operators run. */
export const NEW_OPERATOR_MODEL = 'claude-sonnet-5-5'
